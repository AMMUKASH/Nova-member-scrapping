import os
from dotenv import load_dotenv

load_dotenv()


def to_small_caps(text: str) -> str:
    mapping = {
        "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ", "f": "ꜰ",
        "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ", "k": "ᴋ", "l": "ʟ",
        "m": "ᴍ", "n": "ɴ", "o": "ᴏ", "p": "ᴘ", "q": "ǫ", "r": "ʀ",
        "s": "s", "t": "ᴛ", "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "x",
        "y": "ʏ", "z": "ᴢ",
    }
    return "".join(mapping.get(ch.lower(), ch) for ch in text)


BOT_TOKEN = os.getenv("BOT_TOKEN", "9241650883:AAFnYLtpjShGH7Bu0IbAkci4zP8oN8fhIqg")
BOT_USERNAME = os.getenv("BOT_USERNAME", "NovaSrpBot").lstrip("@")
BOT_LINK = os.getenv("BOT_LINK", f"https://t.me/{BOT_USERNAME}")

UPDATE_CHANNEL_URL = os.getenv("UPDATE_CHANNEL_URL", "https://t.me/NovaBot_Update")
UPDATE_CHANNEL_USERNAME = os.getenv("UPDATE_CHANNEL_USERNAME", "NovaBot_Update").lstrip("@")
SUPPORT_CHAT_URL = os.getenv("SUPPORT_CHAT_URL", "https://t.me/+C7gu3hgdX3ljNTZh")
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "@CoderNova")
OWNER_ID = int(os.getenv("OWNER_ID", "8724182918"))

LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "-1003941797782"))
START_IMG_URL = os.getenv("START_IMG_URL", "https://files.catbox.moe/yu0yhe.jpg")

# Telegram API credentials for Telethon userbot sessions
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")

# Safe default rate limits
DEFAULT_DAILY_LIMIT = int(os.getenv("DEFAULT_DAILY_LIMIT", "50"))
DEFAULT_MAX_ATTEMPTS = int(os.getenv("DEFAULT_MAX_ATTEMPTS", "120"))
MIN_DELAY_SEC = float(os.getenv("MIN_DELAY_SEC", "3.0"))
MAX_DELAY_SEC = float(os.getenv("MAX_DELAY_SEC", "5.0"))

# Local data directory (database-free JSON/session storage)
DATA_DIR = os.getenv("DATA_DIR", "data")
SESSIONS_DIR = os.path.join(DATA_DIR, "sessions")
STATE_FILE = os.path.join(DATA_DIR, "bot_state.json")
