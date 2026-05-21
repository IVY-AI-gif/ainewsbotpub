"""
Reddit 数据源（公共 JSON endpoint，免 Key）

聚焦「独立开发者 / 创业者 / 用户痛点」相关 subreddit，
默认订阅：SideProject、IndieHackers、SaaS、Entrepreneur、startups、
ArtificialIntelligence、LocalLLaMA、ChatGPT、Bard、ProductManagement。

注意：
- Reddit 对 User-Agent 较敏感，必须自定义
- 公共 JSON 速率有限，建议串行抓取并加 sleep

ENV：
- REDDIT_SUBREDDITS         可选，逗号分隔，覆盖默认列表
- REDDIT_LISTING            可选，hot/top/new（默认 top）
- REDDIT_TIME               可选，hour/day/week/month（默认 day）
- REDDIT_PER_SUB            可选，每个 sub 取多少条（默认 5）
- REDDIT_MIN_SCORE          可选，最小 score（默认 20）
- REDDIT_FETCH_LIMIT        可选，总输出上限（默认 25）
- REDDIT_USER_AGENT         可选，自定义 UA（默认 ainewsbot/1.0）
- REDDIT_PAINPOINT_KEYWORDS 可选，匹配「抱怨/痛点」类标题的关键词（逗号分隔）
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone

import requests

from .base import build_item

logger = logging.getLogger(__name__)

DEFAULT_SUBREDDITS = [
    "SideProject",
    "IndieHackers",
    "SaaS",
    "Entrepreneur",
    "startups",
    "ArtificialIntelligence",
    "LocalLLaMA",
    "ChatGPT",
    "ProductManagement",
]

DEFAULT_PAINPOINT_KEYWORDS = [
    "i hate", "frustrated", "annoying", "wish there was", "pain", "struggle",
    "looking for", "any tool", "is there a", "anyone know", "how do you",
    "tired of", "alternative to", "replace",
]


def fetch(limit: int | None = None) -> list[dict]:
    subs_env = os.getenv("REDDIT_SUBREDDITS", "").strip()
    subs = [s.strip() for s in subs_env.split(",") if s.strip()] if subs_env else DEFAULT_SUBREDDITS
    listing = os.getenv("REDDIT_LISTING", "top").strip().lower()
    time_window = os.getenv("REDDIT_TIME", "day").strip().lower()
    per_sub = int(os.getenv("REDDIT_PER_SUB", "5"))
    min_score = int(os.getenv("REDDIT_MIN_SCORE", "20"))
    fetch_limit = int(limit or os.getenv("REDDIT_FETCH_LIMIT", "25"))
    ua = os.getenv("REDDIT_USER_AGENT", "ainewsbot/1.0 (by ainewsbot)")

    keywords_raw = os.getenv("REDDIT_PAINPOINT_KEYWORDS", "").strip()
    pain_keywords = (
        [k.strip().lower() for k in keywords_raw.split(",") if k.strip()]
        if keywords_raw
        else DEFAULT_PAINPOINT_KEYWORDS
    )

    items: list[dict] = []
    for sub in subs:
        if len(items) >= fetch_limit:
            break
        sub_items = _fetch_subreddit(sub, listing, time_window, per_sub, min_score, ua, pain_keywords)
        items.extend(sub_items)
        time.sleep(1.0)

    items = items[:fetch_limit]
    logger.info("[reddit] 总命中 %d 条（%d 个 subreddit）", len(items), len(subs))
    return items


def _fetch_subreddit(
    sub: str,
    listing: str,
    time_window: str,
    per_sub: int,
    min_score: int,
    user_agent: str,
    pain_keywords: list[str],
) -> list[dict]:
    url = f"https://www.reddit.com/r/{sub}/{listing}.json"
    params: dict = {"limit": per_sub * 2}
    if listing == "top":
        params["t"] = time_window

    headers = {"User-Agent": user_agent}

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=20)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.warning("[reddit] r/%s 请求失败: %s", sub, e)
        return []

    children = data.get("data", {}).get("children", [])
    results: list[dict] = []
    for child in children:
        if len(results) >= per_sub:
            break
        post = child.get("data", {}) or {}
        if post.get("stickied") or post.get("over_18"):
            continue
        score = int(post.get("score", 0) or 0)
        if score < min_score:
            continue

        title = (post.get("title") or "").strip()
        selftext = (post.get("selftext") or "").strip()
        if not title:
            continue

        permalink = post.get("permalink") or ""
        full_url = f"https://www.reddit.com{permalink}" if permalink else (post.get("url") or "")
        created_utc = post.get("created_utc")
        created_at = (
            datetime.fromtimestamp(float(created_utc), tz=timezone.utc).isoformat()
            if created_utc
            else ""
        )
        author = post.get("author", "")

        is_pain = _looks_like_painpoint(title, pain_keywords)

        results.append(
            build_item(
                source="reddit",
                source_label=f"Reddit r/{sub}",
                item_id=post.get("id", "") or permalink,
                title=title,
                text=selftext,
                url=full_url,
                author_name=author,
                author_handle=author,
                created_at=created_at,
                metrics={
                    "score": score,
                    "comments": int(post.get("num_comments", 0) or 0),
                    "upvote_ratio": float(post.get("upvote_ratio", 0) or 0),
                },
                extra={
                    "subreddit": sub,
                    "is_painpoint": is_pain,
                    "link_flair": post.get("link_flair_text") or "",
                    "external_url": post.get("url") or "",
                },
            )
        )

    logger.info("[reddit] r/%s 命中 %d 条", sub, len(results))
    return results


def _looks_like_painpoint(title: str, keywords: list[str]) -> bool:
    t = title.lower()
    return any(k in t for k in keywords)
