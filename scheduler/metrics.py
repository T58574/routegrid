"""Scheduler metrics — per-job tracking of executed / failed / missed events.

Usage:
    from scheduler.metrics import scheduler_metrics
    scheduler_metrics.get_summary()        # global totals
    scheduler_metrics.get_per_job()        # breakdown by job_id
    scheduler_metrics.get_recent_errors()  # last N error details
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)

_MAX_RECENT_ERRORS = 50  # keep last N error records


@dataclass
class _JobStats:
    executed: int = 0
    failed: int = 0
    missed: int = 0
    last_success_ts: float | None = None
    last_error_ts: float | None = None
    last_error_msg: str = ""
    total_duration_s: float = 0.0  # cumulative execution time


@dataclass
class _ErrorRecord:
    job_id: str
    ts: float
    exception: str
    traceback: str = ""


class SchedulerMetrics:
    """Thread-safe, in-memory scheduler job metrics collector."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._jobs: dict[str, _JobStats] = defaultdict(_JobStats)
        self._recent_errors: list[_ErrorRecord] = []
        self._start_ts: float = time.time()

    # ── Recording API (called from event listeners) ──────────────

    def record_executed(self, job_id: str, duration_s: float = 0.0) -> None:
        with self._lock:
            s = self._jobs[job_id]
            s.executed += 1
            s.last_success_ts = time.time()
            s.total_duration_s += duration_s

    def record_failed(
        self, job_id: str, exception: str, traceback_str: str = ""
    ) -> None:
        with self._lock:
            s = self._jobs[job_id]
            s.failed += 1
            s.last_error_ts = time.time()
            s.last_error_msg = exception
            self._recent_errors.append(
                _ErrorRecord(
                    job_id=job_id,
                    ts=time.time(),
                    exception=exception,
                    traceback=traceback_str,
                )
            )
            if len(self._recent_errors) > _MAX_RECENT_ERRORS:
                self._recent_errors = self._recent_errors[-_MAX_RECENT_ERRORS:]

    def record_missed(self, job_id: str) -> None:
        with self._lock:
            s = self._jobs[job_id]
            s.missed += 1
            logger.warning("Scheduler job missed: %s (total missed: %d)", job_id, s.missed)

    # ── Query API ────────────────────────────────────────────────

    def get_summary(self) -> dict[str, Any]:
        """Return global totals: {executed, failed, missed, uptime_s}."""
        with self._lock:
            executed = sum(s.executed for s in self._jobs.values())
            failed = sum(s.failed for s in self._jobs.values())
            missed = sum(s.missed for s in self._jobs.values())
        return {
            "executed": executed,
            "failed": failed,
            "missed": missed,
            "uptime_s": round(time.time() - self._start_ts, 1),
        }

    def get_per_job(self) -> dict[str, dict[str, Any]]:
        """Return per-job breakdown."""
        with self._lock:
            result = {}
            for job_id, s in self._jobs.items():
                avg_dur = (s.total_duration_s / s.executed) if s.executed else 0.0
                result[job_id] = {
                    "executed": s.executed,
                    "failed": s.failed,
                    "missed": s.missed,
                    "avg_duration_s": round(avg_dur, 3),
                    "last_error": s.last_error_msg or None,
                }
            return result

    def get_recent_errors(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return last N error records."""
        with self._lock:
            return [
                {
                    "job_id": e.job_id,
                    "ts": e.ts,
                    "exception": e.exception,
                    "traceback": e.traceback[:500] if e.traceback else "",
                }
                for e in self._recent_errors[-limit:]
            ]

    def format_status_line(self) -> str:
        """Human-readable one-liner: '248/2/0' (executed/failed/missed)."""
        s = self.get_summary()
        return f"{s['executed']}/{s['failed']}/{s['missed']}"

    def reset(self) -> None:
        """Reset all metrics (useful for tests)."""
        with self._lock:
            self._jobs.clear()
            self._recent_errors.clear()
            self._start_ts = time.time()


# ── Singleton ────────────────────────────────────────────────────
scheduler_metrics = SchedulerMetrics()
