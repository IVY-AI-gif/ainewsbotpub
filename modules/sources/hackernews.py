"""
Hacker News 数据源（Firebase API，免费、无需 Key）

策略：
1. /topstories.json 取首屏排行
2. 并行拉取 /item/{id}.json，过滤出近 48h、score>=阈值、且与 AI / Builder 相关的条目
3. 标题/正文中关键词匹配可放宽（默认全部进入，由 LLM 做最终筛选）

ENV：
- HN_MIN_SCORE         可选，最小分数阈值（默认 50）
- HN_MAX_ITEMS         可选，最多扫描多少条 topstories（默认 60）
- HN_FETCH_LIMIT       可选，最终输出条数上限（默认 15）
- HN_KEYWORDS          可选，逗号分隔，匹配标题中任一关键词则保留（默认空=全部）
"""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

from .base import build_item

logger = logging.getLogger(__name__)

API_BASE = "https://hacker-news.firebaseio.com/v0"
HN_ITEM_BASE = "https://news.ycombinator.com/item?id={}"


def fetch(limit: int | None = None) -> list[dict]:
    min_score = int(os.getenv("HN_MIN_SCORE", "50"))
    max_scan = int(os.getenv("HN_MAX_ITEMS", "60"))
    fetch_limit = int(limit or os.getenv("HN_FETCH_LIMIT", "15"))
    keywords_raw = os.getenv("HN_KEYWORDS", "").strip()
    keywords = [k.strip().lower() for k in keywords_raw.split(",") if k.strip()]

    try:
        logger.info("[hackernews] 获取 topstories（max_scan=%d, min_score=%d）", max_scan, min_score)
        resp = requests.get(f"{API_BASE}/topstories.json", timeout=15)
        resp.raise_for_status()
        ids = resp.json()[:max_scan]
    except requests.RequestException as e:
        logger.error("[hackernews] topstories 请求失败: %s", e)
        return []

    # 详情接口免费且无速率限制，并行拉取后按排行顺序过滤
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(_fetch_item, ids))

    items: list[dict] = []
    now_ts = time.time()
    for hn_id, item in zip(ids, fetched):
        if len(items) >= fetch_limit:
            break
        if not item:
            continue

        if item.get("type") != "story":
            continue
        score = int(item.get("score", 0) or 0)
        if score < min_score:
            continue
        time_ts = int(item.get("time", 0) or 0)
        if time_ts and now_ts - time_ts > 48 * 3600:
            continue
        title = (item.get("title") or "").strip()
        if not title:
            continue
        if keywords and not _matches_any(title.lower(), keywords):
            continue

        ext_url = item.get("url") or HN_ITEM_BASE.format(hn_id)
        author = item.get("by", "")
        created_at = (
            datetime.fromtimestamp(time_ts, tz=timezone.utc).isoformat()
            if time_ts
            else ""
        )

        items.append(
            build_item(
                source="hackernews",
                item_id=str(hn_id),
                title=title,
                text=(item.get("text") or "").strip(),
                url=ext_url,
                author_name=author,
                author_handle=author,
                created_at=created_at,
                metrics={
                    "score": score,
                    "comments": int(item.get("descendants", 0) or 0),
                },
                extra={
                    "hn_discussion": HN_ITEM_BASE.format(hn_id),
                    "is_show_hn": title.lower().startswith("show hn:"),
                    "is_ask_hn": title.lower().startswith("ask hn:"),
                },
            )
        )

    logger.info("[hackernews] 命中 %d 条（阈值 score>=%d）", len(items), min_score)
    return items


_session = requests.Session()


def _fetch_item(hn_id: int) -> dict | None:
    try:
        r = _session.get(f"{API_BASE}/item/{hn_id}.json", timeout=10)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        logger.debug("[hackernews] item %s 抓取失败: %s", hn_id, e)
        return None


def _matches_any(text: str, keywords: list[str]) -> bool:
    return any(k in text for k in keywords)
