import asyncio
import logging
import psutil
from aiogram import Bot, Dispatcher, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from config import settings
from cli.net_utils import format_web_urls_with_public_host
from scheduler.jobs import setup_scheduler, set_bot_ref, get_scheduler
from interfaces.notifier import NotificationService

logger = logging.getLogger(__name__)

bot: Bot = None
dp = Dispatcher()
notifier: NotificationService = None


def _is_authorized(user_id: int) -> bool:
    return user_id == settings.telegram_user_id


async def send_mood_check() -> None:
    """Send evening mood check with inline buttons."""
    if not bot:
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="1 \U0001f61e", callback_data="mood_1"),
        InlineKeyboardButton(text="2 \U0001f610", callback_data="mood_2"),
        InlineKeyboardButton(text="3 \U0001f642", callback_data="mood_3"),
        InlineKeyboardButton(text="4 \U0001f60a", callback_data="mood_4"),
        InlineKeyboardButton(text="5 \U0001f929", callback_data="mood_5"),
    ]])
    try:
        await bot.send_message(
            settings.telegram_user_id,
            "\u041a\u0430\u043a \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u0435 \u0441\u0435\u0433\u043e\u0434\u043d\u044f?",
            reply_markup=keyboard,
        )
    except Exception as e:
        logger.error(f"Failed to send mood check: {e}")


@dp.callback_query(F.data.startswith("mood_"))
async def cb_mood(callback: CallbackQuery) -> None:
    if not _is_authorized(callback.from_user.id):
        await callback.answer("No access", show_alert=True)
        return
    try:
        score = int(callback.data.split("_")[1])
    except (IndexError, ValueError):
        await callback.answer("Invalid mood data")
        return
    if score < 1 or score > 5:
        await callback.answer("Invalid mood score")
        return
    from memory.db import get_connection
    try:
        db = await get_connection()
        try:
            await db.execute("INSERT INTO mood_log (score) VALUES (?)", (score,))
            await db.commit()
        finally:
            await db.close()
    except Exception as e:
        logger.error(f"Failed to save mood score: {e}")
    responses = {
        1: "\u0414\u0435\u0440\u0436\u0438\u0441\u044c! \U0001f4aa",
        2: "\u0411\u044b\u0432\u0430\u0435\u0442 \U0001fac2",
        3: "\u0421\u0442\u0430\u0431\u0438\u043b\u044c\u043d\u043e \U0001f44d",
        4: "\u041e\u0442\u043b\u0438\u0447\u043d\u043e! \U0001f60a",
        5: "\u0421\u0443\u043f\u0435\u0440! \U0001f525",
    }
    await callback.message.edit_text(
        f"\u041d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u0435: {'⭐' * score} \u2014 {responses[score]}"
    )
    await callback.answer()


async def _send_startup_briefing(bot_instance: Bot, user_id: int) -> None:
    """Send startup message with Web UI link and system status."""
    try:
        port = settings.web_port
        web_host = "0.0.0.0" if settings.web_auth_token else "127.0.0.1"
        web_urls = format_web_urls_with_public_host(
            web_host,
            port,
            settings.web_auth_token,
            settings.web_public_host,
        )

        parts = ["\u26a1 NEXUS \u0437\u0430\u043f\u0443\u0449\u0435\u043d\n"]
        web_lines = [f"\U0001f310 Web UI:\n  \u2022 {web_urls[0]}"]
        parts.append("\n".join(web_lines))

        cpu = await asyncio.to_thread(psutil.cpu_percent, interval=0.5)
        mem = psutil.virtual_memory()
        parts.append(f"\n\U0001f5a5 \u0421\u0438\u0441\u0442\u0435\u043c\u0430: CPU {cpu}%, RAM {mem.percent}%")

        await bot_instance.send_message(user_id, "\n".join(parts))
        logger.info("Startup briefing sent")
    except Exception as e:
        logger.error(f"Failed to send startup briefing: {e}")


async def _on_shutdown() -> None:
    sched = get_scheduler()
    if sched.running:
        sched.shutdown(wait=False)
    if bot and bot.session:
        await bot.session.close()


async def start_bot(
    token: str,
    user_id: int,
    orchestrator=None,
    memory=None,
    symbiont_engine=None,
    content_manager=None,
    notifier: NotificationService = None,
) -> None:
    """Initialize and start the Telegram bot."""
    import interfaces.telegram_bot as _self

    _self.bot = Bot(token=token)

    # Wire Bot into NotificationService (created in main.py)
    if notifier is not None:
        _self.notifier = notifier
        _self.notifier.set_bot(_self.bot, user_id)
    else:
        _self.notifier = NotificationService()
        _self.notifier.set_bot(_self.bot, user_id)

    dp.shutdown.register(_on_shutdown)

    set_bot_ref(_self.bot, user_id)
    setup_scheduler(engine=symbiont_engine, content_manager=content_manager)

    if symbiont_engine is not None:
        try:
            await symbiont_engine.initialize()
            if symbiont_engine.habit_tracker:
                await symbiont_engine.habit_tracker.initialize()
            if orchestrator:
                await orchestrator.context.refresh_symbiont_context(symbiont_engine)
            logger.info("SymbiontEngine initialized")
        except Exception as e:
            logger.warning(f"SymbiontEngine initialization failed: {e}")

    if content_manager is not None:
        try:
            await content_manager.initialize()
            logger.info("ContentFeedManager initialized")
        except Exception as e:
            logger.warning(f"ContentFeedManager initialization failed: {e}")

    from tools.reminders import configure_reminders, load_active_reminders
    configure_reminders(
        scheduler=get_scheduler(),
        notifier=_self.notifier,
        orchestrator=orchestrator,
    )
    await load_active_reminders()

    asyncio.create_task(_send_startup_briefing(_self.bot, user_id))

    logger.info("NEXUS Telegram bot starting...")
    await dp.start_polling(_self.bot)
