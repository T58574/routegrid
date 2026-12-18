"""Activity logging — log_activity() for all system events."""

import json
import logging
from datetime import date, timedelta

from memory.db import _db_lock, get_connection

logger = logging.getLogger(__name__)


async def create_timeline_table() -> None:
    db = await get_connection()
    try:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS activity_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                metadata TEXT DEFAULT '{}',
                tokens_used INTEGER DEFAULT 0,
                cost_usd REAL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_activity_log_type ON activity_log(type);
            CREATE INDEX IF NOT EXISTS idx_activity_log_created ON activity_log(created_at);
        """)
        await db.commit()
        logger.info("Timeline table initialized")
    finally:
        await db.close()


async def log_activity(
    type: str,
    title: str,
    metadata: dict = None,
    tokens_used: int = 0,
    cost_usd: float = 0.0,
) -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO activity_log (type, title, metadata, tokens_used, cost_usd) VALUES (?, ?, ?, ?, ?)",
                (type, title, json.dumps(metadata or {}), tokens_used, cost_usd),
            )
            await db.commit()
        finally:
            await db.close()


async def get_timeline(date_str: str) -> dict:
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, type, title, metadata, tokens_used, cost_usd, created_at "
                "FROM activity_log WHERE date(created_at) = ? ORDER BY created_at",
                (date_str,),
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()

    hours: dict[str, list] = {}
    total_tokens = 0
    sessions = 0
    tool_calls = 0

    for row in rows:
        event = {
            "id": row[0],
            "type": row[1],
            "title": row[2],
            "metadata": json.loads(row[3] or "{}"),
            "tokens_used": row[4],
            "cost_usd": row[5],
            "created_at": row[6],
        }
        hour = row[6][11:13]
        hours.setdefault(hour, []).append(event)
        total_tokens += row[4] or 0
        if row[1] == "session_start":
            sessions += 1
        elif row[1] == "tool_call":
            tool_calls += 1

    return {
        "date": date_str,
        "hours": hours,
        "stats": {
            "total_events": len(rows),
            "total_tokens": total_tokens,
            "sessions": sessions,
            "tool_calls": tool_calls,
        },
    }


async def get_timeline_stats(period: str) -> dict:
    today = date.today()
    if period == "day":
        since = today
    elif period == "week":
        since = today - timedelta(days=6)
    else:
        since = today - timedelta(days=29)

    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, type, title, metadata, tokens_used, cost_usd, created_at "
                "FROM activity_log WHERE date(created_at) >= ? ORDER BY created_at",
                (since.isoformat(),),
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()

    total_tokens = 0
    total_cost = 0.0
    sessions_count = 0
    tool_calls_count = 0
    tool_counts: dict[str, int] = {}
    active_hours: dict[str, int] = {}
    daily: dict[str, dict] = {}

    for row in rows:
        ev_type = row[1]
        tokens = row[4] or 0
        cost = row[5] or 0.0
        created_at = row[6]
        day_key = created_at[:10]
        hour_key = created_at[11:13]

        total_tokens += tokens
        total_cost += cost
        active_hours[hour_key] = active_hours.get(hour_key, 0) + 1

        if day_key not in daily:
            daily[day_key] = {"date": day_key, "events": 0, "tokens": 0}
        daily[day_key]["events"] += 1
        daily[day_key]["tokens"] += tokens

        if ev_type == "session_start":
            sessions_count += 1
        elif ev_type == "tool_call":
            tool_calls_count += 1
            tool_name = row[2] or "unknown"  # title = func_name for tool_call events
            tool_counts[tool_name] = tool_counts.get(tool_name, 0) + 1

    top_tools = sorted(
        [{"name": k, "count": v} for k, v in tool_counts.items()],
        key=lambda x: x["count"],
        reverse=True,
    )[:10]

    return {
        "period": period,
        "total_tokens": total_tokens,
        "total_cost": round(total_cost, 6),
        "total_events": len(rows),
        "sessions_count": sessions_count,
        "tool_calls_count": tool_calls_count,
        "top_tools": top_tools,
        "active_hours": active_hours,
        "daily_activity": sorted(daily.values(), key=lambda x: x["date"]),
    }
