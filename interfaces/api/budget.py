"""Budget API — stats, limits, background monitor."""

import logging

from fastapi import Depends
from fastapi.responses import JSONResponse

from interfaces.api.models import SetBudgetLimitRequest
from memory import budget as budget_module
from utils.async_utils import safe_bg

logger = logging.getLogger(__name__)


def register_budget_routes(app, auth_dep):
    @app.get("/api/budget/stats")
    async def get_budget_stats(_=Depends(auth_dep)):
        return JSONResponse(await budget_module.get_budget_stats())

    @app.get("/api/budget/limits")
    async def get_budget_limits(_=Depends(auth_dep)):
        return JSONResponse(await budget_module.get_budget_limits())

    @app.post("/api/budget/limits")
    async def set_budget_limit(body: SetBudgetLimitRequest, _=Depends(auth_dep)):
        await budget_module.set_budget_limit(
            body.provider,
            body.day_limit_usd,
            body.month_limit_usd,
        )
        return {"ok": True}

    async def _budget_monitor():
        while True:
            import asyncio

            await asyncio.sleep(300)
            try:
                alerts = await budget_module.check_budget_alerts()
                has_alert = False
                for alert in alerts:
                    if app.state.notifier:
                        await app.state.notifier.send_event("budget_alert", alert)
                        has_alert = True
                if has_alert and app.state.notifier:
                    stats = await budget_module.get_budget_stats()
                    await app.state.notifier.send_dashboard_update("budget", stats)
            except Exception as e:
                logger.warning("Budget monitor error: %s", e)

    @app.on_event("startup")
    async def _start_budget_monitor():
        safe_bg(_budget_monitor(), "budget_monitor")
