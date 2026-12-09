"""Groq-powered local settings for deckgen (no Azure credentials required)."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_WORK_DIR = Path(tempfile.gettempdir()) / "doc-studio-deckgen" / "work"


def _optional_env(name: str, default: str) -> str:
    return os.environ.get(name) or default


def _bool(name: str, default: str) -> bool:
    return _optional_env(name, default).strip().lower() in {"1", "true", "yes", "y"}


@dataclass(frozen=True)
class Settings:
    groq_api_key: str = _optional_env("GROQ_API_KEY", "")
    groq_model: str = _optional_env("GROQ_DECK_MODEL", _optional_env("GROQ_MODEL", "openai/gpt-oss-120b"))
    reasoning_effort: str = _optional_env("GROQ_REASONING_EFFORT", "low")

    analyst_passes: int = int(_optional_env("ANALYST_PASSES", "1"))
    qa_enabled: bool = _bool("QA_ENABLED", "false")
    render_width_px: int = int(_optional_env("RENDER_WIDTH_PX", "1600"))
    work_dir: Path = Path(_optional_env("WORK_DIR", str(_DEFAULT_WORK_DIR)))
    log_level: str = _optional_env("LOG_LEVEL", "INFO")
    use_template_images: bool = _bool("USE_TEMPLATE_IMAGES", "false")


settings = Settings()
