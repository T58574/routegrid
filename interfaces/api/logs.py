"""Log viewer API — recent logs, LLM error analysis."""

import json
import logging
import os
from datetime import datetime

from fastapi import Depends, HTTPException, Query

from cli.logging_config import LOGS_DIR
from providers.base import Message as LLMMessage
from providers.base import TaskType

logger = logging.getLogger(__name__)


def _read_log_file(path: str, max_lines: int = 2000) -> list[dict]:
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines[-max_lines:]:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                entries.append({"ts": "", "level": "RAW", "name": "", "msg": line})
    except FileNotFoundError:
        pass
    return entries


def register_log_routes(app, auth_dep):
    @app.get("/api/logs/dates", dependencies=[Depends(auth_dep)])
    async def logs_dates():
        os.makedirs(LOGS_DIR, exist_ok=True)
        dates = set()
        for fname in os.listdir(LOGS_DIR):
            if fname.endswith(".log"):
                date_part = fname.replace("-errors.log", "").replace(".log", "")
                if len(date_part) == 10:
                    dates.add(date_part)
        return {"dates": sorted(dates, reverse=True)}

    @app.get("/api/logs/{date}", dependencies=[Depends(auth_dep)])
    async def logs_get_date(
        date: str, level: str = Query("all"), search: str = Query("")
    ):
        if not date or len(date) != 10:
            raise HTTPException(
                status_code=400, detail="Invalid date format (expected YYYY-MM-DD)"
            )
        path = os.path.join(LOGS_DIR, f"{date}.log")
        entries = _read_log_file(path)
        if level != "all":
            entries = [
                e for e in entries if e.get("level", "").upper() == level.upper()
            ]
        if search:
            sl = search.lower()
            entries = [
                e
                for e in entries
                if sl in e.get("msg", "").lower() or sl in e.get("name", "").lower()
            ]
        return {"date": date, "entries": entries, "total": len(entries)}

    @app.get("/api/logs/recent/errors", dependencies=[Depends(auth_dep)])
    async def logs_recent_errors(n: int = Query(50)):
        today = datetime.now().strftime("%Y-%m-%d")
        path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        entries = _read_log_file(path)
        return {"entries": entries[-n:], "total": len(entries)}

    @app.post("/api/logs/analyze", dependencies=[Depends(auth_dep)])
    async def logs_analyze(n: int = Query(30)):
        today = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        all_path = os.path.join(LOGS_DIR, f"{today}.log")

        errors = _read_log_file(error_path)[-n:]
        if not errors:
            all_entries = _read_log_file(all_path)
            errors = [
                e
                for e in all_entries
                if e.get("level") in ("ERROR", "CRITICAL", "WARNING")
            ][-n:]

        if not errors:
            return {
                "title": "Нет ошибок",
                "severity": "ok",
                "explanation": "В логах за сегодня нет ошибок.",
                "suggestion": "",
            }

        log_text = "\n".join(
            f"[{e.get('ts', '')}] {e.get('level', '')} {e.get('name', '')}: {e.get('msg', '')}"
            + (f"\n{e['exc'][:300]}" if e.get("exc") else "")
            for e in errors
        )

        prompt = f"""Analyze these application error logs. Respond in Russian. Return JSON only:
{{"title": "short error title (max 60 chars)", "severity": "error|warning|info", "explanation": "clear explanation of what went wrong (2-3 sentences)", "suggestion": "concrete fix suggestion (1-2 sentences)"}}

Logs:
{log_text[:3000]}"""

        orchestrator = app.state.orchestrator
        if not orchestrator:
            raise HTTPException(status_code=503, detail="Orchestrator not available")

        route = orchestrator.router.select_provider(
            TaskType.CHAT, prefer_light=True, max_tier=3
        )
        if not route:
            raise HTTPException(status_code=503, detail="No LLM provider available")

        provider, model = route
        try:
            completion, _, _ = await orchestrator.llm_gateway.complete(
                [
                    LLMMessage(
                        role="system",
                        content="You are a log analyzer. Return only valid JSON.",
                    ),
                    LLMMessage(role="user", content=prompt),
                ],
                TaskType.CHAT,
                provider=provider,
                model=model,
                prefer_light=True,
                purpose="logs_analyze",
            )
            if completion is None:
                raise ValueError("No provider available")
            content = completion.content.strip()
            import re as _re

            md = _re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
            if md:
                content = md.group(1).strip()
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("Not a dict")
            return result
        except Exception as e:
            logger.warning("logs_analyze fallback: %s", e)
            return {
                "title": "Ошибки в логах",
                "severity": "error",
                "explanation": f"Найдено {len(errors)} записей об ошибках. Анализ LLM недоступен: {e}",
                "suggestion": "Проверь логи вручную.",
            }

    @app.post("/api/logs/fix", dependencies=[Depends(auth_dep)])
    async def logs_fix(body: dict):
        error_title = body.get("title", "")
        explanation = body.get("explanation", "")
        suggestion = body.get("suggestion", "")
        today = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        errors = _read_log_file(error_path)[-20:]

        log_snippet = "\n".join(
            f"[{e.get('ts', '')}] {e.get('level', '')} {e.get('name', '')}: {e.get('msg', '')}"
            + (f"\n  -> {e['exc'][:400]}" if e.get("exc") else "")
            for e in errors
        )

        prompt = f"""You are a Python developer. Analyze this error and provide a concrete fix.
Respond in Russian. Be specific about what file and what code to change.

Error: {error_title}
Analysis: {explanation}
Initial suggestion: {suggestion}

Recent error logs:
{log_snippet[:2000]}

Provide a detailed fix with:
1. Root cause
2. Exact file/function to fix
3. Code change (before/after if applicable)"""

        orchestrator = app.state.orchestrator
        if not orchestrator:
            raise HTTPException(status_code=503, detail="Orchestrator not available")
        route = orchestrator.router.select_provider(
            TaskType.REASONING, prefer_light=False, max_tier=2
        )
        if not route:
            raise HTTPException(status_code=503, detail="No LLM provider available")
        provider, model = route
        try:
            completion, _, _ = await orchestrator.llm_gateway.complete(
                [LLMMessage(role="user", content=prompt)],
                TaskType.REASONING,
                provider=provider,
                model=model,
                prefer_light=False,
                max_tier=2,
                purpose="logs_fix",
            )
            if completion is None:
                raise HTTPException(status_code=503, detail="No provider available")
            return {"fix": completion.content}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/logs/report", dependencies=[Depends(auth_dep)])
    async def logs_report(date: str = Query(None)):
        if not date:
            date = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{date}-errors.log")
        all_path = os.path.join(LOGS_DIR, f"{date}.log")
        errors = _read_log_file(error_path)
        all_entries = _read_log_file(all_path)

        lines = [
            f"# NEXUS Error Report - {date}",
            f"Generated: {datetime.now().isoformat(timespec='seconds')}",
            "",
            "## Summary",
            f"- Total log entries: {len(all_entries)}",
            f"- Errors/Critical: {len([e for e in all_entries if e.get('level') in ('ERROR', 'CRITICAL')])}",
            f"- Warnings: {len([e for e in all_entries if e.get('level') == 'WARNING'])}",
            "",
            "## Errors",
        ]
        for e in errors:
            lines.append(
                f"\n### [{e.get('ts', '')}] {e.get('level', '')} - {e.get('name', '')}"
            )
            lines.append(f"{e.get('msg', '')}")
            if e.get("exc"):
                lines.append(f"\n```\n{e['exc'][:800]}\n```")

        if not errors:
            lines.append("_No errors found for this date._")

        return {"report": "\n".join(lines), "date": date, "error_count": len(errors)}
