import asyncio
import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx
import psutil
from ddgs import DDGS

logger = logging.getLogger(__name__)


@dataclass
class Alert:
    key: str
    message: str
    severity: str  # "info", "warning", "critical"
    data: dict = field(default_factory=dict)


class BaseMonitor(ABC):
    name: str
    default_interval: int  # minutes

    @abstractmethod
    async def check(self) -> list[Alert]:
        ...

    def get_default_config(self) -> dict:
        return {"enabled": True, "interval_minutes": self.default_interval}


class SystemMonitor(BaseMonitor):
    name = "system"
    default_interval = 30

    def __init__(self, config: dict = None):
        self._config = config or {}
        self._prev_cpu_high = False

    async def check(self) -> list[Alert]:
        alerts = []
        try:
            cpu = await asyncio.to_thread(psutil.cpu_percent, interval=1)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("C:\\")

            cpu_threshold = self._config.get("cpu_threshold", 80)
            ram_threshold = self._config.get("ram_threshold", 85)
            disk_threshold = self._config.get("disk_threshold", 90)

            # Sustained CPU alert (2+ consecutive checks above threshold)
            if cpu > cpu_threshold:
                if self._prev_cpu_high:
                    alerts.append(Alert(
                        key="cpu_high",
                        message=f"CPU загружен на {cpu:.0f}% (>{cpu_threshold}%)",
                        severity="warning",
                        data={"cpu_percent": cpu},
                    ))
                self._prev_cpu_high = True
            else:
                self._prev_cpu_high = False

            if mem.percent > ram_threshold:
                alerts.append(Alert(
                    key="ram_high",
                    message=f"RAM: {mem.percent:.0f}% ({mem.used // (1024**3)}GB / {mem.total // (1024**3)}GB)",
                    severity="warning",
                    data={"ram_percent": mem.percent},
                ))

            if disk.percent > disk_threshold:
                alerts.append(Alert(
                    key="disk_high",
                    message=f"Диск C: заполнен на {disk.percent:.0f}% (свободно {disk.free // (1024**3)}GB)",
                    severity="critical",
                    data={"disk_percent": disk.percent},
                ))

            # Top CPU-consuming process
            procs = await asyncio.to_thread(
                lambda: sorted(
                    [p.info for p in psutil.process_iter(["name", "cpu_percent"])
                     if p.info["cpu_percent"] is not None],
                    key=lambda x: x["cpu_percent"],
                    reverse=True,
                )[:1]
            )
            if procs and procs[0]["cpu_percent"] > 50:
                p = procs[0]
                alerts.append(Alert(
                    key=f"proc_cpu_{p['name']}",
                    message=f"Процесс {p['name']} потребляет {p['cpu_percent']:.0f}% CPU",
                    severity="info",
                    data={"process": p["name"], "cpu_percent": p["cpu_percent"]},
                ))
        except Exception as e:
            logger.warning(f"SystemMonitor check failed: {e}")
        return alerts


class CryptoMonitor(BaseMonitor):
    name = "crypto"
    default_interval = 15

    def __init__(self, config: dict = None, threshold_pct: float = 5.0):
        self._config = config or {}
        self._threshold_pct = self._config.get("threshold_pct", threshold_pct)
        self._last_prices: dict[str, float] = {}

    def get_default_config(self) -> dict:
        return {
            "enabled": True,
            "interval_minutes": self.default_interval,
            "coins": ["bitcoin", "ethereum"],
            "threshold_pct": self._threshold_pct,
        }

    async def check(self) -> list[Alert]:
        alerts = []
        coins = self._config.get("coins", ["bitcoin", "ethereum"])
        threshold = self._config.get("threshold_pct", self._threshold_pct)

        ids = ",".join(coins)
        url = f"https://api.coingecko.com/api/v3/simple/price?ids={ids}&vs_currencies=usd"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"CryptoMonitor fetch failed: {e}")
            return alerts

        for coin in coins:
            price_data = data.get(coin, {})
            price = price_data.get("usd")
            if price is None:
                continue

            if coin in self._last_prices:
                prev = self._last_prices[coin]
                if prev > 0:
                    change_pct = (price - prev) / prev * 100
                    if abs(change_pct) >= threshold:
                        direction = "вырос" if change_pct > 0 else "упал"
                        alerts.append(Alert(
                            key=f"{coin}_{'+' if change_pct > 0 else '-'}{abs(change_pct):.0f}pct",
                            message=f"{coin.capitalize()} {direction} на {abs(change_pct):.1f}%: ${price:,.2f}",
                            severity="warning" if abs(change_pct) < 10 else "critical",
                            data={"coin": coin, "price": price, "prev_price": prev, "change_pct": change_pct},
                        ))

            self._last_prices[coin] = price
        return alerts


class NewsMonitor(BaseMonitor):
    name = "news"
    default_interval = 60

    def __init__(self, config: dict = None):
        self._config = config or {}
        self._seen_urls: set[str] = set()
        self._loaded = False

    async def _load_seen_urls(self):
        from memory.db import get_connection
        conn = await get_connection()
        try:
            cursor = await conn.execute(
                "SELECT alert_key FROM monitor_alerts WHERE monitor_type = 'news' AND created_at > datetime('now', '-24 hours')"
            )
            rows = await cursor.fetchall()
            self._seen_urls = {r[0][-12:] for r in rows if len(r[0]) >= 12}
        except Exception as e:
            logger.warning(f"NewsMonitor _load_seen_urls failed: {e}")
        finally:
            await conn.close()
        self._loaded = True

    def get_default_config(self) -> dict:
        return {
            "enabled": True,
            "interval_minutes": self.default_interval,
            "keywords": ["AI", "crypto"],
            "max_results": 5,
        }

    async def check(self) -> list[Alert]:
        if not self._loaded:
            await self._load_seen_urls()
        alerts = []
        keywords = self._config.get("keywords", ["AI", "crypto"])
        max_results = self._config.get("max_results", 5)

        for keyword in keywords:
            try:
                results = await asyncio.to_thread(DDGS().text, keyword, max_results=max_results)
                if not results:
                    continue
                for r in results:
                    url = r.get("href", "")
                    url_hash = hashlib.md5(url.encode()).hexdigest()[:12]
                    if url_hash in self._seen_urls:
                        continue
                    self._seen_urls.add(url_hash)
                    # Keep seen set bounded
                    if len(self._seen_urls) > 500:
                        self._seen_urls = set(list(self._seen_urls)[-250:])
                    alerts.append(Alert(
                        key=f"news_{keyword}_{url_hash}",
                        message=f"[{keyword}] {r.get('title', 'No title')}\n{r.get('href', '')}",
                        severity="info",
                        data={"keyword": keyword, "title": r.get("title"), "url": url},
                    ))
            except Exception as e:
                logger.warning(f"NewsMonitor check failed for '{keyword}': {e}")
        return alerts
