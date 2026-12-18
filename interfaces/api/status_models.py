"""Status models API — system health and diagnostics."""

import asyncio
import time

import psutil
from fastapi import Depends, HTTPException
from starlette.requests import Request

from providers.base import Message, TaskType


def register_status_model_routes(app, auth_dep):
    @app.get("/api/status")
    async def get_status(_=Depends(auth_dep)):
        cpu = await asyncio.to_thread(psutil.cpu_percent, 0.5)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")

        router = app.state.orchestrator.router
        providers = []
        for name, provider in router.providers.items():
            providers.append(
                {
                    "name": name,
                    "available": provider.is_available(),
                    "on_cooldown": router._is_on_cooldown(name),
                }
            )

        return {
            "cpu_percent": cpu,
            "ram_percent": ram.percent,
            "ram_used_gb": round(ram.used / 1e9, 2),
            "ram_total_gb": round(ram.total / 1e9, 2),
            "disk_percent": disk.percent,
            "disk_used_gb": round(disk.used / 1e9, 2),
            "disk_total_gb": round(disk.total / 1e9, 2),
            "providers": providers,
            "tools_count": len(app.state.orchestrator.tools._tools),
        }

    @app.get("/api/health-check")
    async def api_health_check(_=Depends(auth_dep)):
        router = app.state.orchestrator.router
        results = {}
        for name, provider in router.providers.items():
            try:
                result = await asyncio.wait_for(provider.health_check(), timeout=15)
                models = []
                for chain in getattr(provider, "MODEL_CHAINS", {}).values():
                    for m in chain:
                        if m not in models:
                            models.append(m)
                for chain in getattr(provider, "MODEL_CHAINS_LIGHT", {}).values():
                    for m in chain:
                        if m not in models:
                            models.append(m)
                result["models"] = models
                results[name] = result
            except asyncio.TimeoutError:
                results[name] = {
                    "ok": False,
                    "latency_ms": 15000,
                    "error": "Timeout (15s)",
                    "models": [],
                }
            except Exception as e:
                results[name] = {
                    "ok": False,
                    "latency_ms": 0,
                    "error": str(e)[:200],
                    "models": [],
                }
        app.state.last_health_check = results
        return {"providers": results}

    @app.post("/api/models/test")
    async def api_models_test(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        provider_name = body.get("provider")
        model = body.get("model")
        if not provider_name or not model:
            raise HTTPException(
                status_code=400, detail="provider and model are required"
            )

        orchestrator = app.state.orchestrator
        router = orchestrator.router
        provider = router.providers.get(provider_name)
        if not provider:
            raise HTTPException(
                status_code=400, detail=f"Provider '{provider_name}' not found"
            )

        t0 = time.time()
        try:
            result_tuple = await asyncio.wait_for(
                orchestrator.llm_gateway.complete(
                    [Message(role="user", content="Say hi")],
                    TaskType.CHAT,
                    provider=provider,
                    model=model,
                    purpose="status_model_test",
                ),
                timeout=20,
            )
            result = result_tuple[0]
            if result is None:
                raise RuntimeError("No provider available")
            latency_ms = int((time.time() - t0) * 1000)
            return {
                "ok": True,
                "provider": provider_name,
                "model": model,
                "latency_ms": latency_ms,
                "error": None,
                "tokens": {
                    "input": result.input_tokens,
                    "output": result.output_tokens,
                },
            }
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "provider": provider_name,
                "model": model,
                "latency_ms": 20000,
                "error": "Timeout (20s)",
                "tokens": {"input": 0, "output": 0},
            }
        except Exception as e:
            latency_ms = int((time.time() - t0) * 1000)
            return {
                "ok": False,
                "provider": provider_name,
                "model": model,
                "latency_ms": latency_ms,
                "error": str(e)[:500],
                "tokens": {"input": 0, "output": 0},
            }
