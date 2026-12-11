import asyncio
import logging
from datetime import datetime, timezone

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
    START_IMG_URL,
    SUPPORT_CHAT_URL,
    UPDATE_CHANNEL_URL,
    UPDATE_CHANNEL_USERNAME,
    to_small_caps,
)
from health_server import start_health_server
from storage import BotStorage
from telethon_engine import add_members_batch, scrape_group_members, validate_string_session

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("NovaSrpBot")

storage = BotStorage()
ADD_LOCK = asyncio.Lock()


def sc(text: str) -> str:
    return to_small_caps(text)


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
        await bot.send_message(
            chat_id=LOG_CHANNEL_ID,
            text=text,
            parse_mode=ParseMode.HTML,
        )
    except Exception as exc:
        logger.warning("Failed to send log message: %s", exc)


async def send_log(context: ContextTypes.DEFAULT_TYPE, category: str, message: str) -> None:
    await send_log_text(context.bot, category, message)


def get_active_account() -> dict | None:
    for acc in storage.data.get("accounts", []):
        if acc.get("active", True) and acc.get("string_session"):
            return acc
    return None


async def is_fsb_joined(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if storage.is_sudo(user_id):
        return True
    chat_ref = f"@{UPDATE_CHANNEL_USERNAME}"
    try:
        member = await context.bot.get_chat_member(chat_id=chat_ref, user_id=user_id)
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
        f"3️⃣ <b>{sc('scrape & add')}</b>: {sc('use scrape to collect members, then add to target group with limit')} "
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
    targets_count = len(storage.data["target_links"])
    users_count = len(storage.data["users"])
    scraped_count = len(storage.data["scraped_members"])
    return (
        f"<blockquote><b>👑 {sc('owner panel')}</b>\n\n"
        f"📊 <b>{sc('quick stats')}</b>:\n"
        f"📱 {sc('accounts')}: <b>{active_acc} {sc('active')} / {total_acc} {sc('total')}</b>\n"
        f"🎯 {sc('target links')}: <b>{targets_count}</b>\n"
        f"💾 {sc('scraped members')}: <b>{scraped_count}</b>\n"
        f"👤 {sc('bot users')}: <b>{users_count}</b>\n"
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
        category="start",
        message=(
            f"🟢 <b>{sc('user started bot')}</b>\n"
            f"👤 {user.full_name} (<code>{user.id}</code>)\n"
            f"🆕 {sc('new user')}: <b>{is_new}</b>"
        ),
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
    if not update.message:
        return
    await update.message.reply_text(
        format_help_menu(),
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(f"📖 {sc('guide')}", callback_data="menu_guide")]]
        ),
        parse_mode=ParseMode.HTML,
    )


async def cmd_guide(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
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
        await update.message.reply_text(
            f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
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
        await update.message.reply_text(
            f"<blockquote>🎟️ {sc('usage')}: <code>/redeem CODE</code></blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return
    ok, info = storage.claim_redeem_code(context.args[0], user.id)
    await update.message.reply_text(
        f"<blockquote>{'✅' if ok else '❌'} {sc(info)}</blockquote>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not update.message:
        return
    if not user or not storage.is_sudo(user.id):
        await update.message.reply_text(
            f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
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
    new_status = cmu.new_chat_member.status

    if new_status in {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR}:
        await send_log(
            context,
            category="add me",
            message=(
                f"➕ <b>{sc('bot added to chat')}</b>\n"
                f"📌 {chat.title or 'Private'} (<code>{chat.id}</code>)\n"
                f"👤 {sc('by')}: {actor.full_name if actor else 'Unknown'} (<code>{actor.id if actor else 0}</code>)"
            ),
        )
    elif new_status in {ChatMemberStatus.LEFT, ChatMemberStatus.BANNED}:
        await send_log(
            context,
            category="leave",
            message=(
                f"➖ <b>{sc('bot left / removed from chat')}</b>\n"
                f"📌 {chat.title or 'Private'} (<code>{chat.id}</code>)\n"
                f"👤 {sc('by')}: {actor.full_name if actor else 'Unknown'} (<code>{actor.id if actor else 0}</code>)"
            ),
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
        return

    if data == "menu_guide":
        await query.message.reply_text(format_guide_text(), parse_mode=ParseMode.HTML)
        return

    if data == "menu_scrape":
        if not storage.is_sudo(user.id):
            await query.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
            return
        await start_scrape_prompt(query.message, context)
        return

    if data == "menu_add":
        await start_add_prompt(query.message, context)
        return

    if data == "back_start":
        await query.message.reply_photo(
            photo=START_IMG_URL,
            caption=format_start_caption(user),
            reply_markup=build_start_keyboard(user.id),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "owner_panel":
        if not storage.is_sudo(user.id):
            await query.message.reply_text(f"<blockquote>⛔ {sc('access denied.')}</blockquote>", parse_mode=ParseMode.HTML)
            return
        await query.message.reply_text(
            format_owner_panel(),
            reply_markup=build_owner_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    if not storage.is_sudo(user.id):
        await query.message.reply_text(f"<blockquote>⛔ {sc('owner / sudo access only.')}</blockquote>", parse_mode=ParseMode.HTML)
        return

    if data == "op_accounts":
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
        already_added_today = storage.data["daily_stats"]["added_today"]
        remaining_daily = max(0, settings["daily_limit"] - already_added_today)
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
            await send_log(
                context,
                category="all",
                message=f"🔍 <b>{sc('scraped members')}</b>: <b>{len(scraped)}</b> from <code>{text}</code>",
            )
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
        await send_log(context, category="all", message=f"📱 <b>{sc('account added')}</b>: <code>{phone}</code> ({info})")
        return

    if awaiting == "add_target_link":
        storage.add_target_link(text)
        await update.message.reply_text(
            f"<blockquote>✅ {sc('target link added')}: <code>{text}</code></blockquote>",
            parse_mode=ParseMode.HTML,
        )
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
    health_server = start_health_server()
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
        logger.info("Starting %s (%s)...", BOT_USERNAME, BOT_LINK)
        app.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
