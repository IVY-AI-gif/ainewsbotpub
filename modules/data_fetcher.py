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
from typing import Callable

from .sources import twitter, hackernews, producthunt, github_trending, reddit

logger = logging.getLogger(__name__)


SOURCE_REGISTRY: dict[str, Callable[[], list[dict]]] = {
    "twitter": twitter.fetch,
    "hackernews": hackernews.fetch,
    "producthunt": producthunt.fetch,
    "github": github_trending.fetch,
    "reddit": reddit.fetch,
}

DEFAULT_ENABLED = ["twitter", "hackernews", "producthunt", "github", "reddit"]


def fetch_all() -> list[dict]:
    """聚合所有启用的数据源，返回 NormalizedItem 列表。"""
    enabled_raw = os.getenv("ENABLED_SOURCES", "").strip()
    enabled = (
        [s.strip().lower() for s in enabled_raw.split(",") if s.strip()]
        if enabled_raw
        else DEFAULT_ENABLED
    )

    logger.info("启用数据源: %s", ", ".join(enabled))
    all_items: list[dict] = []
    per_source_stats: dict[str, int] = {}

    for name in enabled:
        fetch_fn = SOURCE_REGISTRY.get(name)
        if not fetch_fn:
            logger.warning("未知数据源 %s，跳过", name)
            continue
        try:
            items = fetch_fn() or []
        except Exception as e:
            logger.exception("数据源 %s 抓取异常: %s", name, e)
            items = []
        per_source_stats[name] = len(items)
        all_items.extend(items)

    logger.info(
        "多源聚合完成: 合计 %d 条 (%s)",
        len(all_items),
        ", ".join(f"{k}={v}" for k, v in per_source_stats.items()),
    )
    return all_items


def fetch_tweets(list_id: str | None = None, count: int = 20) -> list[dict]:
    """向后兼容旧入口。仅返回 Twitter 数据源的归一化条目。

    保留旧脚本/外部调用方对 ``fetch_tweets`` 的依赖；新代码请用 ``fetch_all()``。
    """
    if list_id is not None:
        os.environ["TWITTER_LIST_ID"] = list_id
    items = twitter.fetch(limit=count)
    items = _to_legacy_tweet_shape(items)
    return items


def _to_legacy_tweet_shape(items: list[dict]) -> list[dict]:
    """将 NormalizedItem 还原成旧版字段，保持 ai_processor 旧接口兼容。"""
    legacy: list[dict] = []
    for it in items:
        metrics = it.get("metrics", {}) or {}
        legacy.append({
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
    return legacy
