from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .models import ArticleRecord


SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    summary TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    category TEXT NOT NULL,
    country TEXT NOT NULL,
    language TEXT NOT NULL,
    priority INTEGER NOT NULL,
    story_key TEXT NOT NULL,
    metadata_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_category ON articles(category);
CREATE INDEX IF NOT EXISTS idx_articles_story_key ON articles(story_key);
"""


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def upsert_articles(self, articles: list[ArticleRecord]) -> int:
        if not articles:
            return 0
        rows = [
            (
                item.source_id,
                item.source_name,
                item.title,
                item.url,
                item.summary,
                item.published_at.isoformat(),
                item.fetched_at.isoformat(),
                item.category,
                item.country,
                item.language,
                item.priority,
                item.story_key,
                json.dumps(item.metadata, ensure_ascii=False),
            )
            for item in articles
        ]
        with self.connection() as conn:
            before = conn.total_changes
            conn.executemany(
                """
                INSERT INTO articles (
                    source_id, source_name, title, url, summary,
                    published_at, fetched_at, category, country,
                    language, priority, story_key, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    title = excluded.title,
                    summary = excluded.summary,
                    fetched_at = excluded.fetched_at,
                    priority = CASE
                        WHEN excluded.priority > priority THEN excluded.priority
                        ELSE priority
                    END,
                    metadata_json = excluded.metadata_json
                """,
                rows,
            )
            return conn.total_changes - before

    def list_articles(
        self,
        *,
        limit: int = 50,
        category: str | None = None,
        country: str | None = None,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if category:
            clauses.append("category = ?")
            params.append(category)
        if country:
            clauses.append("country = ?")
            params.append(country)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT *
                FROM articles
                {where_sql}
                ORDER BY priority DESC, published_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def stats(self) -> dict:
        with self.connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            by_category = conn.execute(
                "SELECT category, COUNT(*) AS count FROM articles GROUP BY category ORDER BY count DESC"
            ).fetchall()
            by_country = conn.execute(
                "SELECT country, COUNT(*) AS count FROM articles GROUP BY country ORDER BY count DESC"
            ).fetchall()
            latest_row = conn.execute(
                "SELECT MAX(fetched_at) FROM articles"
            ).fetchone()
        return {
            "total_articles": total,
            "categories": [dict(row) for row in by_category],
            "countries": [dict(row) for row in by_country],
            "last_fetched_at": latest_row[0],
        }
