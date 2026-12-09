"""Central settings. Change these numbers to tune the business rules."""
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

LEAD_TIME_DAYS = 3            # days between ordering and receiving stock
REVIEW_DAYS = 7               # how many days of demand one order should cover (after lead time)
SAFETY_Z = 1.65               # z-score for ~95% service level (safety stock)
NEAR_EXPIRY_DAYS = 60         # batches expiring within this many days raise an alert
MIN_TRANSFER_SHELF_DAYS = 21  # do not move a batch with less shelf life than this
TRANSIT_DAYS = 1              # assumed days to move stock between stores
COVER_TARGET_DAYS = 14        # a store is "short" if it has less than this many days of cover
FORECAST_HORIZON = 14         # days forecast ahead
SESSION_TTL_HOURS = int(os.getenv("PHARMAMESH_SESSION_TTL_HOURS", "24"))
RESET_TOKEN_TTL_MINUTES = int(os.getenv("PHARMAMESH_RESET_TOKEN_TTL_MINUTES", "30"))
EMAIL_VERIFY_TOKEN_TTL_MINUTES = int(os.getenv("PHARMAMESH_EMAIL_VERIFY_TOKEN_TTL_MINUTES", "30"))


def app_env() -> str:
    return os.getenv("PHARMAMESH_ENV", "development").strip().lower()


def is_production() -> bool:
    return app_env() == "production"


def data_dir() -> Path:
    custom = os.getenv("PHARMAMESH_DATA_DIR")
    return Path(custom) if custom else BACKEND_DIR / "data"


def frontend_url() -> str:
    return os.getenv("PHARMAMESH_FRONTEND_URL", "http://localhost:5173").rstrip("/")


def smtp_config() -> dict:
    return {
        "host": os.getenv("SMTP_HOST", "").strip(),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", "").strip(),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from_addr": os.getenv("SMTP_FROM", "noreply@pharmamesh.local").strip(),
        "use_tls": os.getenv("SMTP_USE_TLS", "true").strip().lower() not in ("0", "false", "no"),
    }


def model_cache_dir() -> Path:
    """Directory where trained ML model artifacts are persisted."""
    custom = os.getenv("PHARMAMESH_MODEL_DIR")
    return Path(custom) if custom else data_dir() / "model_cache"


def today() -> date:
    """Return today's date. Set PHARMAMESH_TODAY=YYYY-MM-DD to freeze time (used by tests)."""
    s = os.getenv("PHARMAMESH_TODAY")
    return date.fromisoformat(s) if s else date.today()
