"""
官方博客数据源（RSS/Atom）

直接订阅一线 AI 公司的官方博客，拿第一手发布信息，不再依赖 HN / Twitter
转发（转发要过热度线，官方公告可能漏掉或晚到）。

源列表见 ``FEEDS``。Anthropic 没有官方 RSS，其动态依赖 HN / Twitter 覆盖。

环境变量：
- OFFICIAL_BLOG_LIMIT          每个源最多取多少条（默认 5）
- OFFICIAL_BLOG_MAX_AGE_HOURS  只保留多少小时内发布的文章（默认 48）
"""

from __future__ import annotations

import logging
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from .base import build_item

logger = logging.getLogger(__name__)

FEEDS = [
    {"name": "OpenAI", "url": "https://openai.com/news/rss.xml"},
    {"name": "Google DeepMind", "url": "https://deepmind.google/blog/rss.xml"},
    {"name": "Google AI", "url": "https://blog.google/technology/ai/rss/"},
    {"name": "Hugging Face", "url": "https://huggingface.co/blog/feed.xml"},
]

_session = requests.Session()
_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) ainewsbot/1.0",
})

# Atom 命名空间
_ATOM = "{http://www.w3.org/2005/Atom}"


def fetch(limit: int | None = None) -> list[dict]:
    """并行抓取所有官方博客源，返回 NormalizedItem 列表。"""
    per_feed = limit or int(os.getenv("OFFICIAL_BLOG_LIMIT", "5"))
    max_age_hours = int(os.getenv("OFFICIAL_BLOG_MAX_AGE_HOURS", "48"))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)

    items: list[dict] = []
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        results = pool.map(lambda f: _fetch_feed(f, per_feed, cutoff), FEEDS)
        for feed_items in results:
            items.extend(feed_items)

    logger.info("官方博客抓取完成: %d 条（%d 个源，%d 小时窗口）",
                len(items), len(FEEDS), max_age_hours)
    return items


def _fetch_feed(feed: dict, per_feed: int, cutoff: datetime) -> list[dict]:
    name, url = feed["name"], feed["url"]
    try:
        resp = _session.get(url, timeout=20)
        resp.raise_for_status()
        entries = _parse_feed(resp.content)
    except Exception as e:
        logger.warning("官方博客 %s 抓取失败: %s", name, e)
        return []

    items: list[dict] = []
    for entry in entries:
        published = entry.get("published")
        if published and published < cutoff:
            continue
        link = entry.get("link", "")
        if not link:
            continue
        items.append(build_item(
            source="official_blogs",
            item_id=link,
            title=entry.get("title", ""),
            text=entry.get("summary", ""),
            url=link,
            author_name=name,
            created_at=published.isoformat() if published else "",
            extra={"feed": name},
        ))
        if len(items) >= per_feed:
            break
    logger.info("官方博客 %s: %d 条在时间窗口内", name, len(items))
    return items


def _parse_feed(content: bytes) -> list[dict]:
    """解析 RSS 2.0 或 Atom，返回 [{title, link, summary, published}]，按原始顺序。"""
    root = ET.fromstring(content)
    entries: list[dict] = []

    if root.tag == "rss":  # RSS 2.0
        for item in root.iter("item"):
            entries.append({
                "title": _text(item.find("title")),
                "link": _text(item.find("link")),
                "summary": _strip_html(_text(item.find("description"))),
                "published": _parse_date(_text(item.find("pubDate"))),
            })
    elif root.tag == f"{_ATOM}feed":  # Atom
        for entry in root.iter(f"{_ATOM}entry"):
            link = ""
            for ln in entry.findall(f"{_ATOM}link"):
                if ln.get("rel") in (None, "alternate"):
                    link = ln.get("href", "")
                    break
            summary = _text(entry.find(f"{_ATOM}summary")) or _text(entry.find(f"{_ATOM}content"))
            published = _text(entry.find(f"{_ATOM}published")) or _text(entry.find(f"{_ATOM}updated"))
            entries.append({
                "title": _text(entry.find(f"{_ATOM}title")),
                "link": link,
                "summary": _strip_html(summary),
                "published": _parse_date(published),
            })
    return entries


def _text(node) -> str:
    return (node.text or "").strip() if node is not None else ""


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:800]


def _parse_date(raw: str) -> datetime | None:
    """兼容 RFC 822（RSS）和 ISO 8601（Atom）两种日期格式。"""
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
