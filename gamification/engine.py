"""Gamification engine — XP, levels, achievements, streaks."""

import asyncio
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from memory.db import get_connection, _db_lock

logger = logging.getLogger(__name__)

LEVELS = [
    (1, "Intern", 0),
    (2, "Junior Dev", 100),
    (3, "Code Monkey", 300),
    (4, "Bug Hunter", 600),
    (5, "Script Wizard", 1000),
    (6, "Module Master", 1500),
    (7, "API Artisan", 2200),
    (8, "System Architect", 3000),
    (9, "Tech Lead", 4000),
    (10, "Code Sage", 5500),
    (11, "Engineering Oracle", 7500),
    (12, "Stack Overlord", 10000),
    (13, "Digital Demigod", 15000),
    (14, "Matrix Architect", 22000),
    (15, "NEXUS One", 30000),
]

ACHIEVEMENTS = [
    {"id": "first_blood", "name": "First Blood", "desc": "Первый коммит", "icon": "⚔️", "check": "commits >= 1"},
    {"id": "speed_runner", "name": "Speed Runner", "desc": "5 коммитов за день", "icon": "⚡", "check": "max_daily_commits >= 5"},
    {"id": "marathon_7", "name": "Marathon", "desc": "7 дней подряд", "icon": "🔥", "check": "best_streak >= 7"},
    {"id": "ironman_30", "name": "Ironman", "desc": "30 дней подряд", "icon": "💪", "check": "best_streak >= 30"},
    {"id": "night_owl", "name": "Night Owl", "desc": "Коммит 00:00-05:00", "icon": "🦉", "check": "has_night_commit"},
    {"id": "early_bird", "name": "Early Bird", "desc": "Коммит 05:00-08:00", "icon": "🐦", "check": "has_early_commit"},
    {"id": "bug_slayer", "name": "Bug Slayer", "desc": "10 багфиксов", "icon": "🐛", "check": "bugfixes >= 10"},
    {"id": "architect", "name": "Architect", "desc": "10 рефакторингов", "icon": "🏗️", "check": "refactors >= 10"},
    {"id": "feature_factory", "name": "Feature Factory", "desc": "10 фич", "icon": "🏭", "check": "features >= 10"},
    {"id": "centurion", "name": "Centurion", "desc": "100 коммитов", "icon": "🏛️", "check": "commits >= 100"},
    {"id": "thousand", "name": "Thousand", "desc": "1000 коммитов", "icon": "👑", "check": "commits >= 1000"},
    {"id": "line_lord", "name": "Line Lord", "desc": "10000 строк", "icon": "📜", "check": "total_lines >= 10000"},
    {"id": "multifile", "name": "Multi-file Master", "desc": "Коммит 10+ файлов", "icon": "📂", "check": "max_files_in_commit >= 10"},
    {"id": "weekend_warrior", "name": "Weekend Warrior", "desc": "Сб+Вс одних выходных", "icon": "🗡️", "check": "has_weekend_pair"},
]

COMMIT_PATTERNS = {
    "feature": re.compile(r"(?i)^(feat|add|new|implement|create)\b"),
    "bugfix": re.compile(r"(?i)^(fix|bug|hotfix|patch|resolve)\b"),
    "refactor": re.compile(r"(?i)^(refactor|clean|restructure|reorganize|simplify)\b"),
    "docs": re.compile(r"(?i)^(doc|docs|readme|comment)\b"),
}

XP_BASE = 10
XP_FEATURE_BONUS = 40
XP_BUGFIX_BONUS = 25
XP_REFACTOR_BONUS = 15
XP_DOCS_BONUS = 5
STREAK_BONUS_PCT = 0.10


def _detect_commit_type(message: str) -> str:
    for commit_type, pattern in COMMIT_PATTERNS.items():
        if pattern.match(message):
            return commit_type
    return "other"


def _calc_xp(commit_type: str, lines_changed: int, streak: int) -> int:
    base = XP_BASE
    bonus = {
        "feature": XP_FEATURE_BONUS,
        "bugfix": XP_BUGFIX_BONUS,
        "refactor": XP_REFACTOR_BONUS,
        "docs": XP_DOCS_BONUS,
    }.get(commit_type, 0)
    lines_xp = min(lines_changed // 10, 50)
    streak_mult = 1.0 + min(streak * STREAK_BONUS_PCT, 1.0)
    return int((base + bonus + lines_xp) * streak_mult)


def _get_level(xp: int) -> tuple[int, str, int]:
    """Returns (level, name, next_level_xp)."""
    current = LEVELS[0]
    for level_data in LEVELS:
        if xp >= level_data[2]:
            current = level_data
        else:
            return current[0], current[1], level_data[2]
    return current[0], current[1], current[2]


def _check_achievement(check: str, stats: dict) -> bool:
    """Evaluate simple 'field op value' check against stats dict."""
    check = check.strip()
    if check in stats:
        return bool(stats[check])
    for op in (">=", "<=", "==", ">", "<"):
        if op in check:
            parts = check.split(op, 1)
            field = parts[0].strip()
            try:
                val = int(parts[1].strip())
            except ValueError:
                return False
            actual = stats.get(field, 0)
            if op == ">=":
                return actual >= val
            if op == "<=":
                return actual <= val
            if op == "==":
                return actual == val
            if op == ">":
                return actual > val
            if op == "<":
                return actual < val
    return False


def _parse_git_output(raw: str) -> list[dict]:
    """Parse git log --format='%H|%s|%aI|%an' --numstat output."""
    commits = []
    current = None
    for line in raw.splitlines():
        if "|" in line and len(line.split("|")) >= 3:
            parts = line.split("|", 3)
            if len(parts[0]) == 40:
                if current is not None:
                    commits.append(current)
                current = {
                    "hash": parts[0],
                    "message": parts[1],
                    "datetime": parts[2],
                    "author": parts[3] if len(parts) > 3 else "",
                    "files_changed": 0,
                    "lines_added": 0,
                    "lines_deleted": 0,
                }
                continue
        if current is not None and line.strip():
            stat_parts = line.split("\t")
            if len(stat_parts) >= 2:
                try:
                    added = int(stat_parts[0]) if stat_parts[0] != "-" else 0
                    deleted = int(stat_parts[1]) if stat_parts[1] != "-" else 0
                    current["lines_added"] += added
                    current["lines_deleted"] += deleted
                    current["files_changed"] += 1
                except (ValueError, IndexError):
                    pass
    if current is not None:
        commits.append(current)
    return commits


class GamificationEngine:
    def __init__(self, db_factory=None):
        self._db = db_factory or get_connection

    async def register_project(self, name: str, git_path: str) -> dict:
        async with _db_lock:
            db = await self._db()
            try:
                await db.execute(
                    "INSERT OR IGNORE INTO gam_projects (name, git_path) VALUES (?, ?)",
                    (name, git_path),
                )
                await db.commit()
                cursor = await db.execute(
                    "SELECT id, name, git_path, created_at FROM gam_projects WHERE name = ?",
                    (name,),
                )
                row = await cursor.fetchone()
                project_id = row[0]
                await db.execute(
                    "INSERT OR IGNORE INTO gam_profile (project_id) VALUES (?)",
                    (project_id,),
                )
                await db.commit()
                return {"id": row[0], "name": row[1], "git_path": row[2], "created_at": row[3]}
            finally:
                await db.close()

    async def get_project(self, name: str) -> dict | None:
        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT id, name, git_path, created_at FROM gam_projects WHERE name = ?",
                    (name,),
                )
                row = await cursor.fetchone()
                if not row:
                    return None
                return {"id": row[0], "name": row[1], "git_path": row[2], "created_at": row[3]}
            finally:
                await db.close()

    async def get_projects(self) -> list[dict]:
        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT id, name, git_path, created_at FROM gam_projects ORDER BY created_at DESC"
                )
                rows = await cursor.fetchall()
                return [{"id": r[0], "name": r[1], "git_path": r[2], "created_at": r[3]} for r in rows]
            finally:
                await db.close()

    async def scan(self, project_name: str) -> dict:
        project = await self.get_project(project_name)
        if not project:
            raise ValueError(f"Project '{project_name}' not found")

        git_path = project["git_path"]
        project_id = project["id"]

        try:
            proc = await asyncio.create_subprocess_exec(
                "git", "-C", git_path, "log",
                "--format=%H|%s|%aI|%an",
                "--numstat",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
        except (FileNotFoundError, asyncio.TimeoutError) as e:
            logger.error("git log failed: %s", e)
            return {"new_commits": 0, "xp_earned": 0, "level_up": False, "new_achievements": []}

        if proc.returncode != 0:
            logger.error("git log error: %s", stderr.decode(errors="replace"))
            return {"new_commits": 0, "xp_earned": 0, "level_up": False, "new_achievements": []}

        # Windows git outputs in system encoding (cp1251), not UTF-8
        for enc in ("utf-8", "cp1251", "latin-1"):
            try:
                raw = stdout.decode(enc)
                break
            except (UnicodeDecodeError, ValueError):
                continue
        else:
            raw = stdout.decode("utf-8", errors="replace")
        commits = _parse_git_output(raw)

        if not commits:
            return {"new_commits": 0, "xp_earned": 0, "level_up": False, "new_achievements": []}

        new_commits_data = []
        total_xp_earned = 0
        new_level = 1
        old_level = 1
        new_achievements = []

        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT commit_hash FROM gam_events WHERE project_id = ?",
                    (project_id,),
                )
                existing = {row[0] for row in await cursor.fetchall()}

                cursor = await db.execute(
                    "SELECT xp, level, streak_current, streak_best, last_active_date, "
                    "total_commits, total_lines, features, bugfixes, refactors "
                    "FROM gam_profile WHERE project_id = ?",
                    (project_id,),
                )
                profile_row = await cursor.fetchone()
                if not profile_row:
                    await db.execute(
                        "INSERT OR IGNORE INTO gam_profile (project_id) VALUES (?)",
                        (project_id,),
                    )
                    await db.commit()
                    xp, old_level, streak_cur, streak_best, last_active = 0, 1, 0, 0, None
                    total_commits, total_lines, features, bugfixes, refactors = 0, 0, 0, 0, 0
                else:
                    xp, old_level, streak_cur, streak_best, last_active = profile_row[:5]
                    total_commits, total_lines, features, bugfixes, refactors = profile_row[5:]

                new_commits_data = [c for c in commits if c["hash"] not in existing]

                for commit in new_commits_data:
                    commit_type = _detect_commit_type(commit["message"])
                    lines = commit["lines_added"] + commit["lines_deleted"]
                    xp_earned = _calc_xp(commit_type, lines, streak_cur)
                    total_xp_earned += xp_earned

                    total_commits += 1
                    total_lines += lines
                    if commit_type == "feature":
                        features += 1
                    elif commit_type == "bugfix":
                        bugfixes += 1
                    elif commit_type == "refactor":
                        refactors += 1

                    await db.execute(
                        "INSERT OR IGNORE INTO gam_events "
                        "(project_id, commit_hash, event_type, xp_earned, lines_changed, files_changed, commit_date) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (project_id, commit["hash"], commit_type, xp_earned,
                         lines, commit["files_changed"], commit["datetime"]),
                    )

                today_str = date.today().isoformat()
                if last_active is None:
                    streak_cur = 1 if new_commits_data else 0
                elif last_active == today_str:
                    pass
                else:
                    try:
                        last_date = date.fromisoformat(last_active)
                        diff = (date.today() - last_date).days
                        if diff == 1 and new_commits_data:
                            streak_cur += 1
                        elif diff > 1:
                            streak_cur = 1 if new_commits_data else 0
                    except ValueError:
                        streak_cur = 1 if new_commits_data else 0

                if new_commits_data:
                    last_active = today_str
                streak_best = max(streak_best, streak_cur)

                xp += total_xp_earned
                new_level, _, _ = _get_level(xp)

                await db.execute(
                    "UPDATE gam_profile SET xp=?, level=?, streak_current=?, streak_best=?, "
                    "last_active_date=?, total_commits=?, total_lines=?, features=?, bugfixes=?, refactors=? "
                    "WHERE project_id=?",
                    (xp, new_level, streak_cur, streak_best, last_active,
                     total_commits, total_lines, features, bugfixes, refactors, project_id),
                )

                stats = await self._build_stats_dict(db, project_id, total_commits, total_lines,
                                                      features, bugfixes, refactors, streak_best)

                cursor = await db.execute(
                    "SELECT achievement_id FROM gam_achievements WHERE project_id = ?",
                    (project_id,),
                )
                unlocked_ids = {row[0] for row in await cursor.fetchall()}

                for ach in ACHIEVEMENTS:
                    if ach["id"] not in unlocked_ids and _check_achievement(ach["check"], stats):
                        await db.execute(
                            "INSERT OR IGNORE INTO gam_achievements (project_id, achievement_id) VALUES (?, ?)",
                            (project_id, ach["id"]),
                        )
                        new_achievements.append(ach)

                await db.commit()
            finally:
                await db.close()

        return {
            "new_commits": len(new_commits_data),
            "xp_earned": total_xp_earned,
            "level_up": new_level > old_level,
            "new_achievements": new_achievements,
        }

    async def _build_stats_dict(self, db, project_id: int, total_commits: int, total_lines: int,
                                 features: int, bugfixes: int, refactors: int, best_streak: int) -> dict:
        stats = {
            "commits": total_commits,
            "total_lines": total_lines,
            "features": features,
            "bugfixes": bugfixes,
            "refactors": refactors,
            "best_streak": best_streak,
            "max_daily_commits": 0,
            "max_files_in_commit": 0,
            "has_night_commit": False,
            "has_early_commit": False,
            "has_weekend_pair": False,
        }

        cursor = await db.execute(
            "SELECT commit_date, files_changed FROM gam_events WHERE project_id = ?",
            (project_id,),
        )
        events = await cursor.fetchall()

        daily_counts: dict[str, int] = defaultdict(int)
        weekend_days: dict[str, set] = defaultdict(set)

        for commit_date_str, files_changed in events:
            if not commit_date_str:
                continue
            try:
                dt = datetime.fromisoformat(commit_date_str)
            except (ValueError, TypeError):
                continue

            day_key = dt.date().isoformat()
            daily_counts[day_key] += 1

            hour = dt.hour
            if 0 <= hour < 5:
                stats["has_night_commit"] = True
            elif 5 <= hour < 8:
                stats["has_early_commit"] = True

            weekday = dt.weekday()
            if weekday == 5:
                week_key = str((dt.isocalendar()[0], dt.isocalendar()[1]))
                weekend_days[week_key].add("sat")
            elif weekday == 6:
                week_key = str((dt.isocalendar()[0], dt.isocalendar()[1]))
                weekend_days[week_key].add("sun")

            if files_changed and files_changed > stats["max_files_in_commit"]:
                stats["max_files_in_commit"] = files_changed

        if daily_counts:
            stats["max_daily_commits"] = max(daily_counts.values())

        for week_days in weekend_days.values():
            if "sat" in week_days and "sun" in week_days:
                stats["has_weekend_pair"] = True
                break

        return stats

    async def get_profile(self, project_name: str) -> dict:
        project = await self.get_project(project_name)
        if not project:
            raise ValueError(f"Project '{project_name}' not found")

        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT xp, level, streak_current, streak_best, last_active_date, "
                    "total_commits, total_lines, features, bugfixes, refactors "
                    "FROM gam_profile WHERE project_id = ?",
                    (project["id"],),
                )
                row = await cursor.fetchone()
                if not row:
                    return {}
                xp, level, streak_cur, streak_best, last_active = row[:5]
                total_commits, total_lines, features, bugfixes, refactors = row[5:]

                level_num, level_name, next_xp = _get_level(xp)
                prev_xp = LEVELS[level_num - 1][2] if level_num > 0 else 0
                span = next_xp - prev_xp if next_xp > prev_xp else 1
                progress = min(100, int((xp - prev_xp) / span * 100))

                return {
                    "project": project_name,
                    "xp": xp,
                    "level": level_num,
                    "level_name": level_name,
                    "next_level_xp": next_xp,
                    "prev_level_xp": prev_xp,
                    "level_progress_pct": progress,
                    "streak_current": streak_cur,
                    "streak_best": streak_best,
                    "last_active_date": last_active,
                    "total_commits": total_commits,
                    "total_lines": total_lines,
                    "features": features,
                    "bugfixes": bugfixes,
                    "refactors": refactors,
                }
            finally:
                await db.close()

    async def get_achievements(self, project_name: str) -> list[dict]:
        project = await self.get_project(project_name)
        if not project:
            raise ValueError(f"Project '{project_name}' not found")

        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT achievement_id, unlocked_at FROM gam_achievements WHERE project_id = ?",
                    (project["id"],),
                )
                unlocked = {row[0]: row[1] for row in await cursor.fetchall()}
            finally:
                await db.close()

        result = []
        for ach in ACHIEVEMENTS:
            entry = dict(ach)
            entry["unlocked"] = ach["id"] in unlocked
            entry["unlocked_at"] = unlocked.get(ach["id"])
            result.append(entry)
        return result

    async def get_activity(self, project_name: str, days: int = 30) -> list[dict]:
        project = await self.get_project(project_name)
        if not project:
            raise ValueError(f"Project '{project_name}' not found")

        since = (date.today() - timedelta(days=days)).isoformat()
        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT DATE(commit_date) as day, COUNT(*) as commits, "
                    "SUM(xp_earned) as xp, SUM(lines_changed) as lines "
                    "FROM gam_events WHERE project_id = ? AND commit_date >= ? "
                    "GROUP BY day ORDER BY day ASC",
                    (project["id"], since),
                )
                rows = await cursor.fetchall()
                return [{"date": r[0], "commits": r[1], "xp_earned": r[2] or 0, "lines": r[3] or 0} for r in rows]
            finally:
                await db.close()

    async def get_stats(self, project_name: str) -> dict:
        project = await self.get_project(project_name)
        if not project:
            raise ValueError(f"Project '{project_name}' not found")

        async with _db_lock:
            db = await self._db()
            try:
                cursor = await db.execute(
                    "SELECT xp, level, streak_current, streak_best, total_commits, total_lines, "
                    "features, bugfixes, refactors FROM gam_profile WHERE project_id = ?",
                    (project["id"],),
                )
                row = await cursor.fetchone()
                if not row:
                    return {}
                xp, level, streak_cur, streak_best = row[:4]
                total_commits, total_lines, features, bugfixes, refactors = row[4:]

                cursor = await db.execute(
                    "SELECT COUNT(*) FROM gam_achievements WHERE project_id = ?",
                    (project["id"],),
                )
                ach_count = (await cursor.fetchone())[0]

                cursor = await db.execute(
                    "SELECT event_type, COUNT(*) FROM gam_events WHERE project_id = ? GROUP BY event_type",
                    (project["id"],),
                )
                type_breakdown = {r[0]: r[1] for r in await cursor.fetchall()}

                _, level_name, next_xp = _get_level(xp)
                return {
                    "project": project_name,
                    "xp": xp,
                    "level": level,
                    "level_name": level_name,
                    "next_level_xp": next_xp,
                    "streak_current": streak_cur,
                    "streak_best": streak_best,
                    "total_commits": total_commits,
                    "total_lines": total_lines,
                    "features": features,
                    "bugfixes": bugfixes,
                    "refactors": refactors,
                    "achievements_unlocked": ach_count,
                    "achievements_total": len(ACHIEVEMENTS),
                    "type_breakdown": type_breakdown,
                }
            finally:
                await db.close()
