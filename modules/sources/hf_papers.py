"""
Hugging Face Daily Papers 数据源

直接抓 arXiv 每天几百篇噪音太大；HF Daily Papers 是社区投票筛过的一层，
自带 upvotes 信号，免 Key。适合每周从中挑 1 篇做「人话解读」类深度内容。

环境变量：
- HF_PAPERS_LIMIT         最多取多少篇（默认 10）
- HF_PAPERS_MIN_UPVOTES   最低社区投票数（默认 5，过滤刚提交无信号的论文）
"""

from __future__ import annotations

import logging
import os

import requests

from .base import build_item

logger = logging.getLogger(__name__)

API_URL = "https://huggingface.co/api/daily_papers"


def fetch(limit: int | None = None) -> list[dict]:
    """抓取 HF Daily Papers，返回 NormalizedItem 列表。"""
    max_items = limit or int(os.getenv("HF_PAPERS_LIMIT", "10"))
    min_upvotes = int(os.getenv("HF_PAPERS_MIN_UPVOTES", "5"))

    try:
        resp = requests.get(API_URL, params={"limit": 50}, timeout=20)
        resp.raise_for_status()
        raw = resp.json()
    except Exception as e:
        logger.warning("HF Daily Papers 抓取失败: %s", e)
        return []

    items: list[dict] = []
    for entry in raw:
        paper = entry.get("paper") or {}
        paper_id = paper.get("id", "")
        title = (paper.get("title") or "").replace("\n", " ").strip()
        if not paper_id or not title:
            continue
        upvotes = paper.get("upvotes") or 0
        if upvotes < min_upvotes:
            continue

        authors = [a.get("name", "") for a in (paper.get("authors") or []) if a.get("name")]
        author_str = authors[0] + (" 等" if len(authors) > 1 else "") if authors else ""

        summary = (paper.get("summary") or "").replace("\n", " ").strip()
        items.append(build_item(
            source="hf_papers",
            item_id=paper_id,
            title=title,
            text=summary[:1000],
            url=f"https://huggingface.co/papers/{paper_id}",
            author_name=author_str,
            created_at=entry.get("publishedAt", ""),
            metrics={"upvotes": upvotes},
            extra={"arxiv_id": paper_id},
        ))
        if len(items) >= max_items:
            break

    logger.info("HF Daily Papers 抓取完成: %d 篇（≥%d 票）", len(items), min_upvotes)
    return items
