"""Telegram bot — alert-only integration via aiogram."""

import asyncio
import logging
import psutil
from aiogram import Bot, Dispatcher, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from config import settings
from cli.net_utils import format_web_urls_with_public_host
from interfaces.notifier import NotificationService

logger = logging.getLogger(__name__)

bot: Bot = None
dp = Dispatcher()
notifier: NotificationService = None


def _is_authorized(user_id: int) -> bool:
    return user_id == settings.telegram_user_id


async def _send_startup_briefing(bot_instance: Bot, user_id: int) -> None:
    """Send startup message with Web UI link and system status."""
    try:
        port = settings.web_port
        web_host = "0.0.0.0"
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
        parts.append(
            f"\n\U0001f5a5 \u0421\u0438\u0441\u0442\u0435\u043c\u0430: CPU {cpu}%, RAM {mem.percent}%"
        )

        await bot_instance.send_message(user_id, "\n".join(parts))
        logger.info("Startup briefing sent")
    except Exception as e:
        logger.error(f"Failed to send startup briefing: {e}")


async def _on_shutdown() -> None:
    if bot and bot.session:
        await bot.session.close()


async def start_bot(
    token: str,
    user_id: int,
    orchestrator=None,
    memory=None,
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

    asyncio.create_task(_send_startup_briefing(_self.bot, user_id))

    logger.info("NEXUS Telegram bot starting...")
    await dp.start_polling(_self.bot)
