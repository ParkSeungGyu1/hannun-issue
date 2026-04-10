from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from .models import SourceConfig


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SOURCES_PATH = BASE_DIR / "sources.example.json"
DEFAULT_DB_PATH = BASE_DIR / "news.db"


@lru_cache
def load_sources() -> list[SourceConfig]:
    source_path = Path(os.getenv("NEWS_SOURCES_PATH", DEFAULT_SOURCES_PATH))
    raw = json.loads(source_path.read_text(encoding="utf-8"))
    return [SourceConfig(**item) for item in raw if item.get("enabled", True)]


def get_database_path() -> Path:
    return Path(os.getenv("NEWS_DB_PATH", DEFAULT_DB_PATH))
