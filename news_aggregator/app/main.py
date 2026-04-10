from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query

from .config import get_database_path, load_sources
from .pipeline import IngestionPipeline
from .storage import Storage


logging.basicConfig(level=logging.INFO)

storage = Storage(get_database_path())
sources = load_sources()
pipeline = IngestionPipeline(storage=storage, sources=sources)
stop_event = asyncio.Event()
scheduler_task: asyncio.Task | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global scheduler_task
    await pipeline.refresh_all()
    scheduler_task = asyncio.create_task(pipeline.run_scheduler(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if scheduler_task:
            await scheduler_task


app = FastAPI(
    title="News Aggregator MVP",
    description="Fast multi-source collector for Korean and international topics.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/")
async def root() -> dict:
    return {
        "message": "News Aggregator MVP",
        "sources": len(sources),
        "docs": "/docs",
    }


@app.get("/sources")
async def list_sources() -> list[dict]:
    return [
        {
            "id": item.id,
            "name": item.name,
            "kind": item.kind,
            "category": item.category,
            "country": item.country,
            "language": item.language,
            "priority": item.priority,
            "poll_seconds": item.poll_seconds,
        }
        for item in sources
    ]


@app.get("/articles")
async def list_articles(
    limit: int = Query(default=50, ge=1, le=200),
    category: str | None = None,
    country: str | None = None,
) -> dict:
    items = storage.list_articles(limit=limit, category=category, country=country)
    return {
        "items": items,
        "count": len(items),
        "filters": {"limit": limit, "category": category, "country": country},
    }


@app.get("/stats")
async def stats() -> dict:
    return storage.stats()


@app.post("/refresh")
async def refresh() -> dict:
    return await pipeline.refresh_all()
