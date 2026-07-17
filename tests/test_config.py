# tests/test_config.py
import os
from poc_common.config import get_settings

def test_defaults(monkeypatch):
    for k in ["DATABASE_URL", "GEMINI_API_KEY", "MODEL_PRIMARY", "MODEL_SECONDARY"]:
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert s.model_primary == "gemini-2.5-flash-lite"
    assert s.database_url.startswith("postgresql://")
    assert s.synthetic_dir.name == "synthetic"

def test_env_override(monkeypatch):
    monkeypatch.setenv("MODEL_PRIMARY", "custom-model")
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    s = get_settings()
    assert s.model_primary == "custom-model"
    assert s.database_url == "postgresql://x/y"
