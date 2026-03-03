import logging

from fastapi import Depends, HTTPException
from starlette.requests import Request

from providers.base import TaskType
from providers.loader import (
    _DEFAULT_CONFIG_PATH,
    create_providers,
    get_routing_table,
    reload_config,
    save_config,
    validate_config,
)

logger = logging.getLogger(__name__)


def register_model_admin_routes(app, auth_dep):
    @app.get("/api/models")
    async def get_models(_=Depends(auth_dep)):
        router = app.state.orchestrator.router
        providers_info = {}
        for name, provider in router.providers.items():
            chains = {}
            for tt, models in getattr(provider, "MODEL_CHAINS", {}).items():
                tt_key = tt.value if hasattr(tt, "value") else str(tt)
                chains[tt_key] = models
            chains_light = {}
            for tt, models in getattr(provider, "MODEL_CHAINS_LIGHT", {}).items():
                tt_key = tt.value if hasattr(tt, "value") else str(tt)
                chains_light[tt_key] = models
            providers_info[name] = {
                "available": provider.is_available(),
                "on_cooldown": router._is_on_cooldown(name),
                "quota": provider.get_quota_percent(),
                "supports_tools": getattr(provider, "supports_tools", False),
                "supports_streaming": getattr(provider, "supports_streaming", False),
                "chains": chains,
                "chains_light": chains_light,
            }
        routing_info = {}
        for tt, pnames in router.ROUTING_TABLE.items():
            routing_info[tt.value if hasattr(tt, "value") else str(tt)] = pnames
        routing_light_info = {}
        for tt, pnames in router.ROUTING_TABLE_LIGHT.items():
            routing_light_info[tt.value if hasattr(tt, "value") else str(tt)] = pnames
        model_metadata = getattr(router, "_model_metadata", {})
        if not model_metadata:
            for provider in router.providers.values():
                md = getattr(provider, "model_metadata", None)
                if md:
                    model_metadata = md
                    break
        return {
            "providers": providers_info,
            "routing": routing_info,
            "routing_light": routing_light_info,
            "model_metadata": model_metadata,
        }

    @app.post("/api/models/reload")
    async def post_models_reload(_=Depends(auth_dep)):
        router = app.state.orchestrator.router
        try:
            config = reload_config()
            new_routing, new_routing_light = get_routing_table(config)
            new_providers = create_providers(config)

            router.providers.clear()
            router.update_config(new_routing, new_routing_light)
            registered = []
            for prov in new_providers:
                try:
                    if prov.is_available():
                        router.register(prov)
                        registered.append(prov.name)
                except Exception as e:
                    logger.warning("Failed to register %s: %s", prov.name, e)

            summary_route = router.select_provider(TaskType.CHAT)
            if summary_route:
                sprov, smodel = summary_route
                app.state.orchestrator.context.summarizer.configure(sprov, smodel)

            logger.info("Models config reloaded via web API. Providers: %s", registered)
            return {"ok": True, "providers": registered}
        except Exception as e:
            logger.error("Models reload failed: %s", e)
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/models/config")
    async def get_models_config(_=Depends(auth_dep)):
        with open(_DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as f:
            raw_yaml = f.read()
        config = reload_config()
        return {
            "raw": raw_yaml,
            "parsed": {
                "providers": config.providers,
                "routing": config.routing,
                "model_metadata": config.model_metadata,
            },
        }

    @app.post("/api/models/validate")
    async def post_models_validate(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        raw_yaml = body.get("yaml", "")
        errors = validate_config(raw_yaml)
        return {"valid": len(errors) == 0, "errors": errors}

    @app.put("/api/models/config")
    async def put_models_config(request: Request, _=Depends(auth_dep)):
        import shutil

        body = await request.json()

        if "yaml" in body:
            raw_yaml = body["yaml"]
        elif "config" in body:
            import yaml as _yaml

            raw_yaml = _yaml.dump(
                body["config"],
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        else:
            raise HTTPException(status_code=400, detail="Provide 'yaml' or 'config'")

        errors = validate_config(raw_yaml)
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})

        backup_path = _DEFAULT_CONFIG_PATH + ".bak"
        shutil.copy2(_DEFAULT_CONFIG_PATH, backup_path)

        save_config(_DEFAULT_CONFIG_PATH, raw_yaml)

        router = app.state.orchestrator.router
        try:
            config = reload_config()
            new_routing, new_routing_light = get_routing_table(config)
            new_providers = create_providers(config)

            router.providers.clear()
            router.update_config(new_routing, new_routing_light)
            registered = []
            for prov in new_providers:
                try:
                    if prov.is_available():
                        router.register(prov)
                        registered.append(prov.name)
                except Exception as e:
                    logger.warning("Failed to register %s: %s", prov.name, e)

            summary_route = router.select_provider(TaskType.CHAT)
            if summary_route:
                sprov, smodel = summary_route
                app.state.orchestrator.context.summarizer.configure(sprov, smodel)

            logger.info("Models config saved & reloaded. Providers: %s", registered)
            return {"ok": True, "providers": registered}
        except Exception as e:
            try:
                shutil.copy2(backup_path, _DEFAULT_CONFIG_PATH)
                logger.error("Config save failed, restored backup: %s", e)
                raise HTTPException(
                    status_code=500, detail=f"Reload failed, config restored: {e}"
                )
            except HTTPException:
                raise
            except Exception as restore_err:
                logger.error(
                    "Config save failed AND backup restore failed: %s", restore_err
                )
                raise HTTPException(
                    status_code=500,
                    detail=f"Reload failed, backup restore also failed: {e}",
                )
