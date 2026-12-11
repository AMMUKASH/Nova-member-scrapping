import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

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

from config import (
    API_HASH,
    API_ID,
    BOT_LINK,
    BOT_TOKEN,
    BOT_USERNAME,
    LOG_CHANNEL_ID,
    OWNER_USERNAME,
    PORT,
    START_IMG_URL,
    SUPPORT_CHAT_URL,
    UPDATE_CHANNEL_URL,
    UPDATE_CHANNEL_USERNAME,
    to_small_caps,
)
from health_server import start_health_server
from storage import BotStorage
from telethon_engine import (
    add_members_batch,
    cancel_login_session,
    scrape_group_members,
    send_login_otp,
    submit_login_otp,
    submit_login_password,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("NovaSrpBot")

storage = BotStorage()
ADD_LOCK = asyncio.Lock()
LOGIN_SESSIONS: dict[int, dict[str, Any]] = {}


def sc(text: str) -> str:
    return to_small_caps(text)


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def get_active_account() -> dict[str, Any] | None:
    for acc in storage.data.get("accounts", []):
        if acc.get("active", True) and acc.get("string_session"):
            return acc
    return None


async def send_log_text(bot, category: str, message: str) -> None:
    if not storage.data["settings"].get("logs_enabled", True) or not LOG_CHANNEL_ID:
        return
    stamp = _now_utc()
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
            InlineKeyboardButton(f"📊 {sc('live counters')}", callback_data="menu_stats"),
            InlineKeyboardButton(f"📱 {sc('accounts')}", callback_data="op_accounts"),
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
                InlineKeyboardButton(f"📊 {sc('live counters')}", callback_data="menu_stats"),
                InlineKeyboardButton(f"🎯 {sc('target links')}", callback_data="op_targets"),
            ],
            [
                InlineKeyboardButton(f"👥 {sc('bot users')}", callback_data="op_users"),
                InlineKeyboardButton(f"🎟️ {sc('redeem codes')}", callback_data="op_redeem"),
            ],
            [
                InlineKeyboardButton(f"📢 {sc('broadcast')}", callback_data="op_broadcast"),
                InlineKeyboardButton(f"🔑 {sc('sudo users')}", callback_data="op_sudo"),
            ],
            [
                InlineKeyboardButton(f"⚙️ {sc('settings')}", callback_data="op_settings"),
                InlineKeyboardButton(f"⬅️ {sc('back to start')}", callback_data="back_start"),
            ],
        ]
    )


def format_start_caption(user) -> str:
    mention = f"<a href='tg://user?id={user.id}'>{user.first_name or 'User'}</a>"
    accs = storage.data["accounts"]
    active_acc = sum(1 for a in accs if a.get("active", True) and a.get("string_session"))
    total_acc = len(accs)
    settings = storage.data["settings"]
    ds = storage.data["daily_stats"]
    ts = storage.data["total_stats"]
    return (
        f"<blockquote><b>🤖 {sc('nova scraper & member adder')}</b>\n"
        f"👋 {sc('hello')} {mention}!\n\n"
        f"📱 {sc('logged-in accounts')}: <b>{active_acc} {sc('active')} / {total_acc} {sc('total')}</b>\n"
        f"💾 {sc('scraped available')}: <b>{len(storage.data['scraped_members'])}</b>\n"
        f"✅ {sc('today added')}: <b>{ds['added_today']} / {settings['daily_limit']}</b>\n"
        f"🏆 {sc('total members added')}: <b>{ts['total_added']}</b>\n"
        f"🔒 {sc('privacy skipped')}: <b>{ts['total_privacy_skipped']}</b>\n"
        f"⏱️ {sc('delay')}: <b>{settings['min_delay']}s–{settings['max_delay']}s</b>\n\n"
        f"👑 {sc('owner')}: {OWNER_USERNAME}</blockquote>"
    )


def format_full_stats() -> str:
    accs = storage.data["accounts"]
    active_acc = sum(1 for a in accs if a.get("active", True) and a.get("string_session"))
    total_acc = len(accs)
    ds = storage.data["daily_stats"]
    ts = storage.data["total_stats"]
    s = storage.data["settings"]
    rem = max(0, s["daily_limit"] - ds["added_today"])

    return (
        f"<blockquote><b>📊 {sc('complete live counters')}</b>\n\n"
        f"<b>📱 {sc('accounts counter')}:</b>\n"
        f"• {sc('total accounts')}: <b>{total_acc}</b>\n"
        f"• {sc('active logged-in')}: <b>{active_acc}</b>\n"
        f"• {sc('inactive / paused')}: <b>{total_acc - active_acc}</b>\n\n"
        f"<b>📅 {sc('today counters')} ({ds['date']}):</b>\n"
        f"• {sc('members added today')}: <b>{ds['added_today']} / {s['daily_limit']}</b>\n"
        f"• {sc('remaining daily cap')}: <b>{rem}</b>\n"
        f"• {sc('attempts today')}: <b>{ds['attempts_today']}</b>\n"
        f"• {sc('privacy skipped today')}: <b>{ds['privacy_skipped_today']}</b>\n"
        f"• {sc('failed today')}: <b>{ds['failed_today']}</b>\n\n"
        f"<b>🏆 {sc('all-time counters')}:</b>\n"
        f"• {sc('available scraped db')}: <b>{len(storage.data['scraped_members'])}</b>\n"
        f"• {sc('total scraped ever')}: <b>{ts['total_scraped']}</b>\n"
        f"• {sc('total members added')}: <b>{ts['total_added']}</b>\n"
        f"• {sc('total attempts')}: <b>{ts['total_attempts']}</b>\n"
        f"• {sc('total privacy skipped')}: <b>{ts['total_privacy_skipped']}</b>\n"
        f"• {sc('total floodwaits')}: <b>{ts['total_flood_waits']}</b>\n"
        f"• {sc('total failed')}: <b>{ts['total_failed']}</b>\n"
        f"• {sc('bot users')}: <b>{len(storage.data['users'])}</b>\n\n"
        f"<b>🕒 {sc('last activity')}:</b>\n"
        f"• {sc('last scrape')}: <b>{ts['last_scrape_count']}</b> from <code>{ts['last_scrape_source']}</code> ({ts['last_scrape_time']})\n"
        f"• {sc('last add')}: <b>{ts['last_add_count']}</b> to <code>{ts['last_add_target']}</code> ({ts['last_add_time']})</blockquote>"
    )


def format_accounts_report() -> tuple[str, InlineKeyboardMarkup]:
    accs = storage.data["accounts"]
    active_count = sum(1 for a in accs if a.get("active", True) and a.get("string_session"))
    total_count = len(accs)

    header = (
        f"<blockquote><b>📱 {sc('logged-in accounts & counters')}</b>\n"
        f"📊 {sc('summary')}: <b>{active_count} {sc('active')} / {total_count} {sc('total')}</b>\n\n"
    )

    if not accs:
        body = f"<i>{sc('abhi koi account login nahi hai. /add_account se login karein.')}</i></blockquote>"
        kb = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton(f"➕ {sc('add account')}", callback_data="op_add_account")],
                [InlineKeyboardButton(f"⬅️ {sc('owner panel')}", callback_data="owner_panel")],
            ]
        )
        return header + body, kb

    blocks = []
    buttons = []
    for idx, acc in enumerate(accs, start=1):
        has_sess = bool(acc.get("string_session"))
        is_on = bool(acc.get("active", True)) and has_sess
        status_icon = "🟢" if is_on else "🔴"
        label = acc.get("label") or "No Username"
        tg_uid = acc.get("tg_user_id") or "N/A"
        logged_at = acc.get("logged_in_at") or "N/A"
        blocks.append(
            f"<b>{idx}. {status_icon} {acc['phone']}</b> ({label})\n"
            f"   🆔 <code>{tg_uid}</code> | 🕒 <code>{logged_at}</code>\n"
            f"   📈 {sc('today')}: <b>{acc.get('added_today', 0)}</b> {sc('added')} / <b>{acc.get('attempts_today', 0)}</b> {sc('tries')}\n"
            f"   🏆 {sc('total')}: <b>{acc.get('total_added', 0)}</b> {sc('added')} | 🔒 <b>{acc.get('total_privacy_skipped', 0)}</b> {sc('privacy')}"
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    f"{'⏸️ Pause' if is_on else '▶️ Enable'} #{idx}",
                    callback_data=f"acc_toggle:{acc['id']}",
                ),
                InlineKeyboardButton(
                    f"🗑️ Delete #{idx}",
                    callback_data=f"acc_del:{acc['id']}",
                ),
            ]
        )

    buttons.append([InlineKeyboardButton(f"➕ {sc('add account')}", callback_data="op_add_account")])
    buttons.append([InlineKeyboardButton(f"⬅️ {sc('owner panel')}", callback_data="owner_panel")])

    full_text = header + "\n\n".join(blocks) + "</blockquote>"
    return full_text, InlineKeyboardMarkup(buttons)


def format_help_menu() -> str:
    return (
        f"<blockquote><b>🆘 {sc('help menu')}</b>\n\n"
        f"🔹 /start — {sc('open main panel')}\n"
        f"🔹 /add_account — {sc('login account via phone -> otp -> password')}\n"
        f"🔹 /accounts — {sc('check logged-in accounts & per-account stats')}\n"
        f"🔹 /stats — {sc('view complete live counters')}\n"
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
        f"2️⃣ <b>{sc('add account')}</b>: {sc('use /add_account and enter phone -> otp -> password to auto-save session.')}\n"
        f"3️⃣ <b>{sc('check accounts & stats')}</b>: {sc('use /accounts & /stats to see logged-in accounts and member counters.')}\n"
        f"4️⃣ <b>{sc('scrape & add')}</b>: {sc('scrape members first, then add to target group with limit')} "
        f"(<b>{settings['daily_limit']}</b>) {sc('and delay')} "
        f"(<b>{settings['min_delay']}s–{settings['max_delay']}s</b>).\n"
        f"5️⃣ <b>{sc('privacy note')}</b>: {sc('privacy-restricted users cannot be force-added and are safely skipped.')}</blockquote>"
    )


def format_owner_panel() -> str:
    ds = storage.data["daily_stats"]
    ts = storage.data["total_stats"]
    settings = storage.data["settings"]
    accs = storage.data["accounts"]
    active_acc = sum(1 for a in accs if a.get("active", True) and a.get("string_session"))
    total_acc = len(accs)
    return (
        f"<blockquote><b>👑 {sc('owner panel')}</b>\n\n"
        f"📊 <b>{sc('quick counters')}</b>:\n"
        f"📱 {sc('accounts')}: <b>{active_acc} {sc('active')} / {total_acc} {sc('total')}</b>\n"
        f"💾 {sc('scraped available')}: <b>{len(storage.data['scraped_members'])}</b>\n"
        f"✅ {sc('today added')}: <b>{ds['added_today']} / {settings['daily_limit']}</b>\n"
        f"🏆 {sc('total added ever')}: <b>{ts['total_added']}</b>\n"
        f"🔒 {sc('total privacy skipped')}: <b>{ts['total_privacy_skipped']}</b>\n"
        f"🎯 {sc('target links')}: <b>{len(storage.data['target_links'])}</b>\n"
        f"👤 {sc('bot users')}: <b>{len(storage.data['users'])}</b>\n"
        f"⚙️ {sc('limit / delay')}: <b>{settings['daily_limit']} / {settings['min_delay']}s–{settings['max_delay']}s</b>\n\n"
        f"👇 <i>{sc('manage options')}:</i></blockquote>"
    )


async def start_add_account_prompt(message, user_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not API_ID or not API_HASH:
        await message.reply_text(
            f"<blockquote>❌ {sc('set api_id and api_hash in environment variables first.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return
    old = LOGIN_SESSIONS.pop(user_id, None)
    await cancel_login_session(old)
    context.user_data["awaiting"] = "login_phone"
    await message.reply_text(
        f"<blockquote>📱 <b>{sc('add account')} (1/3)</b>\n"
        f"{sc('send phone number with country code (e.g. +919876543210):')}</blockquote>",
        parse_mode=ParseMode.HTML,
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


async def cmd_add_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return
    await start_add_account_prompt(update.message, user.id, context)


async def cmd_accounts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return
    text, kb = format_accounts_report()
    await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return
    await update.message.reply_text(
        format_full_stats(),
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(f"🔄 {sc('refresh stats')}", callback_data="menu_stats")]]
        ),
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
    elif not storage.is_sudo(user.id):
        await query.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
    elif data == "menu_stats":
        await query.message.reply_text(
            format_full_stats(),
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(f"🔄 {sc('refresh stats')}", callback_data="menu_stats")],
                    [InlineKeyboardButton(f"⬅️ {sc('owner panel')}", callback_data="owner_panel")],
                ]
            ),
            parse_mode=ParseMode.HTML,
        )
    elif data == "owner_panel":
        await query.message.reply_text(
            format_owner_panel(),
            reply_markup=build_owner_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    elif data == "op_accounts":
        text, kb = format_accounts_report()
        await query.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    elif data.startswith("acc_toggle:"):
        acc_id = data.split(":", 1)[1]
        storage.toggle_account_active(acc_id)
        text, kb = format_accounts_report()
        await query.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    elif data.startswith("acc_del:"):
        acc_id = data.split(":", 1)[1]
        storage.delete_account(acc_id)
        text, kb = format_accounts_report()
        await query.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    elif data == "op_add_account":
        await start_add_account_prompt(query.message, user.id, context)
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
                text=f"<blockquote>❌ {sc('no active session found. run /add_account first.')}</blockquote>",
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
                f"📱 {sc('account')}: <code>{acc['phone']}</code> ({acc.get('label', '')})\n"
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
            target_group=target_group,
            added=result["added"],
            attempted=result["attempts"],
            privacy_skipped=result["privacy_skipped"],
            flood_waits=result["flood_waits"],
            failed=result["failed"],
        )

        ts = storage.data["total_stats"]
        summary = (
            f"<blockquote><b>📊 {sc('add job completed')}</b>\n"
            f"🎯 {sc('target')}: <code>{target_group}</code>\n"
            f"📱 {sc('account')}: <code>{acc['phone']}</code>\n"
            f"✅ {sc('added in this run')}: <b>{result['added']}</b>\n"
            f"🔒 {sc('privacy skipped')}: <b>{result['privacy_skipped']}</b>\n"
            f"⏳ {sc('flood waits')}: <b>{result['flood_waits']}</b>\n"
            f"❌ {sc('other failed')}: <b>{result['failed']}</b>\n\n"
            f"🏆 <b>{sc('total added ever')}: {ts['total_added']}</b></blockquote>"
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
                f"<blockquote>❌ {sc('configure api_id, api_hash & login an account first.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        await update.message.reply_text(
            f"<blockquote>🔍 {sc('scraping members from')} <code>{text}</code>...</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        try:
            scraped = await scrape_group_members(acc["string_session"], text, limit=500)
            storage.set_scraped_members(scraped, source_group=text)
            await update.message.reply_text(
                f"<blockquote>✅ {sc('scraped')} <b>{len(scraped)}</b> {sc('members and saved to database.')}\n"
                f"🏆 {sc('total scraped ever')}: <b>{storage.data['total_stats']['total_scraped']}</b></blockquote>",
                parse_mode=ParseMode.HTML,
            )
            await send_log(context, "all", f"🔍 <b>{sc('scraped members')}</b>: <b>{len(scraped)}</b> from <code>{text}</code>")
        except Exception as exc:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('scrape failed')}: <code>{type(exc).__name__}: {exc}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
        return

    if awaiting == "login_phone":
        await update.message.reply_text(
            f"<blockquote>📨 {sc('sending otp to')} <code>{text}</code>...</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        ok, info, session_state = await send_login_otp(text)
        if not ok or not session_state:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('otp send failed')}: <code>{info}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        LOGIN_SESSIONS[user_id] = session_state
        context.user_data["awaiting"] = "login_otp"
        await update.message.reply_text(
            f"<blockquote>🔑 <b>{sc('step 2/3: otp sent')}</b>\n"
            f"{sc('send the otp code you received on telegram:')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return

    if awaiting == "login_otp":
        session_state = LOGIN_SESSIONS.get(user_id)
        if not session_state:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('login session expired. run /add_account again.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        status, info, string_session, tg_uid = await submit_login_otp(session_state, text)
        if status == "need_password":
            context.user_data["awaiting"] = "login_password"
            await update.message.reply_text(
                f"<blockquote>🔐 <b>{sc('step 3/3: 2fa password required')}</b>\n"
                f"{sc('send your telegram account password:')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        LOGIN_SESSIONS.pop(user_id, None)
        if status != "done" or not string_session:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('login failed')}: <code>{info}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        storage.add_account_record(
            phone=session_state["phone"],
            string_session=string_session,
            active=True,
            account_label=info,
            tg_user_id=tg_uid,
        )
        total_accs = len(storage.data["accounts"])
        await update.message.reply_text(
            f"<blockquote>✅ <b>{sc('account logged in & saved')}</b>\n"
            f"📱 <code>{session_state['phone']}</code> ({info})\n"
            f"🆔 <code>{tg_uid}</code> | {sc('total accounts')}: <b>{total_accs}</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )
        await send_log(context, "all", f"📱 <b>{sc('account added')}</b>: <code>{session_state['phone']}</code> ({info})")
        return

    if awaiting == "login_password":
        session_state = LOGIN_SESSIONS.pop(user_id, None)
        if not session_state:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('login session expired. run /add_account again.')}</blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        ok, info, string_session, tg_uid = await submit_login_password(session_state, text)
        if not ok or not string_session:
            await update.message.reply_text(
                f"<blockquote>❌ {sc('2fa login failed')}: <code>{info}</code></blockquote>",
                parse_mode=ParseMode.HTML,
            )
            return
        storage.add_account_record(
            phone=session_state["phone"],
            string_session=string_session,
            active=True,
            account_label=info,
            tg_user_id=tg_uid,
        )
        total_accs = len(storage.data["accounts"])
        await update.message.reply_text(
            f"<blockquote>✅ <b>{sc('account logged in & saved')}</b>\n"
            f"📱 <code>{session_state['phone']}</code> ({info})\n"
            f"🆔 <code>{tg_uid}</code> | {sc('total accounts')}: <b>{total_accs}</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )
        await send_log(context, "all", f"📱 <b>{sc('account added')}</b>: <code>{session_state['phone']}</code> ({info})")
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
    app.add_handler(CommandHandler("add_account", cmd_add_account))
    app.add_handler(CommandHandler("accounts", cmd_accounts))
    app.add_handler(CommandHandler("stats", cmd_stats))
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
        logger.info("Starting %s (%s)...", BOT_USERNAME, BOT_LINK)
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
