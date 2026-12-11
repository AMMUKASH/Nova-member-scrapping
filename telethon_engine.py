import asyncio
import random
import re
from typing import Any, Awaitable, Callable

from telethon import TelegramClient, errors
from telethon.sessions import StringSession
from telethon.tl.functions.channels import InviteToChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from telethon.tl.types import InputPeerUser

from config import API_HASH, API_ID

_INVITE_RE = re.compile(r"(?:https?://)?t\.me/(?:\+|joinchat/)([A-Za-z0-9_-]+)")


def build_telethon_client(string_session: str = "") -> TelegramClient:
    if not API_ID or not API_HASH:
        raise ValueError("API_ID and API_HASH must be configured in environment variables.")
    return TelegramClient(StringSession(string_session.strip()), API_ID, API_HASH)


def _extract_me_details(me: Any) -> tuple[str, int | None]:
    uname = getattr(me, "username", None)
    fname = getattr(me, "first_name", "") or ""
    uid = getattr(me, "id", None)
    if uname:
        label = f"@{uname}"
    elif fname:
        label = fname
    else:
        label = str(uid or "User")
    return label, uid


async def _resolve_chat_entity(client: TelegramClient, chat_ref: str) -> Any:
    cleaned = chat_ref.strip()
    match = _INVITE_RE.search(cleaned)
    if match:
        invite_hash = match.group(1)
        try:
            updates = await client(ImportChatInviteRequest(invite_hash))
            if getattr(updates, "chats", None):
                return updates.chats[0]
        except errors.UserAlreadyParticipantError:
            pass
    return await client.get_entity(cleaned)


async def send_login_otp(phone: str) -> tuple[bool, str, dict[str, Any] | None]:
    client = build_telethon_client("")
    try:
        await client.connect()
        sent = await client.send_code_request(phone.strip())
        return True, "OTP sent.", {
            "client": client,
            "phone": phone.strip(),
            "phone_code_hash": sent.phone_code_hash,
        }
    except errors.FloodWaitError as e:
        await client.disconnect()
        return False, f"FloodWait: wait {e.seconds}s", None
    except Exception as exc:
        await client.disconnect()
        return False, f"{type(exc).__name__}: {exc}", None


async def submit_login_otp(
    session_state: dict[str, Any],
    code_raw: str,
) -> tuple[str, str, str | None, int | None]:
    client = session_state["client"]
    phone = session_state["phone"]
    phone_code_hash = session_state["phone_code_hash"]
    code = code_raw.replace(" ", "").strip()

    try:
        await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
        me = await client.get_me()
        label, uid = _extract_me_details(me)
        string_session = client.session.save()
        await client.disconnect()
        return "done", label, string_session, uid
    except errors.SessionPasswordNeededError:
        return "need_password", "2FA password required.", None, None
    except Exception as exc:
        await client.disconnect()
        return "error", f"{type(exc).__name__}: {exc}", None, None


async def submit_login_password(
    session_state: dict[str, Any],
    password: str,
) -> tuple[bool, str, str | None, int | None]:
    client = session_state["client"]
    try:
        await client.sign_in(password=password)
        me = await client.get_me()
        label, uid = _extract_me_details(me)
        string_session = client.session.save()
        await client.disconnect()
        return True, label, string_session, uid
    except Exception as exc:
        await client.disconnect()
        return False, f"{type(exc).__name__}: {exc}", None, None


async def cancel_login_session(session_state: dict[str, Any] | None) -> None:
    if not session_state:
        return
    client = session_state.get("client")
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


async def scrape_group_members(
    string_session: str,
    source_group: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    client = build_telethon_client(string_session)
    collected: list[dict[str, Any]] = []
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized.")
        entity = await _resolve_chat_entity(client, source_group)
        async for user in client.iter_participants(entity, limit=limit):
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
    min_delay: float = 2.5,
    max_delay: float = 4.5,
    on_log: Callable[[str], Awaitable[None]] | None = None,
) -> dict[str, int]:
    client = build_telethon_client(string_session)
    added = 0
    attempts = 0
    privacy_skipped = 0
    flood_waits = 0
    failed = 0

    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized.")

        target_entity = await _resolve_chat_entity(client, target_group)

        for item in members:
            if added >= daily_limit or attempts >= max_attempts:
                break

            attempts += 1
            try:
                username = item.get("username")
                uid = item.get("id")
                acc_hash = item.get("access_hash")

                if username:
                    user_entity = await client.get_input_entity(username)
                elif uid and acc_hash:
                    peer = InputPeerUser(int(uid), int(acc_hash))
                    user_entity = await client.get_entity(peer)
                else:
                    failed += 1
                    continue

                await client(InviteToChannelRequest(channel=target_entity, users=[user_entity]))
                added += 1
                await asyncio.sleep(random.uniform(min_delay, max_delay))

            except errors.UserPrivacyRestrictedError:
                privacy_skipped += 1
                await asyncio.sleep(1.0)

            except errors.PeerFloodError:
                flood_waits += 1
                failed += 1
                if on_log:
                    await on_log(
                        f"🛑 <b>PeerFloodError</b> on target <code>{target_group}</code>: account limited. Stopping batch safely."
                    )
                break

            except errors.UserChannelsTooMuchError:
                failed += 1
                if on_log:
                    await on_log(f"ℹ️ User <code>{item.get('id')}</code> already in too many channels/groups.")
                await asyncio.sleep(1.0)

            except errors.FloodWaitError as e:
                flood_waits += 1
                if on_log:
                    await on_log(f"⚠️ FloodWait: {e.seconds}s wait on target <code>{target_group}</code>")
                await asyncio.sleep(e.seconds + 2)

            except Exception as exc:
                failed += 1
                if on_log:
                    await on_log(
                        f"❌ Add error ({item.get('id')}): <code>{type(exc).__name__}: {exc}</code>"
                    )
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
