"""
统一的 NormalizedItem schema

所有数据源模块抓取后必须输出符合此结构的 dict 列表，
便于下游 ai_processor / notion_writer 用统一接口处理。
"""

from __future__ import annotations

from typing import Any, TypedDict


class NormalizedItem(TypedDict, total=False):
    """跨平台统一条目结构"""

    source: str               # twitter | hackernews | producthunt | github | reddit
    source_label: str         # UI 展示用：Twitter/X、Hacker News、Product Hunt 等
    item_id: str              # 平台原生 ID，用于去重
    title: str                # 条目标题（推文取首段 / HN-PH 取原标题 / GH 取 repo 全名）
    text: str                 # 主体正文（描述 / 推文全文 / GH README 摘要 / Reddit selftext）
    url: str                  # 跳转链接
    author_name: str          # 作者展示名
    author_handle: str        # 作者 handle / 用户名
    created_at: str           # ISO-8601 字符串
    metrics: dict[str, Any]   # 平台特定指标 (score / votes / stars / likes 等)
    quoted_text: str          # 推文引用文本（仅 Twitter）
    quoted_author: str        # 推文引用作者（仅 Twitter）
    extra: dict[str, Any]     # 平台特定字段（如 GH 的 language / stars_delta 等）


SOURCE_LABELS = {
    "twitter": "Twitter/X",
    "hackernews": "Hacker News",
    "producthunt": "Product Hunt",
    "github": "GitHub Trending",
    "reddit": "Reddit",
    "official_blogs": "官方博客",
    "hf_papers": "HF Papers",
}


def build_item(
    source: str,
    item_id: str,
    title: str = "",
    text: str = "",
    url: str = "",
    author_name: str = "",
    author_handle: str = "",
    created_at: str = "",
    metrics: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    source_label: str | None = None,
    quoted_text: str = "",
    quoted_author: str = "",
) -> dict:
    """构造一个 NormalizedItem。可选字段无传值时填空，保证下游字段都可读。"""
    return {
        "source": source,
        "source_label": source_label or SOURCE_LABELS.get(source, source),
        "item_id": item_id,
        "title": title or "",
        "text": text or "",
        "url": url or "",
        "author_name": author_name or "",
        "author_handle": author_handle or "",
        "created_at": created_at or "",
        "metrics": metrics or {},
        "extra": extra or {},
        "quoted_text": quoted_text or "",
        "quoted_author": quoted_author or "",
    }


def format_metrics_inline(metrics: dict[str, Any]) -> str:
    """把 metrics 拼成单行字符串，喂给 LLM 时便于阅读。"""
    if not metrics:
        return ""
    parts: list[str] = []
    icon_map = {
        "score": "⬆️",
        "points": "⬆️",
        "votes": "👍",
        "upvotes": "👍",
        "comments": "💬",
        "stars": "⭐",
        "stars_delta": "📈",
        "like_count": "❤️",
        "retweet_count": "🔁",
        "reply_count": "💬",
    }
    for key, value in metrics.items():
        if value in (None, "", 0):
            continue
        prefix = icon_map.get(key, key)
        parts.append(f"{prefix}{value}")
    return " ".join(parts)
