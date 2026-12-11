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
    BOT_LINK,
    BOT_TOKEN,
    BOT_USERNAME,
    LOG_CHANNEL_ID,
    OWNER_ID,
    OWNER_USERNAME,
    START_IMG_URL,
    SUPPORT_CHAT_URL,
    UPDATE_CHANNEL_URL,
    UPDATE_CHANNEL_USERNAME,
    to_small_caps,
)
from health_server import start_health_server
from storage import BotStorage

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("NovaSrpBot")

storage = BotStorage()


def sc(text: str) -> str:
    return to_small_caps(text)


async def send_log(context: ContextTypes.DEFAULT_TYPE, category: str, message: str) -> None:
    if not storage.data["settings"].get("logs_enabled", True):
        return
    if not LOG_CHANNEL_ID:
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    text = (
        f"<blockquote><b>📜 {sc('all logs')} | {sc(category)}</b>\n"
        f"🕒 <code>{stamp}</code>\n"
        f"{message}</blockquote>"
    )
    try:
        await context.bot.send_message(
            chat_id=LOG_CHANNEL_ID,
            text=text,
            parse_mode=ParseMode.HTML,
        )
    except Exception as exc:
        logger.warning("Failed to send log message: %s", exc)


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
            InlineKeyboardButton(f"📖 {sc('guide')}", callback_data="menu_guide"),
        ],
        [
            InlineKeyboardButton(f"🆘 {sc('help menu')}", callback_data="menu_help"),
            InlineKeyboardButton(f"📢 {sc('updates')}", url=UPDATE_CHANNEL_URL),
        ],
        [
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
    active_acc = sum(1 for a in storage.data["accounts"] if a.get("active", True))
    total_acc = len(storage.data["accounts"])
    settings = storage.data["settings"]
    return (
        f"<blockquote><b>🤖 {sc('nova scraper & member adder')}</b>\n"
        f"👋 {sc('hello')} {mention}!\n\n"
        f"⚡ {sc('scrape members & manage group invites with safe rate limits.')}\n"
        f"📱 {sc('active accounts')}: <b>{active_acc} / {total_acc}</b>\n"
        f"📊 {sc('daily limit')}: <b>{settings['daily_limit']}</b> | "
        f"⏱️ {sc('delay')}: <b>{settings['min_delay']}s–{settings['max_delay']}s</b>\n\n"
        f"👑 {sc('owner')}: {OWNER_USERNAME}</blockquote>"
    )


def format_help_menu() -> str:
    return (
        f"<blockquote><b>🆘 {sc('help menu')}</b>\n\n"
        f"🔹 /start — {sc('open main panel')}\n"
        f"🔹 /guide — {sc('complete step-by-step guide')}\n"
        f"🔹 /help — {sc('show this help menu')}\n"
        f"🔹 /add — {sc('start add members workflow')}\n"
        f"🔹 /redeem &lt;code&gt; — {sc('claim access code')}\n"
        f"🔹 /owner — {sc('open owner control panel')}</blockquote>"
    )


def format_guide_text() -> str:
    settings = storage.data["settings"]
    return (
        f"<blockquote><b>📖 {sc('complete guide')}</b>\n\n"
        f"1️⃣ <b>{sc('channel join')}</b>: {sc('join our update channel first.')}\n"
        f"2️⃣ <b>{sc('add accounts')}</b>: {sc('owner adds telethon session accounts in owner panel.')}\n"
        f"3️⃣ <b>{sc('set target & limits')}</b>: {sc('configure target group links, daily limit')} "
        f"(<b>{settings['daily_limit']}</b>) {sc('and delay')} "
        f"(<b>{settings['min_delay']}s–{settings['max_delay']}s</b>).\n"
        f"4️⃣ <b>{sc('privacy note')}</b>: {sc('users with group privacy enabled cannot be force-added and are safely skipped.')}\n"
        f"5️⃣ <b>{sc('logs')}</b>: {sc('start, add me, leave & all events are sent to the log channel.')}</blockquote>"
    )


def format_owner_panel() -> str:
    stats = storage.data["daily_stats"]
    settings = storage.data["settings"]
    active_acc = sum(1 for a in storage.data["accounts"] if a.get("active", True))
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


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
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
    await update.message.reply_text(
        format_help_menu(),
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(f"📖 {sc('guide')}", callback_data="menu_guide")]]
        ),
        parse_mode=ParseMode.HTML,
    )


async def cmd_guide(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        format_guide_text(),
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(f"🆘 {sc('help menu')}", callback_data="menu_help")]]
        ),
        parse_mode=ParseMode.HTML,
    )


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    if not await is_fsb_joined(user.id, context):
        await update.message.reply_text(
            f"<blockquote>🔒 {sc('join update channel first to continue.')}</blockquote>",
            reply_markup=build_fsb_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    context.user_data["awaiting"] = "target_group_link"
    settings = storage.data["settings"]
    scraped_len = len(storage.data["scraped_members"])
    used_today = storage.data["daily_stats"]["added_today"]
    daily_cap = settings["daily_limit"]
    rem = max(0, daily_cap - used_today)

    msg = (
        f"<blockquote><b>➕ {sc('add members')}</b>\n\n"
        f"💾 <b>{scraped_len}</b> {sc('members available in database.')}\n"
        f"📊 {sc('daily limit')}: <b>{used_today}/{daily_cap} {sc('used')} | {rem} {sc('remaining')}</b>\n"
        f"⏱️ {sc('adding speed')}: <b>{settings['min_delay']}s–{settings['max_delay']}s {sc('per member')}</b>\n\n"
        f"{sc('please send the target group link where you want to add members:')}</blockquote>"
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML)


async def cmd_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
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
    if not query or not query.from_user:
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

    if data == "menu_add":
        context.user_data["awaiting"] = "target_group_link"
        settings = storage.data["settings"]
        scraped_len = len(storage.data["scraped_members"])
        used_today = storage.data["daily_stats"]["added_today"]
        daily_cap = settings["daily_limit"]
        rem = max(0, daily_cap - used_today)
        await query.message.reply_text(
            f"<blockquote><b>➕ {sc('add members')}</b>\n\n"
            f"💾 <b>{scraped_len}</b> {sc('members available in database.')}\n"
            f"📊 {sc('daily limit')}: <b>{used_today}/{daily_cap} {sc('used')} | {rem} {sc('remaining')}</b>\n"
            f"⏱️ {sc('adding speed')}: <b>{settings['min_delay']}s–{settings['max_delay']}s {sc('per member')}</b>\n\n"
            f"{sc('please send the target group link where you want to add members:')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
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
            f"{'🟢' if a.get('active', True) else '🔴'} <code>{a['phone']}</code> — "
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
            f"<blockquote>📱 {sc('send phone number (e.g. +919876543210) to register account slot:')}</blockquote>",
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
        await send_log(
            context,
            category="all",
            message=(
                f"🎯 <b>{sc('target link submitted')}</b>\n"
                f"👤 <code>{user_id}</code>\n"
                f"🔗 <code>{text}</code>"
            ),
        )
        await update.message.reply_text(
            f"<blockquote>✅ {sc('target link saved')}: <code>{text}</code>\n"
            f"⚙️ {sc('attach telethon string session in config/storage to execute live invites.')}</blockquote>",
            parse_mode=ParseMode.HTML,
        )
        return

    if not storage.is_sudo(user_id):
        return

    if awaiting == "add_account_phone":
        acc = storage.add_account_record(phone=text)
        await send_log(
            context,
            category="all",
            message=f"📱 <b>{sc('account added')}</b>: <code>{acc['phone']}</code> (<code>{acc['id']}</code>)",
        )
        await update.message.reply_text(
            f"<blockquote>✅ {sc('account saved')}: <code>{acc['phone']}</code></blockquote>",
            parse_mode=ParseMode.HTML,
        )
    elif awaiting == "add_target_link":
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


async def _on_startup(application: Application) -> None:
    application.bot_data["health_runner"] = await start_health_server()


async def _on_shutdown(application: Application) -> None:
    runner = application.bot_data.get("health_runner")
    if runner:
        await runner.cleanup()


def main() -> None:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(_on_startup)
        .post_shutdown(_on_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("guide", cmd_guide))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("redeem", cmd_redeem))
    app.add_handler(CommandHandler("owner", cmd_owner))

    app.add_handler(MessageHandler(filters.StatusUpdate.ALL, on_chat_member_update))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text_input))

    logger.info("Starting %s (%s)...", BOT_USERNAME, BOT_LINK)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
