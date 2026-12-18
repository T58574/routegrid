"""Session achievements — per-session tracking and showcase."""

import asyncio
import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Callable

import aiosqlite

from memory.db import _db_lock, get_connection

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_]{4,}")
_STOPWORDS = {
    "this",
    "that",
    "with",
    "from",
    "have",
    "there",
    "about",
    "your",
    "will",
    "would",
    "could",
    "should",
    "what",
    "when",
    "where",
    "which",
    "while",
    "then",
    "than",
    "into",
    "also",
    "just",
    "very",
    "need",
    "make",
    "made",
    "как",
    "когда",
    "если",
    "или",
    "для",
    "про",
    "чтобы",
    "надо",
    "нужно",
}

ACHIEVEMENT_RULES = [
    {
        "id": "first_session",
        "name": "First Session",
        "desc": "This is the earliest session in your history.",
        "icon": "1st",
        "metric": "session_rank",
        "target": 1,
        "op": "eq",
    },
    {
        "id": "session_builder_10_msgs",
        "name": "Session Builder",
        "desc": "Reach 10 messages in one session.",
        "icon": "10+",
        "metric": "session_messages",
        "target": 10,
        "op": "gte",
    },
    {
        "id": "deep_session_20_msgs",
        "name": "Deep Session",
        "desc": "Reach 20 messages in one session.",
        "icon": "20+",
        "metric": "session_messages",
        "target": 20,
        "op": "gte",
    },
    {
        "id": "night_owl_session",
        "name": "Night Owl",
        "desc": "Send at least one message from 00:00 to 04:59 UTC.",
        "icon": "NIGHT",
        "metric": "night_messages",
        "target": 1,
        "op": "gte",
    },
    {
        "id": "week_streak_3",
        "name": "3-Day Streak",
        "desc": "Reach 3 consecutive active days globally.",
        "icon": "ST3",
        "metric": "best_day_streak",
        "target": 3,
        "op": "gte",
    },
    {
        "id": "consistent_7_days",
        "name": "Consistent 7 Days",
        "desc": "Reach 7 consecutive active days globally.",
        "icon": "ST7",
        "metric": "best_day_streak",
        "target": 7,
        "op": "gte",
    },
    {
        "id": "topic_explorer",
        "name": "Topic Explorer",
        "desc": "Use 5+ distinct topic terms in user messages.",
        "icon": "TOP",
        "metric": "topic_terms_count",
        "target": 5,
        "op": "gte",
    },
    {
        "id": "comeback_session",
        "name": "Comeback Session",
        "desc": "Return after 48h+ gap from previous session.",
        "icon": "48H",
        "metric": "gap_from_prev_hours",
        "target": 48,
        "op": "gte",
    },
]


class SessionAchievementsService:
    def __init__(
        self,
        db_factory: Callable[[], aiosqlite.Connection] = get_connection,
    ):
        self._db_factory = db_factory

    async def recalculate_session(self, session_id: str) -> dict:
        sid = str(session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required")

        async with _db_lock:
            db = await self._db_factory()
            try:
                await self._ensure_schema(db)
                result = await self._recalculate_with_db(db, sid)
                await db.commit()
                return result
            finally:
                await db.close()

    async def recalculate_all_sessions(
        self,
        batch_size: int = 50,
        limit: int = 0,
    ) -> dict:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if limit < 0:
            raise ValueError("limit must be >= 0")

        async with _db_lock:
            db = await self._db_factory()
            try:
                await self._ensure_schema(db)
                sql = "SELECT id FROM sessions ORDER BY created_at ASC, id ASC"
                params: tuple = ()
                if limit > 0:
                    sql += " LIMIT ?"
                    params = (limit,)
                cursor = await db.execute(sql, params)
                session_ids = [row[0] for row in await cursor.fetchall()]

                processed = 0
                failed = 0
                errors: list[dict] = []
                for sid in session_ids:
                    try:
                        await self._recalculate_with_db(db, sid)
                    except Exception as exc:
                        failed += 1
                        errors.append({"session_id": sid, "error": str(exc)})
                    processed += 1
                    if processed % batch_size == 0:
                        await db.commit()
                        await asyncio.sleep(0)

                await db.commit()
                return {
                    "processed": processed,
                    "failed": failed,
                    "ok": failed == 0,
                    "errors": errors[:20],
                }
            finally:
                await db.close()

    async def get_summary(self) -> dict:
        async with _db_lock:
            db = await self._db_factory()
            try:
                await self._ensure_schema(db)
                sessions_total = await self._fetch_count(
                    db, "SELECT COUNT(*) FROM sessions"
                )
                sessions_tracked = await self._fetch_count(
                    db,
                    "SELECT COUNT(DISTINCT session_id) FROM session_achievement_events",
                )
                unlock_events_total = await self._fetch_count(
                    db,
                    "SELECT COUNT(*) FROM session_achievement_events",
                )
                unique_unlocked = await self._fetch_count(
                    db,
                    "SELECT COUNT(DISTINCT achievement_id) FROM session_achievement_events",
                )

                achievements_total = len(ACHIEVEMENT_RULES)
                unique_progress_pct = 0.0
                if achievements_total > 0:
                    unique_progress_pct = round(
                        (unique_unlocked / achievements_total) * 100, 2
                    )

                cursor = await db.execute(
                    "SELECT achievement_id, achievement_name, achievement_desc, icon, unlock_count, "
                    "first_unlocked_at, last_unlocked_at, last_session_id "
                    "FROM session_achievement_showcase "
                    "ORDER BY unlock_count DESC, achievement_id ASC"
                )
                showcase = [
                    {
                        "achievement_id": row[0],
                        "achievement_name": row[1],
                        "achievement_desc": row[2],
                        "icon": row[3],
                        "unlock_count": int(row[4] or 0),
                        "first_unlocked_at": row[5],
                        "last_unlocked_at": row[6],
                        "last_session_id": row[7] or "",
                    }
                    for row in await cursor.fetchall()
                ]

                return {
                    "totals": {
                        "sessions_total": sessions_total,
                        "sessions_tracked": sessions_tracked,
                        "sessions_with_unlocks": sessions_tracked,
                        "unlock_events_total": unlock_events_total,
                        "unique_unlocked": unique_unlocked,
                        "achievements_total": achievements_total,
                        "unique_progress_pct": unique_progress_pct,
                    },
                    "showcase": showcase,
                    "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                }
            finally:
                await db.close()

    async def get_history(self, limit: int = 50, session_id: str = "") -> dict:
        if limit < 1:
            raise ValueError("limit must be >= 1")

        sid = str(session_id or "").strip()
        async with _db_lock:
            db = await self._db_factory()
            try:
                await self._ensure_schema(db)
                params = []
                sql = (
                    "SELECT e.id, e.session_id, s.name, e.achievement_id, "
                    "e.unlocked_at, e.metrics_json "
                    "FROM session_achievement_events e "
                    "LEFT JOIN sessions s ON s.id = e.session_id "
                )
                if sid:
                    cursor = await db.execute(
                        "SELECT 1 FROM sessions WHERE id = ?", (sid,)
                    )
                    if not await cursor.fetchone():
                        raise ValueError("session not found")
                    sql += "WHERE e.session_id = ? "
                    params.append(sid)
                sql += "ORDER BY e.unlocked_at DESC, e.id DESC LIMIT ?"
                params.append(limit)
                cursor = await db.execute(sql, tuple(params))
                rows = await cursor.fetchall()

                rule_by_id = {rule["id"]: rule for rule in ACHIEVEMENT_RULES}
                history = []
                for row in rows:
                    rule = rule_by_id.get(row[3], {})
                    details_raw = row[5] or "{}"
                    try:
                        details = json.loads(details_raw)
                    except Exception:
                        details = {}
                    history.append(
                        {
                            "id": row[0],
                            "session_id": row[1],
                            "session_name": row[2] or "",
                            "achievement_id": row[3],
                            "achievement_name": rule.get("name", row[3]),
                            "achievement_desc": rule.get("desc", ""),
                            "icon": rule.get("icon", ""),
                            "unlocked_at": row[4],
                            "details": details,
                        }
                    )
                return {"history": history}
            finally:
                await db.close()

    async def _ensure_schema(self, db: aiosqlite.Connection) -> None:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS session_achievement_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                achievement_id TEXT NOT NULL,
                unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                metrics_json TEXT DEFAULT '{}',
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                UNIQUE(session_id, achievement_id)
            );

            CREATE INDEX IF NOT EXISTS idx_sae_session
            ON session_achievement_events(session_id, unlocked_at DESC);

            CREATE INDEX IF NOT EXISTS idx_sae_achievement
            ON session_achievement_events(achievement_id, unlocked_at DESC);

            CREATE INDEX IF NOT EXISTS idx_sae_history
            ON session_achievement_events(unlocked_at DESC, id DESC);

            CREATE TABLE IF NOT EXISTS session_achievement_showcase (
                achievement_id TEXT PRIMARY KEY,
                achievement_name TEXT NOT NULL,
                achievement_desc TEXT NOT NULL,
                icon TEXT DEFAULT '',
                unlock_count INTEGER DEFAULT 0,
                first_unlocked_at TIMESTAMP,
                last_unlocked_at TIMESTAMP,
                last_session_id TEXT DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

    async def _recalculate_with_db(
        self,
        db: aiosqlite.Connection,
        session_id: str,
    ) -> dict:
        cursor = await db.execute(
            "SELECT id, name, created_at, last_active, message_count "
            "FROM sessions WHERE id = ?",
            (session_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            raise ValueError("session not found")

        session = {
            "id": row[0],
            "name": row[1] or "",
            "created_at": row[2] or "",
            "last_active": row[3] or "",
            "message_count": int(row[4] or 0),
        }

        cursor = await db.execute(
            "SELECT id, role, content, created_at "
            "FROM session_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        )
        messages = [
            {
                "id": r[0],
                "role": r[1],
                "content": r[2] or "",
                "created_at": r[3] or "",
            }
            for r in await cursor.fetchall()
        ]

        metrics = await self._build_metrics(db, session, messages)
        evaluated = self._evaluate(metrics)
        newly_unlocked = []

        cursor = await db.execute(
            "SELECT achievement_id, unlocked_at "
            "FROM session_achievement_events WHERE session_id = ?",
            (session_id,),
        )
        existing = {row[0]: row[1] for row in await cursor.fetchall()}

        metrics_snapshot = json.dumps(metrics, ensure_ascii=True)
        for ach in evaluated:
            if not ach["unlocked"] or ach["id"] in existing:
                continue
            insert_cursor = await db.execute(
                "INSERT OR IGNORE INTO session_achievement_events "
                "(session_id, achievement_id, metrics_json) VALUES (?, ?, ?)",
                (
                    session_id,
                    ach["id"],
                    json.dumps(
                        {
                            "metric": ach["metric"],
                            "current": ach["current"],
                            "target": ach["target"],
                            "snapshot": metrics_snapshot,
                        },
                        ensure_ascii=True,
                    ),
                ),
            )
            if insert_cursor.rowcount and int(insert_cursor.rowcount) > 0:
                newly_unlocked.append(
                    {
                        "id": ach["id"],
                        "name": ach["name"],
                        "desc": ach["desc"],
                        "icon": ach["icon"],
                    }
                )

        cursor = await db.execute(
            "SELECT achievement_id, unlocked_at FROM session_achievement_events "
            "WHERE session_id = ?",
            (session_id,),
        )
        unlocked_map = {row[0]: row[1] for row in await cursor.fetchall()}

        achievements = []
        for ach in evaluated:
            item = dict(ach)
            item["unlocked"] = ach["id"] in unlocked_map
            item["unlocked_at"] = unlocked_map.get(ach["id"])
            achievements.append(item)

        unlocked_count = len(unlocked_map)
        total_achievements = len(ACHIEVEMENT_RULES)
        progress_pct = 0.0
        if total_achievements > 0:
            progress_pct = round((unlocked_count / total_achievements) * 100, 2)

        await self._rebuild_showcase(db)

        return {
            "session": session,
            "summary": {
                "session_id": session_id,
                "unlocked_count": unlocked_count,
                "achievements_total": total_achievements,
                "progress_pct": progress_pct,
            },
            "metrics": metrics,
            "achievements": achievements,
            "new_achievements": newly_unlocked,
        }

    async def _build_metrics(
        self,
        db: aiosqlite.Connection,
        session: dict,
        messages: list[dict],
    ) -> dict:
        user_messages = [m for m in messages if m["role"] == "user"]
        assistant_messages = [m for m in messages if m["role"] == "assistant"]
        message_count = len(messages)

        days = sorted(
            {
                str(m["created_at"])[:10]
                for m in messages
                if m["created_at"] and len(str(m["created_at"])) >= 10
            }
        )
        current_streak, best_streak = self._calc_streaks(days)

        night_messages = 0
        for msg in messages:
            hour = self._extract_hour(str(msg.get("created_at", "")))
            if hour is not None and 0 <= hour < 5:
                night_messages += 1

        topic_counter: Counter[str] = Counter()
        for msg in user_messages:
            for token in _TOKEN_RE.findall((msg["content"] or "").lower()):
                if token.isdigit() or token in _STOPWORDS:
                    continue
                topic_counter[token] += 1

        cursor = await db.execute(
            "SELECT id FROM sessions ORDER BY created_at ASC, id ASC LIMIT 1",
        )
        first_session_row = await cursor.fetchone()
        first_session_id = first_session_row[0] if first_session_row else ""

        cursor = await db.execute(
            "SELECT COUNT(*) + 1 FROM sessions WHERE created_at < ? OR (created_at = ? AND id < ?)",
            (session["created_at"], session["created_at"], session["id"]),
        )
        session_rank = int((await cursor.fetchone())[0] or 1)

        gap_from_prev_hours = 0
        cursor = await db.execute(
            "SELECT last_active FROM sessions "
            "WHERE created_at < ? OR (created_at = ? AND id < ?) "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (session["created_at"], session["created_at"], session["id"]),
        )
        prev_row = await cursor.fetchone()
        if prev_row and prev_row[0] and session["created_at"]:
            prev_dt = self._parse_ts(str(prev_row[0]))
            cur_dt = self._parse_ts(str(session["created_at"]))
            if prev_dt and cur_dt:
                gap_from_prev_hours = max(
                    0,
                    int((cur_dt - prev_dt).total_seconds() // 3600),
                )

        return {
            "session_id": session["id"],
            "session_messages": message_count,
            "session_user_messages": len(user_messages),
            "session_assistant_messages": len(assistant_messages),
            "session_rank": session_rank,
            "active_days_count": len(days),
            "active_days": days,
            "current_day_streak": current_streak,
            "best_day_streak": best_streak,
            "night_messages": night_messages,
            "topic_terms_count": len(topic_counter),
            "top_topics": [term for term, _ in topic_counter.most_common(10)],
            "first_message_at": messages[0]["created_at"] if messages else "",
            "last_message_at": messages[-1]["created_at"] if messages else "",
            "is_first_session": int(session["id"] == first_session_id),
            "message_count": message_count,
            "best_streak_days": best_streak,
            "topic_count": len(topic_counter),
            "gap_from_prev_hours": gap_from_prev_hours,
        }

    @staticmethod
    def _evaluate(metrics: dict) -> list[dict]:
        out = []
        for rule in ACHIEVEMENT_RULES:
            target = int(rule["target"])
            current = int(metrics.get(rule["metric"], 0) or 0)
            op = str(rule.get("op", "gte"))
            if op == "eq":
                unlocked = current == target
            else:
                unlocked = current >= target
            pct = 100.0
            if target > 0:
                pct = min(100.0, round((current / target) * 100, 2))
            out.append(
                {
                    "id": rule["id"],
                    "name": rule["name"],
                    "desc": rule["desc"],
                    "icon": rule["icon"],
                    "metric": rule["metric"],
                    "target": target,
                    "current": current,
                    "progress_pct": pct,
                    "unlocked": unlocked,
                }
            )
        return out

    @staticmethod
    def _calc_streaks(days: list[str]) -> tuple[int, int]:
        if not days:
            return 0, 0

        parsed = []
        for day in days:
            try:
                parsed.append(datetime.strptime(day, "%Y-%m-%d").date())
            except ValueError:
                continue
        if not parsed:
            return 0, 0

        best = 1
        run = 1
        for idx in range(1, len(parsed)):
            if parsed[idx] - parsed[idx - 1] == timedelta(days=1):
                run += 1
            else:
                run = 1
            best = max(best, run)

        tail = 1
        for idx in range(len(parsed) - 1, 0, -1):
            if parsed[idx] - parsed[idx - 1] == timedelta(days=1):
                tail += 1
            else:
                break
        return tail, best

    @staticmethod
    def _extract_hour(raw_ts: str) -> int | None:
        text = str(raw_ts or "")
        if len(text) >= 13 and text[10] in (" ", "T"):
            maybe_hour = text[11:13]
            if maybe_hour.isdigit():
                return int(maybe_hour)
        try:
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            return datetime.fromisoformat(text).hour
        except ValueError:
            return None

    @staticmethod
    def _parse_ts(raw: str) -> datetime | None:
        text = str(raw or "").strip()
        if not text:
            return None
        if len(text) == 19 and "T" not in text and " " in text:
            text = text.replace(" ", "T")
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None

    async def _rebuild_showcase(self, db: aiosqlite.Connection) -> None:
        cursor = await db.execute(
            "SELECT achievement_id, COUNT(*), MIN(unlocked_at), MAX(unlocked_at) "
            "FROM session_achievement_events GROUP BY achievement_id"
        )
        aggregates = {
            row[0]: {
                "count": int(row[1] or 0),
                "first_unlocked_at": row[2],
                "last_unlocked_at": row[3],
            }
            for row in await cursor.fetchall()
        }

        keep_ids = [item["id"] for item in ACHIEVEMENT_RULES]
        placeholders = ",".join("?" for _ in keep_ids)
        await db.execute(
            f"DELETE FROM session_achievement_showcase WHERE achievement_id NOT IN ({placeholders})",
            tuple(keep_ids),
        )

        for item in ACHIEVEMENT_RULES:
            agg = aggregates.get(item["id"])
            if agg:
                cursor = await db.execute(
                    "SELECT session_id FROM session_achievement_events "
                    "WHERE achievement_id = ? "
                    "ORDER BY unlocked_at DESC, id DESC LIMIT 1",
                    (item["id"],),
                )
                row = await cursor.fetchone()
                last_session_id = row[0] if row else ""
            else:
                last_session_id = ""

            await db.execute(
                "INSERT INTO session_achievement_showcase ("
                "achievement_id, achievement_name, achievement_desc, icon, "
                "unlock_count, first_unlocked_at, last_unlocked_at, last_session_id, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(achievement_id) DO UPDATE SET "
                "achievement_name=excluded.achievement_name, "
                "achievement_desc=excluded.achievement_desc, "
                "icon=excluded.icon, "
                "unlock_count=excluded.unlock_count, "
                "first_unlocked_at=excluded.first_unlocked_at, "
                "last_unlocked_at=excluded.last_unlocked_at, "
                "last_session_id=excluded.last_session_id, "
                "updated_at=CURRENT_TIMESTAMP",
                (
                    item["id"],
                    item["name"],
                    item["desc"],
                    item["icon"],
                    agg["count"] if agg else 0,
                    agg["first_unlocked_at"] if agg else None,
                    agg["last_unlocked_at"] if agg else None,
                    last_session_id,
                ),
            )

    @staticmethod
    async def _fetch_count(db: aiosqlite.Connection, sql: str) -> int:
        cursor = await db.execute(sql)
        row = await cursor.fetchone()
        return int((row[0] if row else 0) or 0)
