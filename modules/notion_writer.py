"""
Notion 写入模块

两步流水线对应的三个核心操作：

1. ``save_briefs_to_notion()`` — Step 1 结果写入：每条素材创建一个 Notion 页面（属性 only，不写 body blocks）
2. ``fetch_selected_items()`` — 读取用户标记为「选中待解读」的条目，供 Step 2 深度处理
3. ``update_with_deep_content()`` — Step 2 结果回写：更新已有页面的属性 + 追加 body blocks

兼容旧流程的 ``save_to_notion()`` 保留，供 ``--legacy`` 模式使用。

字段同步：脚本启动时调用 ``ensure_auto_properties()`` 自动确保所有需要的属性存在。
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from notion_client import Client

from modules.ai_processor import (
    SELECTION_SIGNALS,
    TARGET_AUDIENCES,
    TECH_DIRECTIONS,
    VIDEO_FORMATS,
)

logger = logging.getLogger(__name__)

# ─────────────────────────── 内容阶段 ───────────────────────────

STAGE_TOPIC = "今日选题"
STAGE_INBOX = "素材"
STAGE_SELECTED = "选中待解读"
STAGE_DONE = "解读完成"

CONTENT_STAGES = [STAGE_TOPIC, STAGE_INBOX, STAGE_SELECTED, STAGE_DONE]


def _select_options(values: list[str]) -> list[dict]:
    """构造 select options 列表。不指定 color，由 Notion 自动分配/保留。"""
    return [{"name": name} for name in values]


AUTO_PROPERTIES: dict[str, dict] = {
    # 两步流水线新增字段
    "一句话摘要": {"rich_text": {}},
    "角度提示": {"rich_text": {}},
    "我的角度": {"rich_text": {}},
    "关联条目": {"rich_text": {}},
    "内容阶段": {"select": {"options": _select_options(CONTENT_STAGES)}},

    # 视频元数据
    "适合视频": {"select": {"options": [{"name": "是"}, {"name": "否"}]}},
    "视频形式": {"select": {"options": _select_options(VIDEO_FORMATS)}},
    "视频开场钩子": {"rich_text": {}},

    # 引用推文
    "引用原文": {"rich_text": {}},
    "引用作者": {"rich_text": {}},

    # 评分元信息
    "入选分数": {"number": {"format": "number"}},
    "入选信号": {"multi_select": {"options": _select_options(SELECTION_SIGNALS)}},
    "技术方向": {"multi_select": {"options": _select_options(TECH_DIRECTIONS)}},

    # 解读字段
    "推荐理由": {"rich_text": {}},
    "反差角度": {"rich_text": {}},
    "适合人群": {"select": {"options": _select_options(TARGET_AUDIENCES)}},
    "独立开发者解读": {"rich_text": {}},
    "互动指标": {"rich_text": {}},
}


def ensure_auto_properties() -> bool:
    """确保 Notion 数据库包含本脚本会写入的所有自动字段。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        return False
    try:
        notion = Client(auth=api_key)
        notion.databases.update(database_id=database_id, properties=AUTO_PROPERTIES)
        logger.info("已添加/确认自动字段：%s", "、".join(AUTO_PROPERTIES.keys()))
        return True
    except Exception as e:
        logger.warning("自动字段同步失败（可能部分已存在）: %s", e)
        return False


# ═══════════════════════════════════════════════════════════════
# Step 1: 素材简报写入
# ═══════════════════════════════════════════════════════════════

def save_briefs_to_notion(briefs: list[dict]) -> list[dict]:
    """将素材简报逐条写入 Notion，内容阶段标记为「素材」。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key:
        raise ValueError("缺少 NOTION_API_KEY 环境变量")
    if not database_id:
        raise ValueError("缺少 NOTION_DATABASE_ID 环境变量")

    notion = Client(auth=api_key)
    ensure_auto_properties()
    results: list[dict] = []

    for item in briefs:
        try:
            page = _create_brief_page(notion, database_id, item)
            logger.info("📋 素材入库: %s (page_id: %s)", item.get("title", "?"), page["id"])
            results.append({"success": True, "page_id": page["id"], "title": item.get("title", "")})
        except Exception as e:
            logger.error("❌ 素材入库失败: %s — %s", item.get("title", "?"), e)
            results.append({
                "success": False, "page_id": None,
                "title": item.get("title", ""), "error": str(e),
            })

    success = sum(1 for r in results if r["success"])
    logger.info("素材简报写入完成: %d/%d 成功", success, len(results))
    return results


def _create_brief_page(notion: Client, database_id: str, item: dict) -> dict:
    """创建素材简报页面（只写属性，不写 body blocks）。"""
    title = item.get("title", "") or "（无标题）"
    source_label = item.get("source_label") or "Twitter/X"
    target_audience = item.get("target_audience", "") or ""
    metrics_str = _format_metrics(item.get("metrics", {}) or {})

    props: dict[str, Any] = {
        "爆款标题": {"title": [{"text": {"content": _truncate(title, 100)}}]},
        "一句话摘要": {
            "rich_text": [{"text": {"content": _truncate(item.get("one_line_summary", ""), 2000)}}],
        },
        "角度提示": {
            "rich_text": [{"text": {"content": _truncate(item.get("angle_hints", ""), 2000)}}],
        },
        "推荐理由": {
            "rich_text": [{"text": {"content": _truncate(item.get("recommendation_reason", ""), 2000)}}],
        },
        "原文内容": {
            "rich_text": [{"text": {"content": _truncate(item.get("original_text", ""), 2000)}}],
        },
        "原文链接": {"url": item.get("original_url") or None},
        "原文作者/账号": {
            "rich_text": [{"text": {"content": _truncate(item.get("original_author", ""), 2000)}}],
        },
        "关键词/Tags": {
            "multi_select": [{"name": _safe_tag(t)} for t in (item.get("tags") or [])[:8] if t],
        },
        "数据来源平台": {"select": {"name": source_label}},
        "互动指标": {
            "rich_text": [{"text": {"content": _truncate(metrics_str, 2000)}}],
        },
        "采集日期": {
            "date": {
                "start": datetime.now(timezone(timedelta(hours=8)))
                .strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            },
        },
        "内容阶段": {"select": {"name": STAGE_INBOX}},
    }

    if target_audience in TARGET_AUDIENCES:
        props["适合人群"] = {"select": {"name": target_audience}}

    selection_score = item.get("selection_score")
    if isinstance(selection_score, (int, float)):
        props["入选分数"] = {"number": float(selection_score)}

    selection_signals = [s for s in (item.get("selection_signals") or []) if s in SELECTION_SIGNALS]
    if selection_signals:
        props["入选信号"] = {"multi_select": [{"name": s} for s in selection_signals]}

    tech_directions = [t for t in (item.get("tech_directions") or []) if t in TECH_DIRECTIONS]
    if tech_directions:
        props["技术方向"] = {"multi_select": [{"name": t} for t in tech_directions]}

    related_text = item.get("related_items_text", "")
    if related_text:
        props["关联条目"] = {
            "rich_text": [{"text": {"content": _truncate(related_text, 2000)}}],
        }

    quoted_text = item.get("quoted_text", "") or ""
    if quoted_text:
        props["引用原文"] = {
            "rich_text": [{"text": {"content": _truncate(quoted_text, 2000)}}],
        }
        props["引用作者"] = {
            "rich_text": [{"text": {"content": item.get("quoted_author", "") or "未知"}}],
        }

    try:
        return notion.pages.create(parent={"database_id": database_id}, properties=props)
    except Exception as e:
        return _create_page_with_field_fallback(notion, database_id, props, e)


def fetch_existing_urls(lookback_days: int = 7) -> set[str]:
    """查询最近 N 天已入库页面的「原文链接」，供入库前增量去重。

    查询失败时返回空集合（放弃去重但不阻断流程）。
    """
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id or lookback_days <= 0:
        return set()

    notion = Client(auth=api_key)
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    urls: set[str] = set()
    cursor: str | None = None
    try:
        while True:
            kwargs: dict[str, Any] = {
                "database_id": database_id,
                "filter": {"property": "采集日期", "date": {"on_or_after": since}},
                "page_size": 100,
            }
            if cursor:
                kwargs["start_cursor"] = cursor
            response = notion.databases.query(**kwargs)
            for page in response.get("results", []):
                url = _extract_url(page.get("properties", {}).get("原文链接", {}))
                if url:
                    urls.add(url)
            if not response.get("has_more"):
                break
            cursor = response.get("next_cursor")
    except Exception as e:
        logger.warning("查询已入库链接失败（本次跳过去重）: %s", e)
        return set()

    logger.info("已入库链接 %d 条（最近 %d 天）", len(urls), lookback_days)
    return urls


# ═══════════════════════════════════════════════════════════════
# Step 1.5: 每日选题卡
# ═══════════════════════════════════════════════════════════════

def fetch_today_briefs() -> list[dict]:
    """读取今天入库、内容阶段=「素材」的条目，供选题卡环节聚类排序。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        return []

    notion = Client(auth=api_key)
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    items: list[dict] = []
    cursor: str | None = None
    try:
        while True:
            kwargs: dict[str, Any] = {
                "database_id": database_id,
                "filter": {"and": [
                    {"property": "采集日期", "date": {"on_or_after": today}},
                    {"property": "内容阶段", "select": {"equals": STAGE_INBOX}},
                ]},
                "page_size": 100,
            }
            if cursor:
                kwargs["start_cursor"] = cursor
            response = notion.databases.query(**kwargs)
            for page in response.get("results", []):
                props = page.get("properties", {})
                items.append({
                    "title": _extract_title(props.get("爆款标题", {})),
                    "one_line_summary": _extract_rich_text(props.get("一句话摘要", {})),
                    "selection_score": _extract_number(props.get("入选分数", {})),
                    "selection_signals": _extract_multi_select(props.get("入选信号", {})),
                    "source_label": _extract_select(props.get("数据来源平台", {})),
                    "original_url": _extract_url(props.get("原文链接", {})),
                    "metrics_inline": _extract_rich_text(props.get("互动指标", {})),
                    "related_items_text": _extract_rich_text(props.get("关联条目", {})),
                })
            if not response.get("has_more"):
                break
            cursor = response.get("next_cursor")
    except Exception as e:
        logger.warning("查询今日素材失败: %s", e)
        return []

    logger.info("读取今日素材 %d 条（%s 起）", len(items), today)
    return items


def fetch_recent_topic_card_titles(days: int = 3) -> list[str]:
    """读取最近 N 天（不含今天）的选题卡标题，供选题官避免连续几天出同一个选题。

    今天的卡不算「已出过」：重跑选题时它们会被归档替换，避开它们反而会
    把当天的最佳选题挤掉。
    """
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id or days <= 0:
        return []

    notion = Client(auth=api_key)
    now = datetime.now(timezone(timedelta(hours=8)))
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    titles: list[str] = []
    try:
        response = notion.databases.query(
            database_id=database_id,
            filter={"and": [
                {"property": "采集日期", "date": {"on_or_after": since}},
                {"property": "采集日期", "date": {"before": today}},
                {"property": "内容阶段", "select": {"equals": STAGE_TOPIC}},
            ]},
        )
        for page in response.get("results", []):
            title = _extract_title(page.get("properties", {}).get("爆款标题", {}))
            # 去掉「🎯 选题N｜」前缀，只留选题名
            title = re.sub(r"^🎯\s*选题\d+｜", "", title).strip()
            if title:
                titles.append(title)
    except Exception as e:
        logger.warning("查询近期选题卡失败: %s", e)
        return []
    return titles


def archive_today_topic_cards() -> int:
    """归档今天已生成的选题卡，保证重跑选题环节不产生重复卡片。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        return 0

    notion = Client(auth=api_key)
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    archived = 0
    try:
        response = notion.databases.query(
            database_id=database_id,
            filter={"and": [
                {"property": "采集日期", "date": {"on_or_after": today}},
                {"property": "内容阶段", "select": {"equals": STAGE_TOPIC}},
            ]},
        )
        for page in response.get("results", []):
            notion.pages.update(page_id=page["id"], archived=True)
            archived += 1
    except Exception as e:
        logger.warning("归档旧选题卡失败: %s", e)
        return archived

    if archived:
        logger.info("已归档今天的旧选题卡 %d 张", archived)
    return archived


def save_topic_cards_to_notion(cards: list[dict]) -> list[dict]:
    """将选题卡写入 Notion，内容阶段标记为「今日选题」。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key:
        raise ValueError("缺少 NOTION_API_KEY 环境变量")
    if not database_id:
        raise ValueError("缺少 NOTION_DATABASE_ID 环境变量")

    notion = Client(auth=api_key)
    results: list[dict] = []
    for card in cards:
        try:
            page = _create_topic_card_page(notion, database_id, card)
            logger.info("🎯 选题卡入库: %s (page_id: %s)", card.get("card_title", "?"), page["id"])
            results.append({"success": True, "page_id": page["id"], "title": card.get("card_title", "")})
        except Exception as e:
            logger.error("❌ 选题卡入库失败: %s — %s", card.get("card_title", "?"), e)
            results.append({
                "success": False, "page_id": None,
                "title": card.get("card_title", ""), "error": str(e),
            })

    success = sum(1 for r in results if r["success"])
    logger.info("选题卡写入完成: %d/%d 成功", success, len(results))
    return results


def _create_topic_card_page(notion: Client, database_id: str, card: dict) -> dict:
    """创建选题卡页面：属性放结论，正文放钩子 + 待办清单 + 来源。"""
    priority = card.get("priority", 1)
    title = f"🎯 选题{priority}｜{card.get('card_title', '')}"
    formats_str = " + ".join(card.get("formats") or [])

    hooks_lines = []
    if card.get("xhs_hook"):
        hooks_lines.append(f"小红书：{card['xhs_hook']}")
    if card.get("wechat_hook"):
        hooks_lines.append(f"公众号：{card['wechat_hook']}")
    if card.get("video_hook"):
        hooks_lines.append(f"视频号：{card['video_hook']}")

    refs_lines = []
    for ref in card.get("source_refs") or []:
        line = f"[{ref.get('source_label', '')}] {ref.get('title', '')}"
        if ref.get("url"):
            line += f"\n{ref['url']}"
        refs_lines.append(line)

    props: dict[str, Any] = {
        "爆款标题": {"title": [{"text": {"content": _truncate(title, 100)}}]},
        "一句话摘要": {
            "rich_text": [{"text": {"content": _truncate(card.get("event_summary", ""), 2000)}}],
        },
        "推荐理由": {
            "rich_text": [{"text": {"content": _truncate(
                f"建议形式：{formats_str}\n{card.get('heat_window', '')}", 2000)}}],
        },
        "角度提示": {
            "rich_text": [{"text": {"content": _truncate("\n".join(hooks_lines), 2000)}}],
        },
        "采集日期": {
            "date": {
                "start": datetime.now(timezone(timedelta(hours=8)))
                .strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            },
        },
        "内容阶段": {"select": {"name": STAGE_TOPIC}},
    }
    if refs_lines:
        props["关联条目"] = {
            "rich_text": [{"text": {"content": _truncate("\n".join(refs_lines), 2000)}}],
        }

    try:
        page = notion.pages.create(parent={"database_id": database_id}, properties=props)
    except Exception as e:
        page = _create_page_with_field_fallback(notion, database_id, props, e)

    _append_topic_card_blocks(notion, page["id"], card)
    return page


def _append_topic_card_blocks(notion: Client, page_id: str, card: dict):
    """选题卡正文：为什么是今天 → 三平台钩子 → 待办清单 → 来源链接。"""
    blocks: list[dict] = []

    heat = (card.get("heat_window") or "").strip()
    if heat:
        blocks.append(_callout("🔥", f"为什么是今天写：{heat}"))

    summary = (card.get("event_summary") or "").strip()
    if summary:
        blocks.append(_paragraph(_truncate(summary, 1900)))

    first_line = (card.get("first_line") or "").strip()
    if first_line:
        blocks.append(_callout("✍️", f"开头参考：{first_line}"))

    formats = card.get("formats") or []
    hooks = [
        ("小红书快讯", "小红书封面标题", card.get("xhs_hook", "")),
        ("公众号实测", "公众号标题", card.get("wechat_hook", "")),
        ("视频号", "视频号 3 秒钩子", card.get("video_hook", "")),
    ]
    hook_blocks = []
    for fmt, label, hook in hooks:
        if not hook:
            continue
        mark = "✅" if fmt in formats else "▫️"
        hook_blocks.append(_paragraph(f"{mark} {label}：{hook}"))
    if hook_blocks:
        blocks.append(_divider())
        blocks.append(_heading2("三平台吃法"))
        blocks.extend(hook_blocks)

    todo_list = card.get("todo_list") or []
    if todo_list:
        blocks.append(_divider())
        blocks.append(_heading2("你要亲手做的事"))
        blocks.extend(_todo(_truncate(t, 1900)) for t in todo_list)

    refs = card.get("source_refs") or []
    if refs:
        blocks.append(_divider())
        blocks.append(_heading2("来源条目"))
        for ref in refs:
            text = f"[{ref.get('source_label', '')}] {ref.get('title', '')}"
            url = ref.get("url", "")
            if url:
                text += f"\n{url}"
            blocks.append(_paragraph(_truncate(text, 1900)))

    if not blocks:
        return
    try:
        for chunk in _chunked(blocks, 90):
            notion.blocks.children.append(block_id=page_id, children=chunk)
    except Exception as e:
        logger.warning("选题卡正文写入失败: %s", e)


# ═══════════════════════════════════════════════════════════════
# Step 2: 读取选中条目 + 深度解读回写
# ═══════════════════════════════════════════════════════════════

def fetch_selected_items() -> list[dict]:
    """从 Notion 读取「内容阶段 = 选中待解读」的条目，供深度解读。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        return []

    notion = Client(auth=api_key)

    try:
        response = notion.databases.query(
            database_id=database_id,
            filter={
                "property": "内容阶段",
                "select": {"equals": STAGE_SELECTED},
            },
        )
    except Exception as e:
        logger.warning("查询选中条目失败: %s", e)
        return []

    pages = response.get("results", [])
    if not pages:
        logger.info("没有标记为「%s」的条目", STAGE_SELECTED)
        return []

    items: list[dict] = []
    for page in pages:
        props = page.get("properties", {})
        items.append({
            "page_id": page["id"],
            "title": _extract_title(props.get("爆款标题", {})),
            "one_line_summary": _extract_rich_text(props.get("一句话摘要", {})),
            "angle_hints": _extract_rich_text(props.get("角度提示", {})),
            "user_angle": _extract_rich_text(props.get("我的角度", {})),
            "recommendation_reason": _extract_rich_text(props.get("推荐理由", {})),
            "original_text": _extract_rich_text(props.get("原文内容", {})),
            "original_url": _extract_url(props.get("原文链接", {})),
            "original_author": _extract_rich_text(props.get("原文作者/账号", {})),
            "selection_score": _extract_number(props.get("入选分数", {})),
            "selection_signals": _extract_multi_select(props.get("入选信号", {})),
            "tech_directions": _extract_multi_select(props.get("技术方向", {})),
            "target_audience": _extract_select(props.get("适合人群", {})),
            "related_items_text": _extract_rich_text(props.get("关联条目", {})),
            "tags": _extract_multi_select(props.get("关键词/Tags", {})),
        })

    logger.info("从 Notion 读取 %d 条待深度解读的条目", len(items))
    return items


def update_with_deep_content(results: list[dict]) -> list[dict]:
    """将深度解读结果回写到已有的 Notion 页面。"""
    api_key = os.getenv("NOTION_API_KEY")
    if not api_key:
        raise ValueError("缺少 NOTION_API_KEY 环境变量")

    notion = Client(auth=api_key)
    outcomes: list[dict] = []

    for item in results:
        page_id = item.get("page_id")
        if not page_id:
            logger.warning("深度解读结果缺少 page_id，跳过")
            continue

        try:
            _update_deep_properties(notion, page_id, item)
            _append_body_blocks(notion, page_id, item)
            logger.info("✅ 深度解读回写成功: %s (page_id: %s)", item.get("title", "?"), page_id)
            outcomes.append({"success": True, "page_id": page_id, "title": item.get("title", "")})
        except Exception as e:
            logger.error("❌ 深度解读回写失败: %s — %s", item.get("title", "?"), e)
            outcomes.append({
                "success": False, "page_id": page_id,
                "title": item.get("title", ""), "error": str(e),
            })

    success = sum(1 for o in outcomes if o["success"])
    logger.info("深度解读回写完成: %d/%d 成功", success, len(outcomes))
    return outcomes


def _update_deep_properties(notion: Client, page_id: str, item: dict):
    """更新页面属性：双线解读摘要 + 视频元数据 + 内容阶段。"""
    body_consumer = item.get("body_consumer", "") or ""
    body_builder = item.get("body_builder", "") or ""

    props: dict[str, Any] = {
        "内容阶段": {"select": {"name": STAGE_DONE}},
        "小白解读&搞钱脑洞": {
            "rich_text": [{"text": {"content": _truncate(body_consumer, 2000)}}],
        },
        "独立开发者解读": {
            "rich_text": [{"text": {"content": _truncate(body_builder, 2000)}}],
        },
    }

    recommendation = item.get("recommendation_reason", "")
    if recommendation:
        props["推荐理由"] = {
            "rich_text": [{"text": {"content": _truncate(recommendation, 2000)}}],
        }

    angle = item.get("anti_conventional_angle", "")
    if angle:
        props["反差角度"] = {
            "rich_text": [{"text": {"content": _truncate(angle, 2000)}}],
        }

    image_prompt = item.get("image_prompt", "")
    if image_prompt:
        props["配图描述"] = {
            "rich_text": [{"text": {"content": _truncate(image_prompt, 2000)}}],
        }

    video_suitable = item.get("video_suitable", "")
    if video_suitable in ("是", "否"):
        props["适合视频"] = {"select": {"name": video_suitable}}
    video_format = item.get("video_format", "")
    if video_format in VIDEO_FORMATS:
        props["视频形式"] = {"select": {"name": video_format}}
    video_hook = item.get("video_hook", "") or ""
    if video_hook:
        props["视频开场钩子"] = {
            "rich_text": [{"text": {"content": _truncate(video_hook, 2000)}}],
        }

    tags = item.get("tags") or []
    if tags:
        props["关键词/Tags"] = {
            "multi_select": [{"name": _safe_tag(t)} for t in tags[:8] if t],
        }

    notion.pages.update(page_id=page_id, properties=props)


# ═══════════════════════════════════════════════════════════════
# Notion 属性读取工具
# ═══════════════════════════════════════════════════════════════

def _extract_title(prop: dict) -> str:
    title_list = prop.get("title", [])
    return "".join(t.get("plain_text", "") for t in title_list) if title_list else ""


def _extract_rich_text(prop: dict) -> str:
    rt = prop.get("rich_text", [])
    return "".join(t.get("plain_text", "") for t in rt) if rt else ""


def _extract_url(prop: dict) -> str:
    return prop.get("url", "") or ""


def _extract_number(prop: dict) -> int | None:
    val = prop.get("number")
    return int(val) if val is not None else None


def _extract_select(prop: dict) -> str:
    sel = prop.get("select")
    return sel.get("name", "") if sel else ""


def _extract_multi_select(prop: dict) -> list[str]:
    ms = prop.get("multi_select", [])
    return [item.get("name", "") for item in ms if item.get("name")]


# ═══════════════════════════════════════════════════════════════
# 兼容旧流程：一步到位写入
# ═══════════════════════════════════════════════════════════════

def save_to_notion(items: list[dict]) -> list[dict]:
    """兼容旧流程：将多条完整结构化内容逐条写入 Notion 数据库。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key:
        raise ValueError("缺少 NOTION_API_KEY 环境变量")
    if not database_id:
        raise ValueError("缺少 NOTION_DATABASE_ID 环境变量")

    notion = Client(auth=api_key)
    ensure_auto_properties()
    results: list[dict] = []

    for item in items:
        try:
            page = _create_full_page(notion, database_id, item)
            logger.info("✅ 写入成功: %s (page_id: %s)", item.get("title", "?"), page["id"])
            results.append({"success": True, "page_id": page["id"], "title": item.get("title", "")})
        except Exception as e:
            logger.error("❌ 写入失败: %s — %s", item.get("title", "?"), e)
            results.append({
                "success": False, "page_id": None,
                "title": item.get("title", ""), "error": str(e),
            })

    success = sum(1 for r in results if r["success"])
    logger.info("Notion 写入完成: %d/%d 成功", success, len(results))
    return results


# ─────────────────────────── 内部实现 ───────────────────────────

def _create_full_page(notion: Client, database_id: str, item: dict) -> dict:
    """兼容旧流程：创建包含完整双线解读的 Notion Page。"""
    title = item.get("title", "") or "（无标题）"

    body_consumer = item.get("body_consumer", "") or ""
    body_builder = item.get("body_builder", "") or ""
    combined_body = item.get("body", "") or _compose_combined_body(body_consumer, body_builder)

    source_label = item.get("source_label") or "Twitter/X"
    target_audience = item.get("target_audience", "") or ""
    metrics_str = _format_metrics(item.get("metrics", {}) or {})

    base_props: dict[str, Any] = {
        "爆款标题": {"title": [{"text": {"content": _truncate(title, 100)}}]},
        "小白解读&搞钱脑洞": {
            "rich_text": [{"text": {"content": _truncate(body_consumer or combined_body, 2000)}}],
        },
        "独立开发者解读": {
            "rich_text": [{"text": {"content": _truncate(body_builder, 2000)}}],
        },
        "推荐理由": {
            "rich_text": [{"text": {"content": _truncate(item.get("recommendation_reason", ""), 2000)}}],
        },
        "反差角度": {
            "rich_text": [{"text": {"content": _truncate(item.get("anti_conventional_angle", ""), 2000)}}],
        },
        "原文内容": {
            "rich_text": [{"text": {"content": _truncate(item.get("original_text", ""), 2000)}}],
        },
        "原文链接": {"url": item.get("original_url") or None},
        "原文作者/账号": {
            "rich_text": [{"text": {"content": _truncate(item.get("original_author", ""), 2000)}}],
        },
        "关键词/Tags": {
            "multi_select": [{"name": _safe_tag(t)} for t in (item.get("tags") or [])[:8] if t],
        },
        "数据来源平台": {"select": {"name": source_label}},
        "互动指标": {
            "rich_text": [{"text": {"content": _truncate(metrics_str, 2000)}}],
        },
        "采集日期": {
            "date": {
                "start": datetime.now(timezone(timedelta(hours=8)))
                .strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            },
        },
        "内容阶段": {"select": {"name": STAGE_DONE}},
    }

    if target_audience in TARGET_AUDIENCES:
        base_props["适合人群"] = {"select": {"name": target_audience}}

    selection_score = item.get("selection_score")
    if isinstance(selection_score, (int, float)):
        base_props["入选分数"] = {"number": float(selection_score)}

    selection_signals = [s for s in (item.get("selection_signals") or []) if s in SELECTION_SIGNALS]
    if selection_signals:
        base_props["入选信号"] = {"multi_select": [{"name": s} for s in selection_signals]}

    tech_directions = [t for t in (item.get("tech_directions") or []) if t in TECH_DIRECTIONS]
    if tech_directions:
        base_props["技术方向"] = {"multi_select": [{"name": t} for t in tech_directions]}

    quoted_text = item.get("quoted_text", "") or ""
    if quoted_text:
        base_props["引用原文"] = {
            "rich_text": [{"text": {"content": _truncate(quoted_text, 2000)}}],
        }
        base_props["引用作者"] = {
            "rich_text": [{"text": {"content": item.get("quoted_author", "") or "未知"}}],
        }

    image_prompt = item.get("image_prompt", "") or ""
    if image_prompt:
        base_props["配图描述"] = {
            "rich_text": [{"text": {"content": _truncate(image_prompt, 2000)}}],
        }

    video_suitable = item.get("video_suitable", "")
    if video_suitable in ("是", "否"):
        base_props["适合视频"] = {"select": {"name": video_suitable}}
    video_format = item.get("video_format", "")
    if video_format in VIDEO_FORMATS:
        base_props["视频形式"] = {"select": {"name": video_format}}
    video_hook = item.get("video_hook", "") or ""
    if video_hook:
        base_props["视频开场钩子"] = {
            "rich_text": [{"text": {"content": _truncate(video_hook, 2000)}}],
        }

    try:
        page = notion.pages.create(parent={"database_id": database_id}, properties=base_props)
    except Exception as e:
        page = _create_page_with_field_fallback(notion, database_id, base_props, e)

    _append_body_blocks(notion, page["id"], item)
    return page


def _create_page_with_field_fallback(notion: Client, database_id: str, props: dict, last_err: Exception) -> dict:
    """逐步移除可选字段重试。"""
    err_str = str(last_err)
    optional_keys = (
        "配图描述", "适合视频", "视频形式", "视频开场钩子",
        "引用原文", "引用作者",
        "推荐理由", "反差角度", "适合人群",
        "独立开发者解读", "互动指标",
        "入选分数", "入选信号", "技术方向",
        "一句话摘要", "角度提示", "我的角度", "关联条目", "内容阶段",
    )
    if any(k in err_str for k in optional_keys) or "property" in err_str.lower():
        for key in optional_keys:
            props.pop(key, None)
        logger.warning("部分可选字段写入失败已跳过，请确认数据库包含：%s", "、".join(optional_keys))
        return notion.pages.create(parent={"database_id": database_id}, properties=props)
    raise last_err


def _append_body_blocks(notion: Client, page_id: str, item: dict):
    """把双线正文 + 视频脚本以 blocks 追加到页面正文。"""
    blocks: list[dict] = []
    recommendation = (item.get("recommendation_reason") or "").strip()
    angle = (item.get("anti_conventional_angle") or "").strip()

    if recommendation or angle:
        blocks.append(_divider())
        blocks.append(_heading2("推荐理由 & 反差角度"))
        if recommendation:
            blocks.append(_callout("📌", recommendation))
        if angle:
            blocks.append(_callout("💡", f"反差角度：{angle}"))

    body_consumer = (item.get("body_consumer") or "").strip()
    if body_consumer:
        blocks.append(_divider())
        blocks.append(_heading2("入门读者视角"))
        blocks.extend(_paragraphs_from_text(body_consumer))

    body_builder = (item.get("body_builder") or "").strip()
    if body_builder:
        blocks.append(_divider())
        blocks.append(_heading2("独立开发者视角"))
        blocks.extend(_paragraphs_from_text(body_builder))

    video_script = (item.get("video_script") or "").strip()
    if video_script:
        blocks.append(_divider())
        blocks.append(_heading2("视频脚本"))
        blocks.extend(_video_script_blocks(video_script))

    if not blocks:
        return

    try:
        for chunk in _chunked(blocks, 90):
            notion.blocks.children.append(block_id=page_id, children=chunk)
        logger.info("正文 blocks 已写入 (page_id: %s)", page_id)
    except Exception as e:
        logger.warning("正文 blocks 写入失败: %s", e)


def _video_script_blocks(script: str) -> list[dict]:
    blocks: list[dict] = []
    sections = re.split(r"(①|②|③|④|⑤|⑥)", script)
    i = 0
    while i < len(sections):
        part = sections[i].strip()
        if part in ("①", "②", "③", "④", "⑤", "⑥"):
            body = sections[i + 1].strip() if i + 1 < len(sections) else ""
            heading = part + " " + body.split("\n")[0] if body else part
            rest = "\n".join(body.split("\n")[1:]).strip()
            blocks.append(_heading3(_truncate(heading, 200)))
            if rest:
                blocks.append(_paragraph(_truncate(rest, 1900)))
            i += 2
        elif part:
            blocks.append(_paragraph(_truncate(part, 1900)))
            i += 1
        else:
            i += 1
    return blocks


# ─────────────────────────── Block 构造工具 ───────────────────────────

def _heading2(text: str) -> dict:
    return {
        "object": "block", "type": "heading_2",
        "heading_2": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _heading3(text: str) -> dict:
    return {
        "object": "block", "type": "heading_3",
        "heading_3": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _paragraph(text: str) -> dict:
    return {
        "object": "block", "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _todo(text: str) -> dict:
    return {
        "object": "block", "type": "to_do",
        "to_do": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
            "checked": False,
        },
    }


def _callout(emoji: str, text: str) -> dict:
    return {
        "object": "block", "type": "callout",
        "callout": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
            "icon": {"type": "emoji", "emoji": emoji},
        },
    }


def _divider() -> dict:
    return {"object": "block", "type": "divider", "divider": {}}


def _paragraphs_from_text(text: str) -> list[dict]:
    blocks: list[dict] = []
    for seg in [s.strip() for s in text.split("\n\n") if s.strip()]:
        blocks.append(_paragraph(_truncate(seg, 1900)))
    return blocks


def _format_metrics(metrics: dict) -> str:
    if not metrics:
        return ""
    icon_map = {
        "score": "⬆️", "points": "⬆️", "votes": "👍", "upvotes": "👍",
        "stars": "⭐", "forks": "🍴", "comments": "💬",
        "like_count": "❤️", "retweet_count": "🔁", "reply_count": "💬",
        "upvote_ratio": "📊",
    }
    parts: list[str] = []
    for k, v in metrics.items():
        if v in (None, "", 0):
            continue
        parts.append(f"{icon_map.get(k, k)}{v}")
    return " ".join(parts)


def _compose_combined_body(body_consumer: str, body_builder: str) -> str:
    out: list[str] = []
    if body_consumer:
        out.append(body_consumer)
    if body_builder:
        out.append("———— 独立开发者视角 ————\n" + body_builder)
    return "\n\n".join(out)


def _safe_tag(name: Any) -> str:
    if not isinstance(name, str):
        name = str(name)
    return name.replace(",", "／").strip()[:80]


def _chunked(lst: list, size: int):
    for i in range(0, len(lst), size):
        yield lst[i: i + size]


def _truncate(text: str, max_len: int) -> str:
    if not text:
        return ""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
