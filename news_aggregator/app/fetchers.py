from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from .models import ArticleRecord, SourceConfig, utc_now


USER_AGENT = "PlaygroundNewsAggregator/0.1 (+https://localhost)"


def parse_datetime(value: str | None) -> datetime:
    if not value:
        return utc_now()
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return utc_now()


class Fetcher:
    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout

    async def fetch_source(
        self,
        client: httpx.AsyncClient,
        source: SourceConfig,
    ) -> list[ArticleRecord]:
        headers = {"User-Agent": USER_AGENT, **(source.headers or {})}
        response = await client.get(source.url, headers=headers, timeout=self.timeout, follow_redirects=True)
        response.raise_for_status()
        if source.kind == "rss":
            return self._parse_rss(source, response.text)
        if source.kind == "json":
            return self._parse_json(source, response.text)
        if source.kind == "html":
            return self._parse_html(source, response.text)
        raise ValueError(f"Unsupported source kind: {source.kind}")

    def _parse_rss(self, source: SourceConfig, payload: str) -> list[ArticleRecord]:
        root = ET.fromstring(payload)
        items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        fetched_at = utc_now()
        articles: list[ArticleRecord] = []
        for item in items[:50]:
            title = self._get_text(item, "title") or self._get_text(item, "{http://www.w3.org/2005/Atom}title")
            url = self._get_text(item, "link") or self._atom_link(item)
            if not title or not url:
                continue
            summary = (
                self._get_text(item, "description")
                or self._get_text(item, "summary")
                or self._get_text(item, "{http://www.w3.org/2005/Atom}summary")
                or ""
            )
            published_at = parse_datetime(
                self._get_text(item, "pubDate")
                or self._get_text(item, "published")
                or self._get_text(item, "{http://www.w3.org/2005/Atom}updated")
            )
            articles.append(
                ArticleRecord(
                    source_id=source.id,
                    source_name=source.name,
                    title=" ".join(title.split()),
                    url=url.strip(),
                    summary=BeautifulSoup(summary, "html.parser").get_text(" ", strip=True),
                    published_at=published_at,
                    fetched_at=fetched_at,
                    category=source.category,
                    country=source.country,
                    language=source.language,
                    priority=source.priority,
                    story_key=ArticleRecord.build_story_key(title, source.category),
                    metadata={"kind": source.kind},
                )
            )
        return articles

    def _parse_json(self, source: SourceConfig, payload: str) -> list[ArticleRecord]:
        data = json.loads(payload)
        items = data if isinstance(data, list) else data.get("items", [])
        fetched_at = utc_now()
        articles: list[ArticleRecord] = []
        for item in items[:50]:
            title = str(item.get("title", "")).strip()
            url = str(item.get("url", "")).strip()
            if not title or not url:
                continue
            summary = str(item.get("summary", "")).strip()
            published_at = parse_datetime(item.get("published_at"))
            articles.append(
                ArticleRecord(
                    source_id=source.id,
                    source_name=source.name,
                    title=title,
                    url=url,
                    summary=summary,
                    published_at=published_at,
                    fetched_at=fetched_at,
                    category=source.category,
                    country=source.country,
                    language=source.language,
                    priority=source.priority,
                    story_key=ArticleRecord.build_story_key(title, source.category),
                    metadata={"kind": source.kind},
                )
            )
        return articles

    def _parse_html(self, source: SourceConfig, payload: str) -> list[ArticleRecord]:
        selectors = source.selectors or {}
        item_selector = selectors.get("item", "article")
        title_selector = selectors.get("title", "h1, h2, h3, a")
        link_selector = selectors.get("link", "a")
        summary_selector = selectors.get("summary", "p")
        fetched_at = utc_now()
        soup = BeautifulSoup(payload, "html.parser")
        articles: list[ArticleRecord] = []
        for node in soup.select(item_selector)[:50]:
            title_node = node.select_one(title_selector)
            link_node = node.select_one(link_selector)
            if not title_node or not link_node:
                continue
            title = title_node.get_text(" ", strip=True)
            href = link_node.get("href")
            if not title or not href:
                continue
            summary_node = node.select_one(summary_selector)
            summary = summary_node.get_text(" ", strip=True) if summary_node else ""
            articles.append(
                ArticleRecord(
                    source_id=source.id,
                    source_name=source.name,
                    title=title,
                    url=urljoin(source.url, href),
                    summary=summary,
                    published_at=fetched_at,
                    fetched_at=fetched_at,
                    category=source.category,
                    country=source.country,
                    language=source.language,
                    priority=source.priority,
                    story_key=ArticleRecord.build_story_key(title, source.category),
                    metadata={"kind": source.kind},
                )
            )
        return articles

    @staticmethod
    def _get_text(node: ET.Element, tag: str) -> str | None:
        found = node.find(tag)
        return found.text.strip() if found is not None and found.text else None

    @staticmethod
    def _atom_link(node: ET.Element) -> str | None:
        for child in node.findall("{http://www.w3.org/2005/Atom}link"):
            href = child.attrib.get("href")
            if href:
                return href
        return None
