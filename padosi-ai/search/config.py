"""Env-driven settings for the Padosi search service."""
import os
from pathlib import Path
from datetime import timedelta, timezone

HERE = Path(__file__).resolve().parent


def _load_dotenv() -> None:
    """Tiny .env loader (no extra dependency). Existing env vars win."""
    f = HERE / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

SEED_DIR = Path(os.getenv("PADOSI_SEED_DIR", HERE.parent.parent / "padosi-seed-data" / "padosi_seed" / "seed"))
RAW_DIR = Path(os.getenv("PADOSI_RAW_DIR", SEED_DIR.parent / "raw_clean"))

# Qdrant: server URL (docker compose) or, if QDRANT_URL is empty and QDRANT_PATH set, embedded local mode.
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_PATH = os.getenv("QDRANT_PATH", "")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY") or None
if not QDRANT_API_KEY and os.getenv("QDRANT_API_KEY_FILE"):  # e.g. ../../hackathon_api_key.txt (Qdrant Cloud)
    _kf = Path(os.environ["QDRANT_API_KEY_FILE"])
    QDRANT_API_KEY = (_kf if _kf.is_absolute() else HERE / _kf).read_text(encoding="utf-8").strip() or None
COLLECTION = os.getenv("QDRANT_COLLECTION", "padosi_merchants")

# Embeddings: OpenAI-compatible /embeddings if EMBED_API_KEY is set, else local fastembed.
EMBED_BASE_URL = os.getenv("EMBED_BASE_URL", "https://api.openai.com/v1").rstrip("/")
EMBED_API_KEY = os.getenv("EMBED_API_KEY", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
LOCAL_EMBED_MODEL = os.getenv("LOCAL_EMBED_MODEL", "BAAI/bge-small-en-v1.5")

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # no DST; avoids tzdata dependency on Windows
WALK_M_PER_MIN = 75.0
# City-wide mode (default): every merchant in Mumbai is treated as a Padosi network partner, with busyness from
# category curves, partner pairs computed on the fly and a default category perk. 0 = only the seed's demo lanes.
CITYWIDE = os.getenv("PADOSI_CITYWIDE", "1").lower() not in ("0", "false", "no")
PORT = int(os.getenv("PORT", "8001"))
