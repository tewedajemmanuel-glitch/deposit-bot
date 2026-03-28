import logging
import sqlite3
from telegram import Update, ForwardOrigin
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    filters,
    ContextTypes,
)
import os

BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))  # Your Telegram user ID

WAITING_FOR_NAME = 1

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)


# ── Database ────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect("bot_data.db")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS brokers (
                user_id INTEGER PRIMARY KEY,
                name    TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS assignments (
                broker_name TEXT PRIMARY KEY,
                group_id    INTEGER NOT NULL
            )
        """)
    logger.info("Database ready.")


def get_broker_name(user_id: int) -> str | None:
    with get_db() as conn:
        row = conn.execute("SELECT name FROM brokers WHERE user_id=?", (user_id,)).fetchone()
    return row["name"] if row else None


def set_broker_name(user_id: int, name: str):
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO brokers (user_id, name) VALUES (?,?)",
            (user_id, name),
        )


def get_group_for_broker(name: str) -> int | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT group_id FROM assignments WHERE broker_name=?", (name,)
        ).fetchone()
    return row["group_id"] if row else None


def set_assignment(broker_name: str, group_id: int):
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO assignments (broker_name, group_id) VALUES (?,?)",
            (broker_name, group_id),
        )


def delete_assignment(broker_name: str):
    with get_db() as conn:
        conn.execute("DELETE FROM assignments WHERE broker_name=?", (broker_name,))


def list_assignments() -> list:
    with get_db() as conn:
        return conn.execute("SELECT broker_name, group_id FROM assignments").fetchall()


def list_brokers() -> list:
    with get_db() as conn:
        return conn.execute("SELECT user_id, name FROM brokers").fetchall()


def admin_set_name(user_id: int, new_name: str):
    with get_db() as conn:
        conn.execute("UPDATE brokers SET name=? WHERE user_id=?", (new_name, user_id))


# ── Registration flow ────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    name = get_broker_name(user_id)

    if name:
        await update.message.reply_text(
            f"✅ Welcome back, *{name}*!\n\nJust send me anything (image, text, document…) and I'll forward it to your group.",
            parse_mode="Markdown",
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "👋 Welcome! Before you can use this bot, please enter your *full name*.\n\n"
        "This will be used to identify your submissions and *cannot be changed later* without admin approval.",
        parse_mode="Markdown",
    )
    return WAITING_FOR_NAME


async def receive_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()

    if len(name) < 2:
        await update.message.reply_text("❌ Name is too short. Please enter your full name:")
        return WAITING_FOR_NAME

    set_broker_name(update.effective_user.id, name)
    await update.message.reply_text(
        f"✅ Thanks, *{name}*! You're all set.\n\nNow just send me any deposit image or message and I'll route it to the right group.",
        parse_mode="Markdown",
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Registration cancelled.")
    return ConversationHandler.END


# ── Message forwarding ───────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    msg = update.message

    # Ignore messages from groups (only process DMs to the bot)
    if update.effective_chat.type != "private":
        return

    name = get_broker_name(user_id)
    if not name:
        await msg.reply_text(
            "⚠️ You haven't registered yet. Please type /start to register your name first."
        )
        return

    group_id = get_group_for_broker(name)
    if not group_id:
        await msg.reply_text(
            f"⚠️ Your name (*{name}*) hasn't been assigned to a group yet. Please ask the admin to assign you.",
            parse_mode="Markdown",
        )
        return

    label = f"📨 *From: {name}*"

    try:
        if msg.photo:
            await context.bot.send_photo(
                chat_id=group_id,
                photo=msg.photo[-1].file_id,
                caption=f"{label}\n{msg.caption or ''}".strip(),
                parse_mode="Markdown",
            )
        elif msg.document:
            await context.bot.send_document(
                chat_id=group_id,
                document=msg.document.file_id,
                caption=f"{label}\n{msg.caption or ''}".strip(),
                parse_mode="Markdown",
            )
        elif msg.video:
            await context.bot.send_video(
                chat_id=group_id,
                video=msg.video.file_id,
                caption=f"{label}\n{msg.caption or ''}".strip(),
                parse_mode="Markdown",
            )
        elif msg.voice:
            await context.bot.send_voice(
                chat_id=group_id,
                voice=msg.voice.file_id,
                caption=label,
                parse_mode="Markdown",
            )
        elif msg.audio:
            await context.bot.send_audio(
                chat_id=group_id,
                audio=msg.audio.file_id,
                caption=f"{label}\n{msg.caption or ''}".strip(),
                parse_mode="Markdown",
            )
        elif msg.sticker:
            await context.bot.send_message(chat_id=group_id, text=label, parse_mode="Markdown")
            await context.bot.send_sticker(chat_id=group_id, sticker=msg.sticker.file_id)
        elif msg.text:
            await context.bot.send_message(
                chat_id=group_id,
                text=f"{label}\n\n{msg.text}",
                parse_mode="Markdown",
            )
        else:
            await msg.reply_text("⚠️ Sorry, I can't forward this type of message.")
            return

        await msg.reply_text("✅ Forwarded successfully!")

    except Exception as e:
        logger.error(f"Failed to forward message: {e}")
        await msg.reply_text(
            "❌ Failed to forward your message. The admin may need to add the bot to the group first."
        )


# ── Admin commands ───────────────────────────────────────────────────────────

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


async def admin_assign(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Usage (in any group): /assign BrokerName   — assigns current group to that broker"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return

    if not context.args:
        await update.message.reply_text("Usage: /assign <BrokerName>")
        return

    broker_name = " ".join(context.args)
    group_id = update.effective_chat.id
    set_assignment(broker_name, group_id)
    await update.message.reply_text(
        f"✅ Group *{update.effective_chat.title}* assigned to broker: *{broker_name}*",
        parse_mode="Markdown",
    )


async def admin_unassign(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Usage: /unassign BrokerName"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return

    if not context.args:
        await update.message.reply_text("Usage: /unassign <BrokerName>")
        return

    broker_name = " ".join(context.args)
    delete_assignment(broker_name)
    await update.message.reply_text(f"✅ Assignment for *{broker_name}* removed.", parse_mode="Markdown")


async def admin_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List all assignments"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return

    rows = list_assignments()
    if not rows:
        await update.message.reply_text("No assignments yet.")
        return

    lines = [f"• *{r['broker_name']}* → group ID `{r['group_id']}`" for r in rows]
    await update.message.reply_text("📋 *Assignments:*\n" + "\n".join(lines), parse_mode="Markdown")


async def admin_brokers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List all registered brokers"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return

    rows = list_brokers()
    if not rows:
        await update.message.reply_text("No brokers registered yet.")
        return

    lines = [f"• *{r['name']}* (ID: `{r['user_id']}`)" for r in rows]
    await update.message.reply_text("👥 *Registered brokers:*\n" + "\n".join(lines), parse_mode="Markdown")


async def admin_rename(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Usage: /rename <user_id> <NewName>"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return

    if len(context.args) < 2:
        await update.message.reply_text("Usage: /rename <user_id> <NewName>")
        return

    try:
        uid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ user_id must be a number.")
        return

    new_name = " ".join(context.args[1:])
    admin_set_name(uid, new_name)
    await update.message.reply_text(f"✅ User `{uid}` renamed to *{new_name}*.", parse_mode="Markdown")


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    # Registration conversation
    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={WAITING_FOR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_name)]},
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    app.add_handler(conv)

    # Admin commands (work in groups and DMs)
    app.add_handler(CommandHandler("assign", admin_assign))
    app.add_handler(CommandHandler("unassign", admin_unassign))
    app.add_handler(CommandHandler("list", admin_list))
    app.add_handler(CommandHandler("brokers", admin_brokers))
    app.add_handler(CommandHandler("rename", admin_rename))

    # Catch-all message handler (DMs only)
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))

    logger.info("Bot started.")
    app.run_polling()


if __name__ == "__main__":
    main()
