from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    database_url: str
    gemini_api_key: str
    model_primary: str
    model_secondary: str
    data_dir: Path
    synthetic_dir: Path
    real_dir: Path


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql://poc:poc@127.0.0.1:5433/caching_poc"
        ),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        model_primary=os.environ.get("MODEL_PRIMARY", "gemini-2.5-flash-lite"),
        model_secondary=os.environ.get("MODEL_SECONDARY", "gemini-3-flash-lite"),
        data_dir=_ROOT / "data",
        synthetic_dir=_ROOT / "data" / "synthetic",
        real_dir=_ROOT / "data" / "real",
    )
