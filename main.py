import asyncio
import json
import logging
import os
import random
import secrets
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Awaitable, Callable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

print("[BOOT] Initializing NovaSrpBot...", flush=True)

# ---------------- CONFIG ---------------- #

BOT_TOKEN = os.getenv("BOT_TOKEN", "9241650883:AAFnYLtpjShGH7Bu0IbAkci4zP8oN8fhIqg").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "NovaSrpBot").lstrip("@").strip()
BOT_LINK = os.getenv("BOT_LINK", f"https://t.me/{BOT_USERNAME}").strip()

UPDATE_CHANNEL_URL = os.getenv("UPDATE_CHANNEL_URL", "https://t.me/NovaBot_Update").strip()
UPDATE_CHANNEL_USERNAME = os.getenv("UPDATE_CHANNEL_USERNAME", "NovaBot_Update").lstrip("@").strip()
SUPPORT_CHAT_URL = os.getenv("SUPPORT_CHAT_URL", "https://t.me/+C7gu3hgdX3ljNTZh").strip()
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "@CoderNova").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "8724182918"))

LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "-1003941797782"))
START_IMG_URL = os.getenv("START_IMG_URL", "https://files.catbox.moe/yu0yhe.jpg").strip()

API_ID = int(os.getenv("API_ID", "0") or "0")
API_HASH = os.getenv("API_HASH", "").strip()

DEFAULT_DAILY_LIMIT = int(os.getenv("DEFAULT_DAILY_LIMIT", "50"))
DEFAULT_MAX_ATTEMPTS = int(os.getenv("DEFAULT_MAX_ATTEMPTS", "120"))
MIN_DELAY_SEC = float(os.getenv("MIN_DELAY_SEC", "3.0"))
MAX_DELAY_SEC = float(os.getenv("MAX_DELAY_SEC", "5.0"))

PORT = int(os.getenv("PORT", "10000"))
DATA_DIR = os.getenv("DATA_DIR", "data")
STATE_FILE = os.path.join(DATA_DIR, "bot_state.json")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("NovaSrpBot")


def to_small_caps(text: str) -> str:
    mapping = {
        "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ", "f": "ꜰ",
        "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ", "k": "ᴋ", "l": "ʟ",
        "m": "ᴍ", "n": "ɴ", "o": "ᴏ", "p": "ᴘ", "q": "ǫ", "r": "ʀ",
        "s": "s", "t": "ᴛ", "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "x",
        "y": "ʏ", "z": "ᴢ",
    }
    return "".join(mapping.get(ch.lower(), ch) for ch in text)


def sc(text: str) -> str:
    return to_small_caps(text)


# ---------------- HEALTH SERVER ---------------- #


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path in ("/", "/health"):
            body = b'{"status":"ok","service":"NovaSrpBot"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args) -> None:
        return


def start_health_server(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"[HEALTH] Listening on 0.0.0.0:{port}", flush=True)
    return server


# ---------------- STORAGE ---------------- #


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _default_state() -> dict[str, Any]:
    return {
        "users": [],
        "sudo_users": [],
        "accounts": [],
        "target_links": [],
        "scraped_members": [],
        "redeem_codes": {},
        "settings": {
            "daily_limit": DEFAULT_DAILY_LIMIT,
            "max_attempts": DEFAULT_MAX_ATTEMPTS,
            "min_delay": MIN_DELAY_SEC,
            "max_delay": MAX_DELAY_SEC,
            "logs_enabled": True,
        },
        "daily_stats": {
            "date": _today_key(),
            "added_today": 0,
            "attempts_today": 0,
        },
    }


class BotStorage:
    def __init__(self, state_path: str = STATE_FILE):
        self.state_path = state_path
        os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        if not os.path.exists(self.state_path):
            initial = _default_state()
            self._save_raw(initial)
            return initial
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (json.JSONDecodeError, OSError):
            loaded = _default_state()

        base = _default_state()
        base.update({k: v for k, v in loaded.items() if k in base})
        base["settings"] = {**base["settings"], **loaded.get("settings", {})}
        base["daily_stats"] = {**base["daily_stats"], **loaded.get("daily_stats", {})}
        self._rollover_day(base)
        return base

    def _rollover_day(self, state: dict[str, Any]) -> None:
        today = _today_key()
        if state["daily_stats"].get("date") != today:
            state["daily_stats"] = {
                "date": today,
                "added_today": 0,
                "attempts_today": 0,
            }
            for acc in state.get("accounts", []):
                acc["added_today"] = 0
                acc["attempts_today"] = 0

    def _save_raw(self, payload: dict[str, Any]) -> None:
        tmp = f"{self.state_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.state_path)

    def save(self) -> None:
        self._rollover_day(self.data)
        self._save_raw(self.data)

    def is_owner(self, user_id: int) -> bool:
        return int(user_id) == int(OWNER_ID)

    def is_sudo(self, user_id: int) -> bool:
        return self.is_owner(user_id) or int(user_id) in self.data["sudo_users"]

    def register_user(self, user_id: int) -> bool:
        uid = int(user_id)
        if uid not in self.data["users"]:
            self.data["users"].append(uid)
            self.save()
            return True
        return False

    def toggle_sudo(self, user_id: int) -> bool:
        uid = int(user_id)
        if uid in self.data["sudo_users"]:
            self.data["sudo_users"].remove(uid)
            self.save()
            return False
        self.data["sudo_users"].append(uid)
        self.save()
        return True

    def add_account_record(self, phone: str, string_session: str | None = None, active: bool = True) -> dict[str, Any]:
        acc_id = f"acc_{len(self.data['accounts']) + 1}_{secrets.token_hex(2)}"
        record = {
            "id": acc_id,
            "phone": phone.strip(),
            "string_session": string_session.strip() if string_session else None,
            "active": active,
            "added_today": 0,
            "attempts_today": 0,
        }
        self.data["accounts"].append(record)
        self.save()
        return record

    def add_target_link(self, link: str) -> bool:
        cleaned = link.strip()
        if cleaned and cleaned not in self.data["target_links"]:
            self.data["target_links"].append(cleaned)
            self.save()
            return True
        return False

    def set_scraped_members(self, members: list[dict[str, Any]]) -> None:
        self.data["scraped_members"] = members
        self.save()

    def create_redeem_code(self, code: str | None = None) -> str:
        final_code = (code or f"NOVA-{secrets.token_hex(3).upper()}").strip()
        self.data["redeem_codes"][final_code] = {"claimed_by": None}
        self.save()
        return final_code

    def claim_redeem_code(self, code: str, user_id: int) -> tuple[bool, str]:
        cleaned = code.strip()
        entry = self.data["redeem_codes"].get(cleaned)
        if not entry:
            return False, "Invalid redeem code."
        if entry["claimed_by"] is not None:
            return False, "Code already claimed."
        entry["claimed_by"] = int(user_id)
        if int(user_id) not in self.data["sudo_users"]:
            self.data["sudo_users"].append(int(user_id))
        self.save()
        return True, "Code redeemed! Access granted."

    def record_add_outcome(self, account_id: str | None, added: int, attempted: int) -> None:
        self._rollover_day(self.data)
        self.data["daily_stats"]["added_today"] += added
        self.data["daily_stats"]["attempts_today"] += attempted
        if account_id:
            for acc in self.data["accounts"]:
                if acc["id"] == account_id:
                    acc["added_today"] += added
                    acc["attempts_today"] += attempted
                    break
        self.save()


# ---------------- TELETHON ENGINE ---------------- #


def _import_telethon():
    from telethon import TelegramClient, errors
    from telethon.sessions import StringSession
    from telethon.tl.functions.channels import InviteToChannelRequest

    return TelegramClient, errors, StringSession, InviteToChannelRequest


def build_telethon_client(string_session: str):
    if not API_ID or not API_HASH:
        raise ValueError("API_ID and API_HASH must be configured in environment variables.")
    TelegramClient, _, StringSession, _ = _import_telethon()
    return TelegramClient(StringSession(string_session.strip()), API_ID, API_HASH)


async def validate_string_session(string_session: str) -> tuple[bool, str]:
    client = build_telethon_client(string_session)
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
    client = build_telethon_client(string_session)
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
    _, errors, _, InviteToChannelRequest = _import_telethon()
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


# ---------------- BOT HANDLERS ---------------- #

storage = BotStorage()
ADD_LOCK = asyncio.Lock()


def get_active_account() -> dict[str, Any] | None:
    for acc in storage.data.get("accounts", []):
        if acc.get("active", True) and acc.get("string_session"):
            return acc
    return None


async def send_log_text(bot, category: str, message: str) -> None:
    if not storage.data["settings"].get("logs_enabled", True) or not LOG_CHANNEL_ID:
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    text = (
        f"<blockquote><b>📜 {sc('all logs')} | {sc(category)}</b>\n"
        f"🕒 <code>{stamp}</code>\n"
        f"{message}</blockquote>"
    )
    try:
        await bot.send_message(chat_id=LOG_CHANNEL_ID, text=text, parse_mode=ParseMode.HTML)
    except Exception as exc:
        logger.warning("Log send failed: %s", exc)


async def send_log(context: ContextTypes.DEFAULT_TYPE, category: str, message: str) -> None:
    await send_log_text(context.bot, category, message)


async def is_fsb_joined(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if storage.is_sudo(user_id):
        return True
    try:
        member = await context.bot.get_chat_member(
            chat_id=f"@{UPDATE_CHANNEL_USERNAME}",
            user_id=user_id,
        )
        return member.status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        }
    except Exception:
        return False


def build_fsb_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"📢 {sc('join update channel')}", url=UPDATE_CHANNEL_URL)],
            [InlineKeyboardButton(f"✅ {sc('try again')}", callback_data="fsb_check")],
        ]
    )


def build_start_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(f"➕ {sc('add members')}", callback_data="menu_add"),
            InlineKeyboardButton(f"🔍 {sc('scrape members')}", callback_data="menu_scrape"),
        ],
        [
            InlineKeyboardButton(f"📖 {sc('guide')}", callback_data="menu_guide"),
            InlineKeyboardButton(f"🆘 {sc('help menu')}", callback_data="menu_help"),
        ],
        [
            InlineKeyboardButton(f"📢 {sc('updates')}", url=UPDATE_CHANNEL_URL),
            InlineKeyboardButton(f"💬 {sc('support')}", url=SUPPORT_CHAT_URL),
        ],
    ]
    if storage.is_sudo(user_id):
        rows.append([InlineKeyboardButton(f"👑 {sc('owner panel')}", callback_data="owner_panel")])
    return InlineKeyboardMarkup(rows)


def build_owner_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"📱 {sc('accounts')}", callback_data="op_accounts"),
                InlineKeyboardButton(f"➕ {sc('add account')}", callback_data="op_add_account"),
            ],
            [
                InlineKeyboardButton(f"🎯 {sc('target links')}", callback_data="op_targets"),
                InlineKeyboardButton(f"👥 {sc('bot users')}", callback_data="op_users"),
            ],
            [
                InlineKeyboardButton(f"🎟️ {sc('redeem codes')}", callback_data="op_redeem"),
                InlineKeyboardButton(f"📢 {sc('broadcast')}", callback_data="op_broadcast"),
            ],
            [
                InlineKeyboardButton(f"🔑 {sc('sudo users')}", callback_data="op_sudo"),
                InlineKeyboardButton(f"⚙️ {sc('settings')}", callback_data="op_settings"),
            ],
            [InlineKeyboardButton(f"⬅️ {sc('back to start')}", callback_data="back_start")],
        ]
    )


def format_start_caption(user) -> str:
    mention = f"<a href='tg://user?id={user.id}'>{user.first_name or 'User'}</a>"
    active_acc = sum(1 for a in storage.data["accounts"] if a.get("active", True) and a.get("string_session"))
    total_acc = len(storage.data["accounts"])
    settings = storage.data["settings"]
    return (
        f"<blockquote><b>🤖 {sc('nova scraper & member adder')}</b>\n"
        f"👋 {sc('hello')} {mention}!\n\n"
        f"⚡ {sc('scrape members & manage group invites with safe rate limits.')}\n"
        f"📱 {sc('active sessions')}: <b>{active_acc} / {total_acc}</b>\n"
        f"💾 {sc('scraped members')}: <b>{len(storage.data['scraped_members'])}</b>\n"
        f"📊 {sc('daily limit')}: <b>{settings['daily_limit']}</b> | "
        f"⏱️ {sc('delay')}: <b>{settings['min_delay']}s–{settings['max_delay']}s</b>\n\n"
        f"👑 {sc('owner')}: {OWNER_USERNAME}</blockquote>"
    )


def format_help_menu() -> str:
    return (
        f"<blockquote><b>🆘 {sc('help menu')}</b>\n\n"
        f"🔹 /start — {sc('open main panel')}\n"
        f"🔹 /scrape — {sc('scrape members from source group')}\n"
        f"🔹 /add — {sc('add scraped members to target group')}\n"
        f"🔹 /guide — {sc('complete step-by-step guide')}\n"
        f"🔹 /help — {sc('show this help menu')}\n"
        f"🔹 /redeem &lt;code&gt; — {sc('claim access code')}\n"
        f"🔹 /owner — {sc('open owner control panel')}</blockquote>"
    )


def format_guide_text() -> str:
    settings = storage.data["settings"]
    return (
        f"<blockquote><b>📖 {sc('complete guide')}</b>\n\n"
        f"1️⃣ <b>{sc('channel join')}</b>: {sc('join our update channel first.')}\n"
        f"2️⃣ <b>{sc('add session')}</b>: {sc('owner adds telethon string session via owner panel.')}\n"
        f"3️⃣ <b>{sc('scrape & add')}</b>: {sc('scrape members first, then add to target group with limit')} "
        f"(<b>{settings['daily_limit']}</b>) {sc('and delay')} "
        f"(<b>{settings['min_delay']}s–{settings['max_delay']}s</b>).\n"
        f"4️⃣ <b>{sc('privacy note')}</b>: {sc('privacy-restricted users cannot be force-added and are safely skipped.')}\n"
        f"5️⃣ <b>{sc('logs')}</b>: {sc('start, add me, leave & all events go to the log channel.')}</blockquote>"
    )


def format_owner_panel() -> str:
    stats = storage.data["daily_stats"]
    settings = storage.data["settings"]
    active_acc = sum(1 for a in storage.data["accounts"] if a.get("active", True) and a.get("string_session"))
    total_acc = len(storage.data["accounts"])
    return (
        f"<blockquote><b>👑 {sc('owner panel')}</b>\n\n"
        f"📊 <b>{sc('quick stats')}</b>:\n"
        f"📱 {sc('accounts')}: <b>{active_acc} {sc('active')} / {total_acc} {sc('total')}</b>\n"
        f"🎯 {sc('target links')}: <b>{len(storage.data['target_links'])}</b>\n"
        f"💾 {sc('scraped members')}: <b>{len(storage.data['scraped_members'])}</b>\n"
        f"👤 {sc('bot users')}: <b>{len(storage.data['users'])}</b>\n"
        f"📈 {sc('today added / attempts')}: <b>{stats['added_today']} / {stats['attempts_today']}</b>\n"
        f"⚙️ {sc('limit / delay')}: <b>{settings['daily_limit']} / {settings['min_delay']}s–{settings['max_delay']}s</b>\n\n"
        f"👇 <i>{sc('manage options')}:</i></blockquote>"
    )


async def start_scrape_prompt(message, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["awaiting"] = "scrape_source_group"
    await message.reply_text(
        f"<blockquote><b>🔍 {sc('scrape members')}</b>\n\n"
        f"{sc('send the source group username or invite link to scrape members:')}</blockquote>",
        parse_mode=ParseMode.HTML,
    )


async def start_add_prompt(message, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["awaiting"] = "target_group_link"
    settings = storage.data["settings"]
    scraped_len = len(storage.data["scraped_members"])
    used_today = storage.data["daily_stats"]["added_today"]
    daily_cap = settings["daily_limit"]
    rem = max(0, daily_cap - used_today)
    await message.reply_text(
        f"<blockquote><b>➕ {sc('add members')}</b>\n\n"
        f"💾 <b>{scraped_len}</b> {sc('members available in database.')}\n"
        f"📊 {sc('daily limit')}: <b>{used_today}/{daily_cap} {sc('used')} | {rem} {sc('remaining')}</b>\n"
        f"⏱️ {sc('adding speed')}: <b>{settings['min_delay']}s–{settings['max_delay']}s {sc('per member')}</b>\n\n"
        f"{sc('please send the target group link where you want to add members:')}</blockquote>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    is_new = storage.register_user(user.id)

    await send_log(
        context,
        "start",
        f"🟢 <b>{sc('user started bot')}</b>\n👤 {user.full_name} (<code>{user.id}</code>)\n🆕 {sc('new user')}: <b>{is_new}</b>",
    )

    if not await is_fsb_joined(user.id, context):
        await update.message.reply_photo(
            photo=START_IMG_URL,
            caption=(
                f"<blockquote><b>🔒 {sc('channel membership required')}</b>\n"
                f"👋 {sc('please join')} <a href='{UPDATE_CHANNEL_URL}'>@{UPDATE_CHANNEL_USERNAME}</a> "
                f"{sc('to use')} @{BOT_USERNAME}.</blockquote>"
            ),
            reply_markup=build_fsb_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    await update.message.reply_photo(
        photo=START_IMG_URL,
        caption=format_start_caption(user),
        reply_markup=build_start_keyboard(user.id),
        parse_mode=ParseMode.HTML,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            format_help_menu(),
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton(f"📖 {sc('guide')}", callback_data="menu_guide")]]
            ),
            parse_mode=ParseMode.HTML,
        )


async def cmd_guide(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            format_guide_text(),
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton(f"🆘 {sc('help menu')}", callback_data="menu_help")]]
            ),
            parse_mode=ParseMode.HTML,
        )


async def cmd_scrape(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return
    await start_scrape_prompt(update.message, context)


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    if not await is_fsb_joined(user.id, context):
        await update.message.reply_text(
            f"<blockquote>🔒 {sc('join update channel first to continue.')}</blockquote>",
            reply_markup=build_fsb_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return
    await start_add_prompt(update.message, context)


async def cmd_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    if not context.args:
        await update.message.reply_text(f"<blockquote>🎟️ {sc('usage')}: <code>/redeem CODE</code></blockquote>", parse_mode=ParseMode.HTML)
        return
    ok, info = storage.claim_redeem_code(context.args[0], user.id)
    await update.message.reply_text(f"<blockquote>{'✅' if ok else '❌'} {sc(info)}</blockquote>", parse_mode=ParseMode.HTML)


async def cmd_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(
        format_owner_panel(),
        reply_markup=build_owner_keyboard(),
        parse_mode=ParseMode.HTML,
    )


async def on_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cmu = update.my_chat_member
    if not cmu:
        return
    chat = cmu.chat
    actor = cmu.from_user
    status = cmu.new_chat_member.status
    if status in {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR}:
        await send_log(
            context,
            "add me",
            f"➕ <b>{sc('bot added to chat')}</b>\n📌 {chat.title or 'Private'} (<code>{chat.id}</code>)\n"
            f"👤 {sc('by')}: {actor.full_name if actor else 'Unknown'}",
        )
    elif status in {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}:
        await send_log(
            context,
            "leave",
            f"➖ <b>{sc('bot left / removed from chat')}</b>\n📌 {chat.title or 'Private'} (<code>{chat.id}</code>)\n"
            f"👤 {sc('by')}: {actor.full_name if actor else 'Unknown'}",
        )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or not query.message:
        return
    await query.answer()

    user = query.from_user
    data = query.data or ""

    if data == "fsb_check":
        if await is_fsb_joined(user.id, context):
            await query.message.reply_photo(
                photo=START_IMG_URL,
                caption=format_start_caption(user),
                reply_markup=build_start_keyboard(user.id),
                parse_mode=ParseMode.HTML,
            )
        else:
            await query.message.reply_text(
                f"<blockquote>❌ {sc('you have not joined')} @{UPDATE_CHANNEL_USERNAME} {sc('yet.')}</blockquote>",
                reply_markup=build_fsb_keyboard(),
                parse_mode=ParseMode.HTML,
            )
        return

    if data == "menu_help":
        await query.message.reply_text(format_help_menu(), parse_mode=ParseMode.HTML)
    elif data == "menu_guide":
        await query.message.reply_text(format_guide_text(), parse_mode=ParseMode.HTML)
    elif data == "menu_scrape":
        if not storage.is_sudo(user.id):
            await query.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
            return
        await start_scrape_prompt(query.message, context)
    elif data == "menu_add":
        await start_add_prompt(query.message, context)
    elif data == "back_start":
        await query.message.reply_photo(
            photo=START_IMG_URL,
            caption=format_start_caption(user),
            reply_markup=build_start_keyboard(user.id),
            parse_mode=ParseMode.HTML,
        )
    elif data == "owner_panel":
        if not storage.is_sudo(user.id):
            await query.message.reply_text(f"<blockquote>⛔ {sc('access denied.')}</blockquote>", parse_mode=ParseMode.HTML)
            return
        await query.message.reply_text(
            format_owner_panel(),
            reply_markup=build_owner_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    elif not storage.is_sudo(user.id):
        await query.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
    elif data == "op_accounts":
        accs = storage.data["accounts"]
        lines = [
            f"{'🟢' if a.get('string_session') else '🟡'} <code>{a['phone']}</code> — "
            f"{sc('added')}: <b>{a.get('added_today', 0)}</b>"
            for a in accs
        ] or [f"<i>{sc('no accounts added yet.')}</i>"]
        await query.message.reply_text(
            f"<blockquote><b>📱 {sc('accounts')}</b>\n" + "\n".join(lines) + "</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_add_account":
        context.user_data["awaiting"] = "add_account_phone"
        await query.message.reply_text(
            f"<blockquote>📱 {sc('step 1/2: send phone number (e.g. +919876543210):')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_targets":
        context.user_data["awaiting"] = "add_target_link"
        existing = "\n".join(f"• <code>{x}</code>" for x in storage.data["target_links"]) or f"<i>{sc('none')}</i>"
        await query.message.reply_text(
            f"<blockquote><b>🎯 {sc('target links')}</b>\n{existing}\n\n"
            f"{sc('send a new group link to save:')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_users":
        await query.message.reply_text(
            f"<blockquote>👤 {sc('total bot users')}: <b>{len(storage.data['users'])}</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_redeem":
        code = storage.create_redeem_code()
        await query.message.reply_text(
            f"<blockquote>🎟️ {sc('new redeem code generated')}: <code>{code}</code></blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_broadcast":
        context.user_data["awaiting"] = "broadcast_msg"
        await query.message.reply_text(
            f"<blockquote>📢 {sc('send the message you want to broadcast to all bot users:')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_sudo":
        context.user_data["awaiting"] = "toggle_sudo_id"
        sudo_list = ", ".join(f"<code>{u}</code>" for u in storage.data["sudo_users"]) or f"<i>{sc('none')}</i>"
        await query.message.reply_text(
            f"<blockquote><b>🔑 {sc('sudo users')}</b>\n{sudo_list}\n\n"
            f"{sc('send a numeric user id to toggle sudo access:')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_settings":
        context.user_data["awaiting"] = "set_daily_limit"
        s = storage.data["settings"]
        await query.message.reply_text(
            f"<blockquote><b>⚙️ {sc('settings')}</b>\n"
            f"📊 {sc('current daily limit')}: <b>{s['daily_limit']}</b>\n"
            f"⏱️ {sc('delay')}: <b>{s['min_delay']}s–{s['max_delay']}s</b>\n\n"
            f"{sc('send new numeric daily limit (e.g. 50):')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )


async def _run_add_job(bot, user_id: int, target_group: str) -> None:
    if ADD_LOCK.locked():
        await bot.send_message(
            chat_id=user_id,
            text=f"<blockquote>⏳ {sc('an add job is already running. please wait.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return

    async with ADD_LOCK:
        acc = get_active_account()
        members = storage.data.get("scraped_members", [])
        if not API_ID or not API_HASH:
            await bot.send_message(
                chat_id=user_id,
                text=f"<blockquote>❌ {sc('api_id / api_hash missing in environment variables.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        if not acc or not acc.get("string_session"):
            await bot.send_message(
                chat_id=user_id,
                text=f"<blockquote>❌ {sc('no active telethon string session found. add an account in owner panel.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        if not members:
            await bot.send_message(
                chat_id=user_id,
                text=f"<blockquote>❌ {sc('no scraped members in database. run /scrape first.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return

        settings = storage.data["settings"]
        remaining_daily = max(0, settings["daily_limit"] - storage.data["daily_stats"]["added_today"])
        if remaining_daily <= 0:
            await bot.send_message(
                chat_id=user_id,
                text=f"<blockquote>⚠️ {sc('daily add limit reached for today.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return

        await bot.send_message(
            chat_id=user_id,
            text=(
                f"<blockquote>🚀 <b>{sc('starting member add job')}</b>\n"
                f"🎯 {sc('target')}: <code>{target_group}</code>\n"
                f"📱 {sc('account')}: <code>{acc['phone']}</code>\n"
                f"📊 {sc('remaining daily cap')}: <b>{remaining_daily}</b></blockquote>"
            ),
            parse_mode=ParseMode.HTML,
        )

        async def _log_cb(note: str) -> None:
            await send_log_text(bot, "all", note)

        result = await add_members_batch(
            string_session=acc["string_session"],
            target_group=target_group,
            members=members,
            daily_limit=remaining_daily,
            max_attempts=settings["max_attempts"],
            min_delay=settings["min_delay"],
            max_delay=settings["max_delay"],
            on_log=_log_cb,
        )

        storage.record_add_outcome(
            account_id=acc["id"],
            added=result["added"],
            attempted=result["attempts"],
        )

        summary = (
            f"<blockquote><b>📊 {sc('add job completed')}</b>\n"
            f"🎯 {sc('target')}: <code>{target_group}</code>\n"
            f"✅ {sc('added')}: <b>{result['added']}</b>\n"
            f"🔒 {sc('privacy skipped')}: <b>{result['privacy_skipped']}</b>\n"
            f"⏳ {sc('flood waits')}: <b>{result['flood_waits']}</b>\n"
            f"❌ {sc('other failed')}: <b>{result['failed']}</b></blockquote>"
        )
        await bot.send_message(chat_id=user_id, text=summary, parse_mode=ParseMode.HTML)
        await send_log_text(bot, "all", f"👤 <code>{user_id}</code>\n{summary}")


async def on_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return
    awaiting = context.user_data.get("awaiting")
    if not awaiting:
        return

    text = (update.message.text or "").strip()
    user_id = update.effective_user.id
    context.user_data.pop("awaiting", None)

    if awaiting == "target_group_link":
        storage.add_target_link(text)
        context.application.create_task(_run_add_job(context.bot, user_id, text))
        return

    if not storage.is_sudo(user_id):
        return

    if awaiting == "scrape_source_group":
        acc = get_active_account()
        if not API_ID or not API_HASH or not acc or not acc.get("string_session"):
            await update.message.reply_text(
                f"<blockquote>❌ {sc('configure api_id, api_hash & an account string session first.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        await update.message.reply_text(
            f"<blockquote>🔍 {sc('scraping members from')} <code>{text}</code>...</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        try:
            scraped = await scrape_group_members(acc["string_session"], text, limit=500)
            storage.set_scraped_members(scraped)
            await update.message.reply_text(
                f"<blockquote>✅ {sc('scraped')} <b>{len(scraped)}</b> {sc('members and saved to storage.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            await send_log(context, "all", f"🔍 <b>{sc('scraped members')}</b>: <b>{len(scraped)}</b> from <code>{text}</code>")
        except Exception as exc:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('scrape failed')}: <code>{type(exc).__name__}: {exc}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
        return

    if awaiting == "add_account_phone":
        context.user_data["pending_phone"] = text
        context.user_data["awaiting"] = "add_account_session"
        await update.message.reply_text(
            f"<blockquote>🔑 {sc('step 2/2: send telethon string session for')} <code>{text}</code>:</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return

    if awaiting == "add_account_session":
        phone = context.user_data.pop("pending_phone", "unknown")
        if not API_ID or not API_HASH:
            storage.add_account_record(phone=phone, string_session=text, active=True)
            await update.message.reply_text(
                f"<blockquote>⚠️ {sc('saved session without live check (set api_id & api_hash to validate).')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        ok, info = await validate_string_session(text)
        if not ok:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('invalid session')}: <code>{info}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        acc = storage.add_account_record(phone=phone, string_session=text, active=True)
        await update.message.reply_text(
            f"<blockquote>✅ {sc('session verified & saved')} (<code>{info}</code>) — <code>{acc['id']}</code></blockquote>",
            parse_mode=ParseMode.HTML,
        )
        await send_log(context, "all", f"📱 <b>{sc('account added')}</b>: <code>{phone}</code> ({info})")
        return

    if awaiting == "add_target_link":
        storage.add_target_link(text)
        await update.message.reply_text(f"<blockquote>✅ {sc('target link added')}: <code>{text}</code></blockquote>", parse_mode=ParseMode.HTML)
    elif awaiting == "broadcast_msg":
        sent = 0
        for uid in list(storage.data["users"]):
            try:
                await context.bot.send_message(
                    chat_id=uid,
                    text=f"<blockquote><b>📢 {sc('broadcast')}</b>\n{text}</blockquote>",
                    parse_mode=ParseMode.HTML,
                )
                sent += 1
            except Exception:
                continue
        await update.message.reply_text(
            f"<blockquote>✅ {sc('broadcast sent to')} <b>{sent}</b> {sc('users.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif awaiting == "toggle_sudo_id":
        if not text.lstrip("-").isdigit():
            await update.message.reply_text(
                f"<blockquote>❌ {sc('please send a valid numeric user id.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        added = storage.toggle_sudo(int(text))
        await update.message.reply_text(
            f"<blockquote>{'✅' if added else '🗑️'} {sc('sudo status for')} <code>{text}</code>: "
            f"<b>{sc('added') if added else sc('removed')}</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif awaiting == "set_daily_limit":
        if not text.isdigit() or int(text) < 1:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('please send a positive number.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        storage.data["settings"]["daily_limit"] = int(text)
        storage.save()
        await update.message.reply_text(
            f"<blockquote>✅ {sc('daily limit updated to')} <b>{int(text)}</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )


def main() -> None:
    health_server = start_health_server(PORT)
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("guide", cmd_guide))
    app.add_handler(CommandHandler("scrape", cmd_scrape))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("redeem", cmd_redeem))
    app.add_handler(CommandHandler("owner", cmd_owner))

    app.add_handler(MessageHandler(filters.StatusUpdate.ALL, on_chat_member_update))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text_input))

    try:
        print(f"[POLLING] Starting {BOT_USERNAME} ({BOT_LINK})...", flush=True)
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
