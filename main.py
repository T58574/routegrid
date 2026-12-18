"""NEXUS bootstrap — initializes all components and starts the web server."""

import asyncio
import logging
import os
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Windows ProactorEventLoop fix: suppress "Event loop is closed" RuntimeError
# that fires when GC collects subprocess transports after the loop has closed.
# This is a well-known CPython bug on Windows (affects Python 3.8-3.12+).
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    from asyncio.proactor_events import _ProactorBasePipeTransport  # type: ignore[attr-defined]

    _original_del = _ProactorBasePipeTransport.__del__

    def _silenced_transport_del(self, _warn=warnings.warn):  # noqa: ANN001,B008
        try:
            _original_del(self, _warn)
        except (RuntimeError, ValueError, OSError):
            pass

    _ProactorBasePipeTransport.__del__ = _silenced_transport_del

from config import settings
from cli import print_banner, setup_logging, StartupDisplay
from memory.manager import MemoryManager
from memory.storage import get_backend
from memory.summarizer import Summarizer
from memory.db import get_connection, init_db, close_pool
from tools.registry import ToolRegistry
from tools.app_database import AppDatabase
from providers.base import TaskType
from providers.loader import load_config, create_providers, get_routing_table
from core.router import ProviderRouter
from core.context import ConversationContext
from core.orchestrator import Orchestrator
from core.skills import SkillRouter
from interfaces.web_server import create_web_app, start_web_server
from memory.sessions import SessionManager
from interfaces.notifier import NotificationService
from utils.translator import Translator
from tools.factory_tools import set_mcp_manager_ref
from mcp_factory.builder import set_router_ref
from core.hooks import HookManager
from core.pipelines import PipelineEngine
from core.session import StateTracker
from tools.pipeline_tool import set_pipeline_engine
from gamification.engine import GamificationEngine
from gamification.session_achievements import SessionAchievementsService
from memory.core_memory import CoreMemoryManager
from memory.fact_store import FactStore
from memory.extractor import MemoryExtractor
from core.rugad import RugadEngine
from core.soul import SoulEngine
from tools.memory_tools import set_memory_refs, set_context_ref

logger = logging.getLogger("NEXUS")


@dataclass
class NexusState:
    """Holds refs to all NEXUS components."""

    router: ProviderRouter | None = None
    orchestrator: Orchestrator | None = None
    memory: MemoryManager | None = None
    summarizer: Summarizer | None = None
    web_app: object = None  # FastAPI, avoid circular import
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    auth_token: str = ""
    web_public_host: str = ""
    storage_name: str = ""
    tools_count: int = 0
    skills_count: int = 0
    provider_names: list[str] = field(default_factory=list)
    mcp_manager: object = None  # MCPManager, avoid circular import
    notifier: NotificationService | None = None


async def initialize_nexus(write_callback: Optional[Callable] = None):
    """Initialize all NEXUS components. Returns NexusState."""

    startup = StartupDisplay(write_callback=write_callback)

    # Initialize DB schema (notes, reminders, etc.)
    await init_db()
    startup.step("Database")

    session_achievements = SessionAchievementsService(get_connection)
    session_manager = SessionManager(
        get_connection,
        achievements_service=session_achievements,
    )

    # Storage backend (SQLite)
    storage = await get_backend(settings)
    storage_name = type(storage).__name__.replace("Backend", "")
    startup.step("Storage", detail=storage_name)

    # Memory manager
    memory = MemoryManager(storage=storage)
    await memory.initialize()
    startup.step("Memory")

    # Core memory (self-editable, always in context)
    core_memory = CoreMemoryManager(get_connection)
    await core_memory.initialize()
    startup.step("CoreMemory")

    # Semantic fact store
    fact_store = FactStore(get_connection)
    memory.fact_store = fact_store

    # Summarizer (provider configured after router is ready)
    summarizer = Summarizer()

    # ── Parallel batch: tools + providers + app_db (independent of each other) ──
    tools = ToolRegistry()
    tools.register_all_tools()
    skill_router = SkillRouter(tool_registry=tools)
    startup.step(
        "Tools",
        detail=f"{len(tools.list_tools())} tools, {len(skill_router._skills)} skills",
    )

    # Providers (sync — reads YAML, creates provider objects)
    model_config = load_config()
    routing_table, routing_table_light = get_routing_table(model_config)
    router = ProviderRouter(routing_table, routing_table_light)

    # Run slow I/O in parallel: MCP start + AppDatabase scan + provider registration
    async def _init_mcp():
        nonlocal tools
        try:
            from mcp_client import MCPManager

            mgr = MCPManager(tool_registry=tools)
            results = await mgr.start()
            return mgr, results
        except Exception as e:
            return None, e

    async def _init_app_db():
        db = AppDatabase()
        await asyncio.wait_for(asyncio.to_thread(db.initialize), timeout=30)
        return db

    mcp_result, app_db = await asyncio.gather(
        _init_mcp(),
        _init_app_db(),
    )

    # Process MCP result
    mcp_manager = None
    if isinstance(mcp_result, tuple):
        mcp_mgr, mcp_res = mcp_result
        if mcp_mgr and isinstance(mcp_res, dict):
            mcp_manager = mcp_mgr
            connected = [n for n, ok in mcp_res.items() if ok]
            if connected:
                startup.step("MCP", detail=f"{', '.join(connected)}")
            else:
                startup.step("MCP", status="skip", detail="no servers")
        else:
            startup.step("MCP", status="warn", detail=str(mcp_res))

    # Wire MCP manager to factory tool (for deploy/remove)
    if mcp_manager:
        set_mcp_manager_ref(mcp_manager)

    startup.step("AppDatabase")

    # Register providers
    failed_providers = []
    for provider in create_providers(model_config):
        try:
            if provider.is_available():
                router.register(provider)
        except Exception as e:
            failed_providers.append(provider.name)
            logger.warning(f"Failed to register provider {provider.name}: {e}")

    provider_names = list(router.providers.keys())
    if failed_providers:
        startup.step(
            "Providers",
            status="warn",
            detail=f"{', '.join(provider_names)} (failed: {', '.join(failed_providers)})",
        )
    else:
        startup.step(
            "Providers", detail=", ".join(provider_names) if provider_names else "none"
        )

    # Context with cloud persistence, summarization, and session context
    context = ConversationContext(
        storage=storage,
        summarizer=summarizer,
        max_messages=settings.context_max_messages,
        db_connection_factory=get_connection,
        tool_count=len(tools.list_tools()),
    )

    # Load NEXUS.md project knowledge into context
    context.load_project_knowledge(os.path.dirname(os.path.abspath(__file__)))

    # Wire router to MCP factory builder (for LLM code generation)
    set_router_ref(router)

    # Preselect model for summarization; gateway is wired after orchestrator exists
    summary_model = ""
    summary_route = router.select_provider(TaskType.CHAT)
    if summary_route:
        _, summary_model = summary_route

    # Load existing summaries from storage
    await context.load_summaries()

    # Memory extractor (LLM-powered fact extraction, fire-and-forget after each exchange)
    extractor = None
    if settings.memory_extraction_enabled:
        extractor = MemoryExtractor(router, fact_store, core_memory)
        startup.step("MemoryExtractor")

    # Translator (input token optimization)
    translator = Translator()

    # Create NotificationService early (needed by hooks)
    notifier = NotificationService()

    # Wire Telegram bot for notifications (send-only, no polling)
    if settings.telegram_bot_token and settings.telegram_user_id:
        from aiogram import Bot as _TgBot

        _tg_bot = _TgBot(token=settings.telegram_bot_token)
        notifier.set_bot(_tg_bot, settings.telegram_user_id)
        startup.step("Telegram", detail="alerts enabled")
    else:
        startup.step("Telegram", status="skip", detail="no token/user_id")

    # Guardian (protective core)
    guardian = None
    if settings.guardian_enabled:
        from core.guardian import Guardian

        _project_root = Path(os.path.dirname(os.path.abspath(__file__)))
        guardian = Guardian(
            router=router,
            project_root=_project_root,
            notifier=notifier,
            auto_push=settings.guardian_auto_push,
        )
        startup.step("Guardian", detail="protective core active")

    # Hook system — config-driven from data/hooks.yaml
    _hooks_yaml = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "data", "hooks.yaml"
    )
    hook_manager = HookManager.from_yaml(
        _hooks_yaml, notifier=notifier, guardian=guardian
    )
    startup.step("Hooks", detail=f"{len(hook_manager.get_hooks_info())} hooks")

    # State tracker — lightweight session state persistence (separate from chat history)
    state_tracker = StateTracker()

    # Orchestrator (pass the pre-configured context)
    orchestrator = Orchestrator(
        router=router,
        tool_registry=tools,
        memory_manager=memory,
        context=context,
        skill_router=skill_router,
        translator=translator,
        hook_manager=hook_manager,
        session_manager=state_tracker,
        memory_extractor=extractor,
    )
    startup.step("Orchestrator")
    summarizer.configure(orchestrator.llm_gateway, summary_model)
    if extractor:
        extractor.set_llm_gateway(orchestrator.llm_gateway)
    if guardian:
        guardian.set_llm_gateway(orchestrator.llm_gateway)

    # Start orchestrator session (loads previous session summary)
    await orchestrator.start()

    # Refresh session context (notes/reminders for system prompt)
    await context.refresh_session_context()

    # Soul engine (personality, sentiment, relationship)
    soul_engine = None
    if settings.soul_enabled:
        _soul_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "data", "soul.yaml"
        )
        soul_engine = SoulEngine(get_connection, _soul_path)
        soul_engine._router = router
        soul_engine.set_llm_gateway(orchestrator.llm_gateway)
        await soul_engine.initialize()
        orchestrator.soul_engine = soul_engine
        await context.refresh_soul_context(soul_engine)
        startup.step("Soul")

    rugad_engine = None
    if settings.rugad_enabled:
        _rugad_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "data", "rugad.yaml"
        )
        rugad_engine = RugadEngine(_rugad_path)
        await rugad_engine.initialize()
        orchestrator.rugad_engine = rugad_engine
        await context.refresh_rugad_context(rugad_engine)
        startup.step("RUGAD", detail="subconscious layer active")

    # Wire memory tool refs
    set_memory_refs(core_memory, fact_store, memory)
    set_context_ref(context)

    # Wire soul refs for Web API
    from interfaces.web_server import set_soul_refs

    set_soul_refs(core_memory, soul_engine, fact_store, rugad_engine)

    # Inject core memory into system prompt
    await context.refresh_core_memory(core_memory)

    # Pipeline engine — sequential sub-agent chains from data/pipelines.yaml
    _pipelines_yaml = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "data", "pipelines.yaml"
    )
    pipeline_engine = PipelineEngine(
        router=router,
        tool_registry=tools,
        config_path=_pipelines_yaml,
        llm_gateway=orchestrator.llm_gateway,
    )
    set_pipeline_engine(pipeline_engine)
    startup.step(
        "Pipelines", detail=f"{len(pipeline_engine.list_pipelines())} pipelines"
    )



    # Gamification engine — project progress tracking
    project_root = os.path.dirname(os.path.abspath(__file__))
    gam_engine = GamificationEngine(get_connection)
    try:
        try:
            await gam_engine.register_project("nexus", project_root)
        except Exception:
            pass  # already registered
        await gam_engine.scan("nexus")
        startup.step("Gamification")
    except Exception as e:
        startup.step("Gamification", status="warn", detail=str(e))

    # Web interface
    web_app = create_web_app(
        orchestrator=orchestrator,
        memory=memory,
        app_db=app_db,
        auth_token=settings.web_auth_token,
        notifier=notifier,
        mcp_manager=mcp_manager,
        session_manager=session_manager,
        hook_manager=hook_manager,
        pipeline_engine=pipeline_engine,
        gamification_engine=gam_engine,
    )
    web_host = "0.0.0.0"
    startup.step("Web UI")

    from cli.net_utils import format_web_urls_with_public_host

    web_urls = format_web_urls_with_public_host(
        web_host,
        settings.web_port,
        settings.web_auth_token,
        settings.web_public_host,
    )
    web_url = web_urls[0]
    startup.summary(
        {
            "providers": provider_names,
            "tools": len(tools.list_tools()),
            "skills": len(skill_router._skills),
            "storage": storage_name,
            "web_url": web_url,
        }
    )

    if notifier.is_telegram_ready:
        try:
            await notifier.send(f"⚡ NEXUS запущен\n\n🌐 Web UI:\n{web_url}")
            logger.info("Startup Web UI alert sent to Telegram")
        except Exception as e:
            logger.warning(f"Failed to send startup Web UI alert to Telegram: {e}")

    return NexusState(
        router=router,
        orchestrator=orchestrator,
        memory=memory,
        summarizer=summarizer,
        web_app=web_app,
        web_host=web_host,
        web_port=settings.web_port,
        auth_token=settings.web_auth_token,
        web_public_host=settings.web_public_host,
        storage_name=storage_name,
        tools_count=len(tools.list_tools()),
        skills_count=len(skill_router._skills),
        provider_names=provider_names,
        mcp_manager=mcp_manager,
        notifier=notifier,
    )


async def main_console():
    """Console mode: banner → startup steps → Uvicorn blocks, all logs to stdout."""
    setup_logging(level=logging.INFO)
    print_banner()

    state = await initialize_nexus()

    try:
        await start_web_server(state.web_app, host=state.web_host, port=state.web_port)
    finally:
        logger.info("Shutting down...")
        if state.mcp_manager:
            try:
                await state.mcp_manager.stop()
            except Exception:
                logger.exception("MCP shutdown failed")
        if state.notifier:
            try:
                await state.notifier.close()
            except Exception:
                pass
        await close_pool()
        logger.info("NEXUS offline")


if __name__ == "__main__":
    from cli.setup import run_cli

    if run_cli(sys.argv[1:]):
        sys.exit(0)

    try:
        asyncio.run(main_console())
    except KeyboardInterrupt:
        pass
