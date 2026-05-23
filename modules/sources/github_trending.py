"""
GitHub Trending 数据源

GitHub 官方无 Trending API，本模块用 Search API 模拟：
- 查询过去 N 天内创建/更新、stars > 阈值、语言不限的仓库
- 默认偏好 AI / Agent / LLM 相关关键词，可通过 GH_QUERY 自定义
- 通过 description + topics 判断「是否已商业化」（heuristic）

ENV：
- GITHUB_TOKEN          可选，提升速率限制；未配置仍可用（速率较低）
- GH_QUERY              可选，Search 查询 q（默认偏好 AI 主题）
- GH_DAYS               可选，最近多少天创建（默认 14）
- GH_MIN_STARS          可选，最小 stars（默认 100）
- GH_FETCH_LIMIT        可选,最终输出数量（默认 15）
- GH_EXCLUDE_COMMERCIAL 可选，"1"/"true" 则排除已商业化仓库（默认 1）
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

import requests

from .base import build_item

logger = logging.getLogger(__name__)

SEARCH_URL = "https://api.github.com/search/repositories"

# 注意：GitHub Search API 不支持带括号的 OR 表达式 + 短语，因此默认查询
# 采用最简形式：一个 keyword 触发 + stars/created 过滤。可通过 GH_QUERY 覆盖。
DEFAULT_QUERY_TEMPLATE = (
    "{keyword} in:name,description,readme,topics "
    "stars:>{min_stars} created:>{since}"
)
DEFAULT_KEYWORDS = ["ai", "llm", "agent", "rag", "mcp"]

COMMERCIAL_HINTS = (
    "saas", "subscribe", "pricing", "enterprise", "commercial", "paid plan",
    "free plan", "starter plan", "pro plan", "team plan", "billing",
    ".com/pricing", ".io/pricing",
)


def fetch(limit: int | None = None) -> list[dict]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    days = int(os.getenv("GH_DAYS", "14"))
    min_stars = int(os.getenv("GH_MIN_STARS", "100"))
    fetch_limit = int(limit or os.getenv("GH_FETCH_LIMIT", "15"))
    exclude_commercial = os.getenv("GH_EXCLUDE_COMMERCIAL", "1").lower() in ("1", "true", "yes")

    since = (datetime.now(tz=timezone.utc) - timedelta(days=days)).date().isoformat()

    custom_q = os.getenv("GH_QUERY", "").strip()
    queries: list[str] = (
        [custom_q]
        if custom_q
        else [DEFAULT_QUERY_TEMPLATE.format(keyword=k, min_stars=min_stars, since=since) for k in DEFAULT_KEYWORDS]
    )

    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    seen_ids: set[str] = set()
    items: list[dict] = []
    per_query = max(1, fetch_limit)

    for q in queries:
        if len(items) >= fetch_limit:
            break
        params = {"q": q, "sort": "stars", "order": "desc", "per_page": per_query}
        try:
            logger.info("[github] 搜索 q=%r per_page=%d", q, per_query)
            resp = requests.get(SEARCH_URL, headers=headers, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as e:
            logger.warning("[github] 查询失败 q=%r: %s", q, e)
            continue

        for repo in data.get("items", []):
            if len(items) >= fetch_limit:
                break
            repo_id = str(repo.get("id", "") or repo.get("full_name", ""))
            if not repo_id or repo_id in seen_ids:
                continue
            seen_ids.add(repo_id)

            full_name = repo.get("full_name", "")
            description = (repo.get("description") or "").strip()
            homepage = (repo.get("homepage") or "").strip()
            topics = repo.get("topics", []) or []
            stars = int(repo.get("stargazers_count", 0) or 0)
            forks = int(repo.get("forks_count", 0) or 0)
            language = repo.get("language", "") or ""
            created_at = repo.get("created_at", "") or ""
            owner = (repo.get("owner") or {}).get("login", "")

            if exclude_commercial and _looks_commercial(description, homepage, topics):
                continue

            items.append(
                build_item(
                    source="github",
                    item_id=repo_id,
                    title=full_name,
                    text=description,
                    url=repo.get("html_url", ""),
                    author_name=owner,
                    author_handle=owner,
                    created_at=created_at,
                    metrics={"stars": stars, "forks": forks},
                    extra={
                        "language": language,
                        "topics": topics,
                        "homepage": homepage,
                        "looks_commercial": _looks_commercial(description, homepage, topics),
                    },
                )
            )

    logger.info(
        "[github] 命中 %d 条仓库（since=%s, min_stars=%d, exclude_commercial=%s, queries=%d）",
        len(items), since, min_stars, exclude_commercial, len(queries),
    )
    return items


def _looks_commercial(description: str, homepage: str, topics: list[str]) -> bool:
    """启发式判断仓库是否已商业化：含 SaaS / pricing / 商业化关键词 → True"""
    haystack = " ".join([description.lower(), homepage.lower(), " ".join(topics).lower()])
    return any(hint in haystack for hint in COMMERCIAL_HINTS)
