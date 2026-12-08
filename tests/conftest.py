"""Shared pytest setup: keep every test away from real data, logs and API keys."""
import os
import pytest

@pytest.fixture(scope="session")
def isolated_env(tmp_path_factory):
    root = tmp_path_factory.mktemp("jarvis")
    (root / "data").mkdir()
    (root / "logs").mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.endswith(("_API_KEY", "_TOKEN")) and k != "JARVIS_SECRET_KEY"}
    env.update({
        "JARVIS_TESTING": "1",
        "JARVIS_DATA_DIR": str(root / "data"),
        "JARVIS_LOG_DIR": str(root / "logs"),
        "JARVIS_SECRET_KEY": "test-secret-key-not-real-0123456789",
        # Point integrations at an unused port so nothing real is contacted
        "N8N_URL": "http://127.0.0.1:9",
        "QDRANT_URL": "http://127.0.0.1:9",
        "TTS_URL": "http://127.0.0.1:9",
        "LM_STUDIO_URL": "http://127.0.0.1:9",
    })
    return env
