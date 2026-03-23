import os
import asyncpg
import logging
from telegram import Update, ChatMember
from telegram.ext import Application, CommandHandler, ChatMemberHandler, ContextTypes

# Enable logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Environment variables
BOT_TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
WEBHOOK_URL = os.getenv("RENDER_EXTERNAL_URL")  # Provided by Render
if not WEBHOOK_URL:
    WEBHOOK_URL = os.getenv("WEBHOOK_URL")      # Fallback

CHANNEL_ID = int(os.getenv("CHANNEL_ID"))       # Your channel ID (as integer)

db_pool = None


async def init_db():
    """Create the users table if it doesn't exist."""
    global db_pool
    db_pool = await asyncpg.create_pool(DATABASE_URL)
    async with db_pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                user_id BIGINT UNIQUE,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
    logger.info("Database initialized")


async def save_user(user_id, username, first_name, last_name):
    """Insert a new user (ignore duplicates)."""
    async with db_pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO users (user_id, username, first_name, last_name)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id) DO NOTHING
        """, user_id, username, first_name, last_name)


async def get_all_users():
    """Retrieve all stored users."""
    async with db_pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM users ORDER BY joined_at")
        return rows


async def clear_users():
    """Delete all users from the table."""
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM users")


# ---------- Handlers ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Bot is active. I will record new members joining the channel. "
        "Use /getusers to list them, /reset to clear the list."
    )


async def get_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = await get_all_users()
    if not rows:
        await update.message.reply_text("No users have joined yet.")
        return

    message = "Users who joined:\n"
    for row in rows:
        name = f"{row['first_name'] or ''} {row['last_name'] or ''}".strip()
        if row["username"]:
            name += f" (@{row['username']})"
        if not name:
            name = f"User ID: {row['user_id']}"
        message += f"- {name} (joined at {row['joined_at']})\n"
        if len(message) > 4000:
            await update.message.reply_text(message)
            message = ""

    if message:
        await update.message.reply_text(message)


async def reset_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await clear_users()
    await update.message.reply_text("User list cleared.")


async def chat_member_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_member_update = update.chat_member
    if not chat_member_update:
        return

    # Only track joins in our specific channel
    if chat_member_update.chat.id != CHANNEL_ID:
        return

    # When a user becomes a member (joined)
    if chat_member_update.new_chat_member.status == ChatMember.MEMBER:
        user = chat_member_update.new_chat_member.user
        await save_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
        )
        logger.info(f"Saved new user: {user.id} ({user.username})")


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Exception while handling an update:", exc_info=context.error)


# ---------- Main ----------
async def post_init(application: Application):
    """Initialize database after the application is set up."""
    await init_db()
    # Set the webhook (optional; run_webhook also sets it)
    await application.bot.set_webhook(f"{WEBHOOK_URL}/webhook")
    logger.info(f"Webhook set to {WEBHOOK_URL}/webhook")


def main():
    application = Application.builder().token(BOT_TOKEN).build()

    # Add handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("getusers", get_users))
    application.add_handler(CommandHandler("reset", reset_users))
    application.add_handler(ChatMemberHandler(chat_member_handler, ChatMemberHandler.CHAT_MEMBER))
    application.add_error_handler(error_handler)

    # Set post-init callback
    application.post_init = post_init

    # Run the webhook server
    application.run_webhook(
        listen="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
        url_path="/webhook",
        webhook_url=f"{WEBHOOK_URL}/webhook"
    )


if __name__ == "__main__":
    main()
