"""Scheduler package — APScheduler-driven periodic jobs with metrics.

Quick access:
    from scheduler import scheduler_metrics
    from scheduler.jobs import get_scheduler, setup_scheduler
    from scheduler.jobs import get_metrics_summary, get_metrics_per_job, get_metrics_status_line
"""

from scheduler.metrics import scheduler_metrics

__all__ = ["scheduler_metrics"]
