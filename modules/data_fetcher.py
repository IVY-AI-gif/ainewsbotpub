"""
数据获取模块
通过 RapidAPI twitter241 代理服务获取 Twitter List 推文
"""

import os
import logging
import requests

logger = logging.getLogger(__name__)

RAPIDAPI_HOST = "twitter241.p.rapidapi.com"
ENDPOINT = "/list-timeline"


def fetch_tweets(list_id: str = None, count: int = 20) -> list[dict]:
    """
    从 Twitter List 获取最新推文

    Args:
        list_id: Twitter List ID，默认从环境变量读取
        count: 最终返回的推文数量，默认 20

    Returns:
        标准化的推文列表，每条包含 text, author_name, author_handle, url 等
    """
    if list_id is None:
        list_id = os.getenv("TWITTER_LIST_ID")
    api_key = os.getenv("RAPIDAPI_KEY")

    if not api_key:
        raise ValueError("缺少 RAPIDAPI_KEY 环境变量")
    if not list_id:
        raise ValueError("缺少 TWITTER_LIST_ID 环境变量")

    url = f"https://{RAPIDAPI_HOST}{ENDPOINT}"
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": RAPIDAPI_HOST,
    }
    params = {"listId": list_id}

    logger.info("正在从 Twitter List %s 获取推文...", list_id)
    resp = requests.get(url, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    entries = (
        data.get("result", {})
        .get("timeline", {})
        .get("instructions", [{}])[0]
        .get("entries", [])
    )

    tweets = _parse_entries(entries, count)
    logger.info("成功获取 %d 条推文（原始 entries: %d）", len(tweets), len(entries))
    return tweets


def _parse_entries(entries: list, limit: int) -> list[dict]:
    """从 twitter241 的 entries 中提取推文，跳过转推和非推文条目"""
    results = []
    for entry in entries:
        if len(results) >= limit:
            break

        item_content = (
            entry.get("content", {}).get("itemContent", {})
        )
        tweet_result = item_content.get("tweet_results", {}).get("result", {})
        if not tweet_result or tweet_result.get("__typename") != "Tweet":
            continue

        legacy = tweet_result.get("legacy", {})

        # 跳过纯转推（RT），保留带评论的引用推文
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

        results.append({
            "tweet_id": tweet_id,
            "text": text.strip(),
            "author_name": user_legacy.get("name", ""),
            "author_handle": f"@{screen_name}" if screen_name else "",
            "url": f"https://x.com/{screen_name}/status/{tweet_id}" if tweet_id else "",
            "like_count": legacy.get("favorite_count", 0),
            "retweet_count": legacy.get("retweet_count", 0),
            "reply_count": legacy.get("reply_count", 0),
            "created_at": legacy.get("created_at", ""),
            "quoted_text": quoted_text,
            "quoted_author": quoted_author,
        })
    return results


def _extract_quoted(tweet_result: dict) -> tuple[str, str]:
    """提取引用推文（quote tweet）的内容和作者，无则返回空字符串"""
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
