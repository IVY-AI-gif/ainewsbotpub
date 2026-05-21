"""
Product Hunt 数据源（官方 GraphQL API）

PH 官方 GraphQL：https://api.producthunt.com/v2/api/graphql
需在 https://www.producthunt.com/v2/oauth/applications 申请 Developer Token。

ENV：
- PRODUCTHUNT_TOKEN     可选，未配置则跳过该数据源（不报错）
- PH_FETCH_LIMIT        可选，每次取多少个产品（默认 15）
- PH_TOPIC              可选，筛选 topic slug（如 artificial-intelligence），多个逗号分隔
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

import requests

from .base import build_item

logger = logging.getLogger(__name__)

API_URL = "https://api.producthunt.com/v2/api/graphql"

QUERY = """
query DailyPosts($first: Int!, $topic: String) {
  posts(first: $first, order: VOTES, topic: $topic) {
    edges {
      node {
        id
        name
        tagline
        description
        url
        website
        votesCount
        commentsCount
        createdAt
        topics(first: 5) {
          edges { node { name slug } }
        }
        user { name username }
      }
    }
  }
}
"""


def fetch(limit: int | None = None) -> list[dict]:
    token = os.getenv("PRODUCTHUNT_TOKEN")
    if not token:
        logger.info("[producthunt] 未配置 PRODUCTHUNT_TOKEN，跳过该数据源")
        return []

    fetch_limit = int(limit or os.getenv("PH_FETCH_LIMIT", "15"))
    topic = os.getenv("PH_TOPIC", "").strip() or None

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    variables = {"first": fetch_limit, "topic": topic}

    try:
        logger.info("[producthunt] 获取每日热门产品 first=%d topic=%s", fetch_limit, topic)
        resp = requests.post(
            API_URL,
            json={"query": QUERY, "variables": variables},
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error("[producthunt] 请求失败: %s", e)
        return []

    if "errors" in data:
        logger.error("[producthunt] GraphQL 错误: %s", data["errors"])
        return []

    edges = data.get("data", {}).get("posts", {}).get("edges", [])
    items: list[dict] = []
    for edge in edges:
        node = edge.get("node", {})
        post_id = node.get("id", "")
        name = (node.get("name") or "").strip()
        tagline = (node.get("tagline") or "").strip()
        description = (node.get("description") or "").strip()
        ph_url = node.get("url") or ""
        website = node.get("website") or ""
        created_at = node.get("createdAt") or ""
        try:
            if created_at:
                created_at = (
                    datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                    .astimezone(timezone.utc)
                    .isoformat()
                )
        except ValueError:
            pass

        topics = [
            e.get("node", {}).get("name", "")
            for e in (node.get("topics", {}).get("edges", []) or [])
            if e.get("node", {}).get("name")
        ]
        user = node.get("user", {}) or {}

        title = f"{name} — {tagline}" if tagline else name
        text_parts = [tagline, description]
        text = "\n".join(p for p in text_parts if p)

        items.append(
            build_item(
                source="producthunt",
                item_id=post_id,
                title=title,
                text=text,
                url=ph_url,
                author_name=user.get("name", ""),
                author_handle=user.get("username", ""),
                created_at=created_at,
                metrics={
                    "votes": int(node.get("votesCount", 0) or 0),
                    "comments": int(node.get("commentsCount", 0) or 0),
                },
                extra={
                    "website": website,
                    "topics": topics,
                    "ph_post_url": ph_url,
                },
            )
        )

    logger.info("[producthunt] 命中 %d 条产品", len(items))
    return items
