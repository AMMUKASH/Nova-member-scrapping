import asyncio
import os
import urllib.request
from datetime import datetime, timezone

from telegram import Bot
from telegram.constants import ParseMode

from config import BOT_TOKEN, LOG_CHANNEL_ID, to_small_caps


def ping_health_url(url: str) -> str:
    if not url:
        return "HEALTH_URL not set"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            return f"HTTP {resp.status}"
    except Exception as exc:
        return f"Error: {type(exc).__name__}"


async def run_cron() -> None:
    health_url = os.getenv("HEALTH_URL", "").strip()
    status_text = ping_health_url(health_url)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if LOG_CHANNEL_ID:
        bot = Bot(token=BOT_TOKEN)
        text = (
            f"<blockquote><b>⏰ {to_small_caps('cron heartbeat')}</b>\n"
            f"🕒 <code>{stamp}</code>\n"
            f"🌐 {to_small_caps('health')}: <b>{status_text}</b></blockquote>"
        )
        try:
            await bot.send_message(
                chat_id=LOG_CHANNEL_ID,
                text=text,
                parse_mode=ParseMode.HTML,
            )
        finally:
            await bot.shutdown()


if __name__ == "__main__":
    asyncio.run(run_cron())
