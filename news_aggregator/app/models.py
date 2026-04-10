from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha1
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class SourceConfig:
    id: str
    name: str
    url: str
    kind: str
    country: str
    language: str
    category: str
    priority: int = 5
    poll_seconds: int = 300
    enabled: bool = True
    selectors: dict[str, str] | None = None
    headers: dict[str, str] | None = None


@dataclass(slots=True)
class ArticleRecord:
    source_id: str
    source_name: str
    title: str
    url: str
    summary: str
    published_at: datetime
    fetched_at: datetime
    category: str
    country: str
    language: str
    priority: int
    story_key: str
    metadata: dict[str, Any]

    @classmethod
    def build_story_key(cls, title: str, category: str) -> str:
        normalized = " ".join(title.lower().split())
        return sha1(f"{category}:{normalized}".encode("utf-8")).hexdigest()
