from __future__ import annotations
import os, secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Tests set JARVIS_TESTING=1 so they never read real API keys from .env
if os.getenv("JARVIS_TESTING") != "1":
    load_dotenv(BASE_DIR / ".env")

class Config:
    base_dir = BASE_DIR
    # Overridable so tests use a temp folder instead of real data
    data_dir = Path(os.getenv("JARVIS_DATA_DIR", str(BASE_DIR / "database")))
    logs_dir = Path(os.getenv("JARVIS_LOG_DIR", str(BASE_DIR / "logs")))
    db_path = data_dir / "jarvis.db"

    host = os.getenv("JARVIS_HOST", "127.0.0.1")
    port = int(os.getenv("JARVIS_PORT", "3001"))
    secret_key = os.getenv("JARVIS_SECRET_KEY", secrets.token_hex(32))

    # AI
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    grok_api_key = os.getenv("GROK_API_KEY", "")
    lm_studio_url = os.getenv("LM_STUDIO_URL", "http://localhost:1234")
    # Model names are config, not code, so upgrading a model needs no code change
    anthropic_model = os.getenv("ANTHROPIC_MODEL") or "claude-sonnet-5-5"
    grok_model = os.getenv("GROK_MODEL") or "grok-3"
    local_model = os.getenv("LOCAL_MODEL") or "google/gemma-3-12b"

    # Services
    n8n_url = os.getenv("N8N_URL", "http://localhost:5678")
    n8n_api_key = os.getenv("N8N_API_KEY", "")
    qdrant_url = os.getenv("QDRANT_URL", "http://localhost:6333")
    qdrant_collection = os.getenv("QDRANT_COLLECTION", "jarvis")
    tts_url = os.getenv("TTS_URL", "http://localhost:5002")

    # Telegram
    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "")

    # Security
    require_approval = os.getenv("REQUIRE_APPROVAL_FOR_DESTRUCTIVE", "true").lower() == "true"

    @classmethod
    def ensure_dirs(cls):
        cls.logs_dir.mkdir(exist_ok=True)
        cls.db_path.parent.mkdir(exist_ok=True)

cfg = Config()
