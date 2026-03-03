import asyncio
import logging
import os
import sys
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

    def _silenced_transport_del(self, _warn=None):  # noqa: ANN001
        try:
            _original_del(self, _warn)
        except RuntimeError:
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
from symbiont.engine import SymbiontEngine
from symbiont.habits import HabitTracker
from symbiont.briefing import BriefingGenerator
from symbiont.feeds import ContentFeedManager
from symbiont.sources.nasa_apod import NasaApodFeed
from symbiont.sources.lichess_puzzle import LichessPuzzleFeed
from symbiont.sources.stoic_quotes import StoicQuoteFeed
from symbiont.sources.reddit_feed import RedditFeed
from symbiont.sources.hackernews_feed import HackerNewsFeed
from symbiont.sources.rss_feed import RSS_FEEDS
from tools.symbiont_tools import set_engine_ref
from tools.feed_tools import set_content_manager
from tools.factory_tools import set_mcp_manager_ref
from mcp_factory.builder import set_router_ref
from core.hooks import HookManager
from core.pipelines import PipelineEngine
from core.session import StateTracker
from symbiont.learning import InstinctEngine
from tools.pipeline_tool import set_pipeline_engine
from gamification.engine import GamificationEngine
from gamification.session_achievements import SessionAchievementsService
from memory.core_memory import CoreMemoryManager
from memory.fact_store import FactStore
from memory.extractor import MemoryExtractor
from core.soul import SoulEngine
from tools.memory_tools import set_memory_refs, set_context_ref
from scheduler.jobs import set_soul_engine as set_scheduler_soul

logger = logging.getLogger("NEXUS")


async def initialize_nexus(write_callback: Optional[Callable] = None):
    """Initialize all NEXUS components. Returns NexusState (imported lazily from cli.tui)."""
    from cli.tui import NexusState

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

    # Tools (register early so tool_count is available for context)
    tools = ToolRegistry()
    tools.register_all_tools()
    skill_router = SkillRouter(tool_registry=tools)
    startup.step("Tools", detail=f"{len(tools.list_tools())} tools, {len(skill_router._skills)} skills")

    # MCP servers (external tools via Model Context Protocol)
    mcp_manager = None
    try:
        from mcp_client import MCPManager
        mcp_manager = MCPManager(tool_registry=tools)
        mcp_results = await mcp_manager.start()
        connected = [n for n, ok in mcp_results.items() if ok]
        if connected:
            startup.step("MCP", detail=f"{', '.join(connected)}")
        else:
            startup.step("MCP", status="skip", detail="no servers")
    except Exception as e:
        if mcp_manager:
            try:
                await mcp_manager.stop()
            except Exception:
                pass
        mcp_manager = None
        startup.step("MCP", status="warn", detail=str(e))

    # Wire MCP manager to factory tool (for deploy/remove)
    if mcp_manager:
        set_mcp_manager_ref(mcp_manager)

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

    # App database (singleton — scans registry + verifies paths)
    app_db = AppDatabase()
    await asyncio.wait_for(asyncio.to_thread(app_db.initialize), timeout=30)
    startup.step("AppDatabase")

    # Providers
    model_config = load_config()
    routing_table, routing_table_light = get_routing_table(model_config)
    router = ProviderRouter(routing_table, routing_table_light)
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
        startup.step("Providers", status="warn", detail=f"{', '.join(provider_names)} (failed: {', '.join(failed_providers)})")
    else:
        startup.step("Providers", detail=", ".join(provider_names) if provider_names else "none")

    # Wire router to MCP factory builder (for LLM code generation)
    set_router_ref(router)

    # Configure summarizer with cheapest/fastest provider
    summary_route = router.select_provider(TaskType.CHAT)
    if summary_route:
        sprov, smodel = summary_route
        summarizer.configure(sprov, smodel)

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
    _hooks_yaml = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "hooks.yaml")
    hook_manager = HookManager.from_yaml(_hooks_yaml, notifier=notifier, guardian=guardian)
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

    # Start orchestrator session (loads previous session summary)
    await orchestrator.start()

    # Refresh session context (notes/reminders for system prompt)
    await context.refresh_session_context()

    # Import here to access scheduler for cleanup
    from scheduler.jobs import get_scheduler
    scheduler_ref = get_scheduler()

    # Build SymbiontEngine
    symbiont_engine = SymbiontEngine(
        notifier=notifier,
        user_id=settings.telegram_user_id,
        db_factory=get_connection,
        scheduler=get_scheduler(),
        provider_router=router,
    )
    symbiont_engine.habit_tracker = HabitTracker(get_connection)
    symbiont_engine.briefing = BriefingGenerator(router, get_connection)
    set_engine_ref(symbiont_engine)

    # Build ContentFeedManager and register all feeds
    content_manager = ContentFeedManager(db_factory=get_connection, notifier=notifier)
    content_manager.register_feed(NasaApodFeed())
    content_manager.register_feed(LichessPuzzleFeed())
    content_manager.register_feed(StoicQuoteFeed())
    content_manager.register_feed(RedditFeed())
    content_manager.register_feed(HackerNewsFeed())
    for rss_feed in RSS_FEEDS:
        content_manager.register_feed(rss_feed)
    symbiont_engine.content_manager = content_manager
    set_content_manager(content_manager)

    # Wire notifier and memory_manager into scheduler
    from scheduler.jobs import set_notifier, set_memory_manager
    set_notifier(notifier)
    set_memory_manager(memory)

    # Initialize SymbiontEngine
    try:
        await symbiont_engine.initialize()
        if symbiont_engine.habit_tracker:
            await symbiont_engine.habit_tracker.initialize()
        await orchestrator.context.refresh_symbiont_context(symbiont_engine)
        # Wire habit tracker into orchestrator for continuous learning
        orchestrator.habit_tracker = symbiont_engine.habit_tracker
        startup.step("Symbiont")
    except Exception as e:
        startup.step("Symbiont", status="warn", detail=str(e))

    # Soul engine (personality, sentiment, relationship)
    soul_engine = None
    if settings.soul_enabled:
        _soul_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "soul.yaml")
        soul_engine = SoulEngine(get_connection, _soul_path)
        soul_engine._router = router
        await soul_engine.initialize()
        orchestrator.soul_engine = soul_engine
        await context.refresh_soul_context(soul_engine)
        startup.step("Soul")

    # Wire memory tool refs
    set_memory_refs(core_memory, fact_store, memory)
    set_context_ref(context)

    # Wire soul refs for Web API
    from interfaces.web_server import set_soul_refs
    set_soul_refs(core_memory, soul_engine, fact_store)

    # Inject core memory into system prompt
    await context.refresh_core_memory(core_memory)

    # Pipeline engine — sequential sub-agent chains from data/pipelines.yaml
    _pipelines_yaml = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pipelines.yaml")
    pipeline_engine = PipelineEngine(router=router, tool_registry=tools, config_path=_pipelines_yaml)
    set_pipeline_engine(pipeline_engine)
    startup.step("Pipelines", detail=f"{len(pipeline_engine.list_pipelines())} pipelines")

    # Instinct engine — learns from HabitTracker patterns, wired into orchestrator
    instinct_engine = None
    if symbiont_engine.habit_tracker:
        instinct_engine = InstinctEngine(symbiont_engine.habit_tracker)
        orchestrator.instinct_engine = instinct_engine
        startup.step("Instincts")

    # Initialize ContentFeedManager
    try:
        await content_manager.initialize()
        feed_count = len(content_manager.get_feeds())
        startup.step("Feeds", detail=f"{feed_count} feeds")
    except Exception as e:
        startup.step("Feeds", status="warn", detail=str(e))

    # Configure reminders
    from tools.reminders import configure_reminders, load_active_reminders
    configure_reminders(
        scheduler=scheduler_ref,
        notifier=notifier,
        orchestrator=orchestrator,
    )
    await load_active_reminders()
    startup.step("Scheduler")

    # Setup scheduler jobs (symbiont monitors, feeds, etc.)
    from scheduler.jobs import setup_scheduler
    if soul_engine:
        set_scheduler_soul(soul_engine)
    setup_scheduler(engine=symbiont_engine, content_manager=content_manager)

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

    # Wire gamification into morning briefing
    if symbiont_engine.briefing:
        symbiont_engine.briefing.set_gamification_engine(gam_engine, project="nexus")

    # Schedule periodic gamification scan
    scheduler_ref.add_job(
        lambda: asyncio.ensure_future(gam_engine.scan("nexus")),
        "interval", minutes=30, id="gamification_scan", replace_existing=True,
    )

    # Web interface
    web_app = create_web_app(
        orchestrator=orchestrator,
        memory=memory,
        symbiont_engine=symbiont_engine,
        content_manager=content_manager,
        app_db=app_db,
        auth_token=settings.web_auth_token,
        notifier=notifier,
        mcp_manager=mcp_manager,
        session_manager=session_manager,
        hook_manager=hook_manager,
        pipeline_engine=pipeline_engine,
        gamification_engine=gam_engine,
    )
    web_host = "0.0.0.0" if settings.web_auth_token else "127.0.0.1"
    startup.step("Web UI")

    from cli.net_utils import format_web_urls_with_public_host
    web_urls = format_web_urls_with_public_host(
        web_host,
        settings.web_port,
        settings.web_auth_token,
        settings.web_public_host,
    )
    web_url = web_urls[0]
    startup.summary({
        "providers": provider_names,
        "tools": len(tools.list_tools()),
        "skills": len(skill_router._skills),
        "feeds": len(content_manager.get_feeds()),
        "monitors": len(symbiont_engine.monitors),
        "storage": storage_name,
        "web_url": web_url,
    })

    if notifier.is_telegram_ready:
        try:
            await notifier.send(f"⚡ NEXUS запущен\n\n🌐 Web UI:\n{web_url}")
            logger.info("Startup Web UI alert sent to Telegram")
        except Exception as e:
            logger.warning(f"Failed to send startup Web UI alert to Telegram: {e}")

    return NexusState(
        router=router,
        orchestrator=orchestrator,
        scheduler=scheduler_ref,
        memory=memory,
        symbiont_engine=symbiont_engine,
        content_manager=content_manager,
        summarizer=summarizer,
        web_app=web_app,
        web_host=web_host,
        web_port=settings.web_port,
        auth_token=settings.web_auth_token,
        web_public_host=settings.web_public_host,
        storage_name=storage_name,
        tools_count=len(tools.list_tools()),
        skills_count=len(skill_router._skills),
        feeds_count=len(content_manager.get_feeds()),
        provider_names=provider_names,
        mcp_manager=mcp_manager,
        notifier=notifier,
    )


async def main_headless():
    """Original behavior: banner → startup steps → Uvicorn blocks forever."""
    setup_logging()
    print_banner()

    state = await initialize_nexus()

    # Web server is the main blocking loop
    startup = StartupDisplay()
    try:
        await start_web_server(state.web_app, host=state.web_host, port=state.web_port)
    finally:
        if state.mcp_manager:
            await state.mcp_manager.stop()
        if state.notifier:
            await state.notifier.close()
        await close_pool()
        startup.shutdown()
        if state.scheduler and state.scheduler.running:
            state.scheduler.shutdown(wait=False)


if __name__ == "__main__":
    import sys
    from cli.setup import run_cli

    if run_cli(sys.argv[1:]):
        sys.exit(0)

    if "--headless" in sys.argv:
        try:
            asyncio.run(main_headless())
        except KeyboardInterrupt:
            pass
    else:
        from cli.tui import NexusApp
        app = NexusApp()
        app.run()
