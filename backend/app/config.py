"""Settings. Every secret comes from an environment variable."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing environment variable: {name}")
    return value


GEMINI_KEY = _required("GEMINI_FDE_TALENT_HUNT_KEY")
GEMINI_BASE_URL = _required("GEMINI_BASE_URL")
MCP_URL = _required("ALUMNX_MCP_URL")
DATABASE_URL = _required("DATABASE_URL")
APP_SECRET = _required("APP_SECRET")
ADMIN_PASSWORD = _required("ADMIN_PASSWORD")
DAILY_BUDGET_USD = float(os.environ.get("DAILY_BUDGET_USD") or 0.25)

CHAT_MODEL = "gemini-3.1-flash-lite"
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_SIZE = 768
