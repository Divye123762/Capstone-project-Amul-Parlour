"""Part A — Application configuration loaded from environment variables."""
import os
from dotenv import load_dotenv

load_dotenv()

JWT_SECRET = os.environ.get("JWT_SECRET", "").strip()
if not JWT_SECRET:
    raise RuntimeError(
        "JWT_SECRET is not set. Set JWT_SECRET in your environment or .env file before starting the application."
    )

DATABASE_URL = os.environ.get("DATABASE_URL") or "sqlite:///./desk.db"
TOKEN_MINUTES = int(os.environ.get("TOKEN_MINUTES") or "30")
LLM_MODE = os.environ.get("LLM_MODE") or "mock"
UPLOAD_DIR = os.environ.get("UPLOAD_DIR") or "uploads"
NOTIFY_LOG = os.environ.get("NOTIFY_LOG") or "notifications.log"
