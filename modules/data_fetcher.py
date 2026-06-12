"""
多源数据聚合编排器

把所有 ``modules.sources.*`` 子模块的 ``fetch()`` 输出合并为统一的
NormalizedItem 列表。单一源失败不影响整体流程（容错）。

通过 ENABLED_SOURCES 环境变量可控制启用哪些数据源（逗号分隔）：
- 默认: twitter,hackernews,producthunt,github,reddit
- 例: ``ENABLED_SOURCES=twitter,hackernews`` 仅启用 Twitter + HN
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .sources import (
    github_trending,
    hackernews,
    hf_papers,
    official_blogs,
    producthunt,
    reddit,
    twitter,
)

logger = logging.getLogger(__name__)


SOURCE_REGISTRY: dict[str, Callable[[], list[dict]]] = {
    "twitter": twitter.fetch,
    "hackernews": hackernews.fetch,
    "producthunt": producthunt.fetch,
    "github": github_trending.fetch,
    "reddit": reddit.fetch,
    "official_blogs": official_blogs.fetch,
    "hf_papers": hf_papers.fetch,
}

DEFAULT_ENABLED = [
    "twitter", "hackernews", "producthunt", "github", "reddit",
    "official_blogs", "hf_papers",
]


def fetch_all() -> list[dict]:
    """聚合所有启用的数据源，返回 NormalizedItem 列表。"""
    enabled_raw = os.getenv("ENABLED_SOURCES", "").strip()
    enabled = (
        [s.strip().lower() for s in enabled_raw.split(",") if s.strip()]
        if enabled_raw
        else DEFAULT_ENABLED
    )

    logger.info("启用数据源: %s", ", ".join(enabled))
    valid: list[str] = []
    for name in enabled:
        if name in SOURCE_REGISTRY:
            valid.append(name)
        else:
            logger.warning("未知数据源 %s，跳过", name)

    all_items: list[dict] = []
    per_source_stats: dict[str, int] = {}

    # 各数据源相互独立，并行抓取；单源失败不影响整体
    with ThreadPoolExecutor(max_workers=max(1, len(valid))) as pool:
        futures = {name: pool.submit(_safe_fetch, name) for name in valid}
        for name in valid:
            items = futures[name].result()
            per_source_stats[name] = len(items)
            all_items.extend(items)

    all_items = _dedupe_items(all_items)
    logger.info(
        "多源聚合完成: 合计 %d 条 (%s)",
        len(all_items),
        ", ".join(f"{k}={v}" for k, v in per_source_stats.items()),
    )
    return all_items


def _safe_fetch(name: str) -> list[dict]:
    try:
        return SOURCE_REGISTRY[name]() or []
    except Exception as e:
        logger.exception("数据源 %s 抓取异常: %s", name, e)
        return []


def _dedupe_items(items: list[dict]) -> list[dict]:
    """批内去重：优先按 url，无 url 时按 source+item_id。"""
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        key = it.get("url") or f"{it.get('source', '')}:{it.get('item_id', '')}"
        if key in ("", ":"):
            out.append(it)  # 无法识别的条目不参与去重
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def fetch_tweets(list_id: str | None = None, count: int = 20) -> list[dict]:
    """Twitter-only 便捷入口；返回扁平字段（tweet_id / text / author_* / metrics 等）。

    多数情况下应使用 :func:`fetch_all`；本函数面向只关心 Twitter 的脚本。
    """
    if list_id is not None:
        os.environ["TWITTER_LIST_ID"] = list_id
    items = twitter.fetch(limit=count)
    return _to_flat_tweet_shape(items)


def _to_flat_tweet_shape(items: list[dict]) -> list[dict]:
    """把 NormalizedItem 摊平为 Twitter-only 的扁平字段。"""
    flat: list[dict] = []
    for it in items:
        metrics = it.get("metrics", {}) or {}
        flat.append({
            "tweet_id": it.get("item_id", ""),
            "text": it.get("text", ""),
            "author_name": it.get("author_name", ""),
            "author_handle": it.get("author_handle", ""),
            "url": it.get("url", ""),
            "like_count": metrics.get("like_count", 0),
            "retweet_count": metrics.get("retweet_count", 0),
            "reply_count": metrics.get("reply_count", 0),
            "created_at": it.get("created_at", ""),
            "quoted_text": it.get("quoted_text", ""),
            "quoted_author": it.get("quoted_author", ""),
        })
    return flat
