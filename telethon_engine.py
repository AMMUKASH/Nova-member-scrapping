import asyncio
import random
from typing import Any, Callable, Awaitable

from telethon import TelegramClient, errors
from telethon.sessions import StringSession
from telethon.tl.functions.channels import InviteToChannelRequest

from config import API_HASH, API_ID


def build_telethon_client(session_name: str, string_session: str | None = None) -> TelegramClient:
    if not API_ID or not API_HASH:
        raise ValueError("API_ID and API_HASH must be configured to run Telethon sessions.")
    session_obj = StringSession(string_session) if string_session else session_name
    return TelegramClient(session_obj, API_ID, API_HASH)


async def scrape_group_members(
    client: TelegramClient,
    source_group: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """
    Scrape member metadata (id, access_hash, username, first_name) from a group/channel.
    Note: Telegram may restrict full participant lists on large or restricted groups.
    """
    collected: list[dict[str, Any]] = []
    async for user in client.iter_participants(source_group, limit=limit):
        if getattr(user, "bot", False) or getattr(user, "deleted", False):
            continue
        collected.append(
            {
                "id": user.id,
                "access_hash": user.access_hash,
                "username": user.username,
                "first_name": user.first_name or "",
            }
        )
    return collected


async def add_members_batch(
    client: TelegramClient,
    target_group: str,
    members: list[dict[str, Any]],
    daily_limit: int = 50,
    max_attempts: int = 120,
    min_delay: float = 3.0,
    max_delay: float = 5.0,
    on_log: Callable[[str], Awaitable[None]] | None = None,
) -> dict[str, int]:
    """
    Attempts to add members into target_group with rate limiting and error handling.
    Privacy-restricted users (UserPrivacyRestrictedError) cannot be force-added
    due to Telegram server rules; they are safely skipped and counted.
    """
    added = 0
    attempts = 0
    privacy_skipped = 0
    flood_waits = 0
    failed = 0

    for item in members:
        if added >= daily_limit or attempts >= max_attempts:
            break

        attempts += 1
        try:
            entity = await client.get_input_entity(item["username"] or item["id"])
            await client(InviteToChannelRequest(channel=target_group, users=[entity]))
            added += 1
            delay = random.uniform(min_delay, max_delay)
            await asyncio.sleep(delay)

        except errors.UserPrivacyRestrictedError:
            privacy_skipped += 1
            await asyncio.sleep(1.0)

        except errors.FloodWaitError as e:
            flood_waits += 1
            if on_log:
                await on_log(f"⚠️ FloodWait: {e.seconds}s wait on target {target_group}")
            await asyncio.sleep(e.seconds + 2)

        except Exception as exc:
            failed += 1
            if on_log:
                await on_log(f"❌ Add error ({item.get('id')}): {type(exc).__name__}")
            await asyncio.sleep(min_delay)

    return {
        "added": added,
        "attempts": attempts,
        "privacy_skipped": privacy_skipped,
        "flood_waits": flood_waits,
        "failed": failed,
    }
