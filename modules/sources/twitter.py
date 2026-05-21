"""
Twitter List 数据源（RapidAPI twitter241 代理）

输出统一的 NormalizedItem 格式。
环境变量：
- RAPIDAPI_KEY        必填，RapidAPI 上的 twitter241 服务 key
- TWITTER_LIST_ID     必填，要抓取的 Twitter List ID
"""

from __future__ import annotations

import logging
import os
from typing import Any

import requests

from .base import build_item

logger = logging.getLogger(__name__)

RAPIDAPI_HOST = "twitter241.p.rapidapi.com"
ENDPOINT = "/list-timeline"


def fetch(limit: int = 20) -> list[dict]:
    """
    从 Twitter List 抓取最新推文并归一化。

    Args:
        limit: 返回的推文数量上限

    Returns:
        NormalizedItem 列表；若环境变量缺失或网络失败则返回空列表
    """
    api_key = os.getenv("RAPIDAPI_KEY")
    list_id = os.getenv("TWITTER_LIST_ID")
    if not api_key or not list_id:
        logger.warning("[twitter] 缺少 RAPIDAPI_KEY 或 TWITTER_LIST_ID，跳过该数据源")
        return []

    url = f"https://{RAPIDAPI_HOST}{ENDPOINT}"
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": RAPIDAPI_HOST,
    }
    params = {"listId": list_id}

    try:
        logger.info("[twitter] 正在从 List %s 获取推文...", list_id)
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error("[twitter] 请求失败: %s", e)
        return []

    entries = (
        data.get("result", {})
        .get("timeline", {})
        .get("instructions", [{}])[0]
        .get("entries", [])
    )

    items = _parse_entries(entries, limit)
    logger.info("[twitter] 成功获取 %d 条推文（entries: %d）", len(items), len(entries))
    return items


def _parse_entries(entries: list, limit: int) -> list[dict]:
    """从 twitter241 的 entries 中提取推文，跳过纯转推。"""
    results: list[dict] = []
    for entry in entries:
        if len(results) >= limit:
            break

        item_content = entry.get("content", {}).get("itemContent", {})
        tweet_result = item_content.get("tweet_results", {}).get("result", {})
        if not tweet_result or tweet_result.get("__typename") != "Tweet":
            continue

        legacy = tweet_result.get("legacy", {})
        if "retweeted_status_result" in legacy:
            continue

        text = legacy.get("full_text", "")
        if not text:
            continue

        user_result = (
            tweet_result.get("core", {})
            .get("user_results", {})
            .get("result", {})
        )
        user_legacy = user_result.get("legacy", {})
        screen_name = user_legacy.get("screen_name", "")
        tweet_id = legacy.get("id_str", "")

        quoted_text, quoted_author = _extract_quoted(tweet_result)

        results.append(
            build_item(
                source="twitter",
                item_id=tweet_id,
                title=_first_line(text),
                text=text.strip(),
                url=f"https://x.com/{screen_name}/status/{tweet_id}" if tweet_id else "",
                author_name=user_legacy.get("name", ""),
                author_handle=f"@{screen_name}" if screen_name else "",
                created_at=legacy.get("created_at", ""),
                metrics={
                    "like_count": legacy.get("favorite_count", 0),
                    "retweet_count": legacy.get("retweet_count", 0),
                    "reply_count": legacy.get("reply_count", 0),
                },
                quoted_text=quoted_text,
                quoted_author=quoted_author,
            )
        )
    return results


def _extract_quoted(tweet_result: dict) -> tuple[str, str]:
    """提取引用推文（quote tweet）的内容和作者。"""
    quoted = tweet_result.get("quoted_status_result", {}).get("result", {})
    if not quoted or quoted.get("__typename") not in ("Tweet", "TweetWithVisibilityResults"):
        return "", ""

    if quoted.get("__typename") == "TweetWithVisibilityResults":
        quoted = quoted.get("tweet", {})

    q_legacy = quoted.get("legacy", {})
    q_text = q_legacy.get("full_text", "").strip()

    q_user = (
        quoted.get("core", {})
        .get("user_results", {})
        .get("result", {})
        .get("legacy", {})
    )
    q_name = q_user.get("name", "")
    q_handle = q_user.get("screen_name", "")
    q_author = f"{q_name} (@{q_handle})" if q_handle else q_name

    return q_text, q_author


def _first_line(text: str, max_len: int = 80) -> str:
    line = text.strip().split("\n", 1)[0]
    return line[:max_len]
