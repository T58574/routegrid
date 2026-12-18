"""Token budget tracking, alerts, and per-provider limits."""

from memory.db import _db_lock, get_connection


async def record_usage(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    session_id: str = "default",
) -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO token_usage (provider, model, input_tokens, output_tokens, cost_usd, session_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (provider, model, input_tokens, output_tokens, cost_usd, session_id),
            )
            await db.commit()
        finally:
            await db.close()


async def get_budget_stats() -> dict:
    async with _db_lock:
        db = await get_connection()
        try:
            result = {}

            # INTENTIONALLY STATIC: values are SQLite date expressions, not user input. Must never accept external data.
            periods = {
                "today": "DATE(created_at) = DATE('now')",
                "week": "DATE(created_at) >= DATE('now', '-7 days')",
                "month": "strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now')",
            }

            for period, where in periods.items():
                cur = await db.execute(
                    f"SELECT COALESCE(SUM(input_tokens + output_tokens), 0), COALESCE(SUM(cost_usd), 0.0) "
                    f"FROM token_usage WHERE {where}"
                )
                row = await cur.fetchone()
                total_tokens, total_cost = row[0], row[1]

                cur = await db.execute(
                    f"SELECT provider, COALESCE(SUM(input_tokens + output_tokens), 0), COALESCE(SUM(cost_usd), 0.0) "
                    f"FROM token_usage WHERE {where} GROUP BY provider"
                )
                rows = await cur.fetchall()
                by_provider = {r[0]: {"tokens": r[1], "cost_usd": r[2]} for r in rows}

                result[period] = {"tokens": total_tokens, "cost_usd": total_cost, "by_provider": by_provider}

            cur = await db.execute(
                "SELECT model, provider, SUM(input_tokens + output_tokens) AS tokens, SUM(cost_usd) AS cost "
                "FROM token_usage GROUP BY model, provider ORDER BY tokens DESC LIMIT 5"
            )
            rows = await cur.fetchall()
            result["top_models"] = [
                {"model": r[0], "provider": r[1], "tokens": r[2], "cost_usd": r[3]} for r in rows
            ]

            return result
        finally:
            await db.close()


async def get_budget_limits() -> list[dict]:
    async with _db_lock:
        db = await get_connection()
        try:
            cur = await db.execute("SELECT provider, day_limit_usd, month_limit_usd FROM budget_limits")
            rows = await cur.fetchall()
            return [{"provider": r[0], "day_limit_usd": r[1], "month_limit_usd": r[2]} for r in rows]
        finally:
            await db.close()


async def set_budget_limit(provider: str, day_limit_usd: float, month_limit_usd: float) -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT OR REPLACE INTO budget_limits (provider, day_limit_usd, month_limit_usd) VALUES (?, ?, ?)",
                (provider, day_limit_usd, month_limit_usd),
            )
            await db.commit()
        finally:
            await db.close()


async def is_over_budget(provider: str) -> bool:
    """Return True if provider has exceeded its daily OR monthly budget limit."""
    async with _db_lock:
        db = await get_connection()
        try:
            cur = await db.execute(
                "SELECT day_limit_usd, month_limit_usd FROM budget_limits WHERE provider = ?",
                (provider,),
            )
            row = await cur.fetchone()
            if not row or (row[0] == 0 and row[1] == 0):
                return False
            day_limit, month_limit = row[0], row[1]

            if day_limit > 0:
                cur2 = await db.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) FROM token_usage "
                    "WHERE provider = ? AND DATE(created_at) = DATE('now')",
                    (provider,),
                )
                if (await cur2.fetchone())[0] >= day_limit:
                    return True

            if month_limit > 0:
                cur3 = await db.execute(
                    "SELECT COALESCE(SUM(cost_usd), 0.0) FROM token_usage "
                    "WHERE provider = ? AND strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now')",
                    (provider,),
                )
                if (await cur3.fetchone())[0] >= month_limit:
                    return True

            return False
        finally:
            await db.close()


async def check_budget_alerts() -> list[dict]:
    async with _db_lock:
        db = await get_connection()
        try:
            cur = await db.execute(
                "SELECT provider, day_limit_usd, month_limit_usd FROM budget_limits "
                "WHERE day_limit_usd > 0 OR month_limit_usd > 0"
            )
            limits = await cur.fetchall()

            alerts = []
            alerted_providers: set = set()

            for provider, day_limit, month_limit in limits:
                # Check daily limit
                if day_limit > 0:
                    cur2 = await db.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0) FROM token_usage "
                        "WHERE provider = ? AND DATE(created_at) = DATE('now')",
                        (provider,),
                    )
                    today_cost = (await cur2.fetchone())[0]
                    pct = today_cost / day_limit
                    if pct >= 0.8:
                        alerts.append({"provider": provider, "today_cost": today_cost, "day_limit": day_limit, "pct": pct, "period": "day"})
                        alerted_providers.add(provider)

                # Check monthly limit (only if not already alerted for day)
                if month_limit > 0 and provider not in alerted_providers:
                    cur3 = await db.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0) FROM token_usage "
                        "WHERE provider = ? AND strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now')",
                        (provider,),
                    )
                    month_cost = (await cur3.fetchone())[0]
                    pct = month_cost / month_limit
                    if pct >= 0.8:
                        alerts.append({"provider": provider, "today_cost": month_cost, "day_limit": month_limit, "pct": pct, "period": "month"})

            return alerts
        finally:
            await db.close()
