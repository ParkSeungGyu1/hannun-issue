from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

import httpx

from .fetchers import Fetcher
from .models import ArticleRecord, SourceConfig
from .storage import Storage


logger = logging.getLogger(__name__)


class IngestionPipeline:
    def __init__(self, storage: Storage, sources: list[SourceConfig]) -> None:
        self.storage = storage
        self.sources = sources
        self.fetcher = Fetcher()
        self._lock = asyncio.Lock()

    async def refresh_all(self) -> dict:
        async with self._lock:
            async with httpx.AsyncClient() as client:
                tasks = [self._safe_fetch(client, source) for source in self.sources]
                results = await asyncio.gather(*tasks)
            merged = self._dedupe([article for batch in results for article in batch])
            inserted = self.storage.upsert_articles(merged)
            return {
                "sources": len(self.sources),
                "fetched_articles": sum(len(batch) for batch in results),
                "stored_articles": inserted,
                "unique_articles": len(merged),
            }

    async def run_scheduler(self, stop_event: asyncio.Event) -> None:
        next_due = defaultdict(lambda: 0.0)
        async with httpx.AsyncClient() as client:
            while not stop_event.is_set():
                now = asyncio.get_running_loop().time()
                due_sources = [source for source in self.sources if now >= next_due[source.id]]
                if due_sources:
                    batches = await asyncio.gather(*(self._safe_fetch(client, source) for source in due_sources))
                    merged = self._dedupe([article for batch in batches for article in batch])
                    self.storage.upsert_articles(merged)
                    for source in due_sources:
                        next_due[source.id] = now + max(15, source.poll_seconds)
                await asyncio.sleep(5)

    async def _safe_fetch(
        self,
        client: httpx.AsyncClient,
        source: SourceConfig,
    ) -> list[ArticleRecord]:
        try:
            return await self.fetcher.fetch_source(client, source)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Source fetch failed: %s (%s)", source.id, exc)
            return []

    @staticmethod
    def _dedupe(articles: list[ArticleRecord]) -> list[ArticleRecord]:
        best_by_url: dict[str, ArticleRecord] = {}
        best_story: dict[str, ArticleRecord] = {}
        for article in sorted(articles, key=lambda item: (item.priority, item.published_at), reverse=True):
            existing = best_by_url.get(article.url)
            if existing is None:
                best_by_url[article.url] = article
            story_existing = best_story.get(article.story_key)
            if story_existing is None or article.priority >= story_existing.priority:
                best_story[article.story_key] = article
        # Keep URL uniqueness, but boost top story variants first for downstream reads.
        ordered = {item.url: item for item in best_story.values()}
        ordered.update(best_by_url)
        return list(ordered.values())
