import asyncio
import random
from typing import Any, Awaitable, Callable

from telethon import TelegramClient, errors
from telethon.sessions import StringSession
from telethon.tl.functions.channels import InviteToChannelRequest

from config import API_HASH, API_ID


def build_telethon_client(session_name: str, string_session: str | None = None) -> TelegramClient:
    if not API_ID or not API_HASH:
        raise ValueError("API_ID and API_HASH must be set in environment variables.")
    session_obj = StringSession(string_session.strip()) if string_session else session_name
    return TelegramClient(session_obj, API_ID, API_HASH)


async def validate_string_session(string_session: str) -> tuple[bool, str]:
    client = build_telethon_client("validate_tmp", string_session=string_session)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return False, "Session is not authorized."
        me = await client.get_me()
        label = getattr(me, "username", None) or getattr(me, "phone", None) or str(getattr(me, "id", ""))
        return True, label
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        await client.disconnect()


async def scrape_group_members(
    string_session: str,
    source_group: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """
    Scrape non-bot, non-deleted members from a source group/channel using a StringSession.
    """
    client = build_telethon_client("scraper_session", string_session=string_session)
    collected: list[dict[str, Any]] = []
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized.")
        async for user in client.iter_participants(source_group.strip(), limit=limit):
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
    finally:
        await client.disconnect()


async def add_members_batch(
    string_session: str,
    target_group: str,
    members: list[dict[str, Any]],
    daily_limit: int = 50,
    max_attempts: int = 120,
    min_delay: float = 3.0,
    max_delay: float = 5.0,
    on_log: Callable[[str], Awaitable[None]] | None = None,
) -> dict[str, int]:
    """
    Adds members into target_group with randomized delay and error handling.
    Privacy-restricted users (UserPrivacyRestrictedError) are skipped safely.
    """
    client = build_telethon_client("adder_session", string_session=string_session)
    added = 0
    attempts = 0
    privacy_skipped = 0
    flood_waits = 0
    failed = 0

    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized.")

        for item in members:
            if added >= daily_limit or attempts >= max_attempts:
                break

            attempts += 1
            try:
                ref = item.get("username") or item.get("id")
                entity = await client.get_input_entity(ref)
                await client(InviteToChannelRequest(channel=target_group.strip(), users=[entity]))
                added += 1
                await asyncio.sleep(random.uniform(min_delay, max_delay))

            except errors.UserPrivacyRestrictedError:
                privacy_skipped += 1
                await asyncio.sleep(1.0)

            except errors.FloodWaitError as e:
                flood_waits += 1
                if on_log:
                    await on_log(f"⚠️ FloodWait: {e.seconds}s wait on target <code>{target_group}</code>")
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
    finally:
        await client.disconnect()
