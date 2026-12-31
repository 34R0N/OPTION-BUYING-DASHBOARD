"""Process configuration. Everything here comes from the environment, never from the browser."""
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
try:
    DATA_DIR.chmod(0o700)       # keys and trades: no other user of this computer can open the folder
except OSError:
    pass
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite+aiosqlite:///{DATA_DIR}/terminal.db"
REDIS_URL = os.getenv("REDIS_URL", "")
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
STATIC_DIR = Path(os.getenv("STATIC_DIR", str(Path(__file__).resolve().parents[2] / "frontend" / "out")))
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))
