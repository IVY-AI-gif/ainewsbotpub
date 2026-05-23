"""
Notion 写入模块（多源 + 双线版本）

将 ai_processor 输出的结构化内容写入 Notion 数据库：
- 属性字段：标题、推荐理由、反差角度、适合人群、双线摘要、来源、tags、视频元数据
- 页面正文：完整的双线内容（小白线 / 独立开发者线）+ 视频脚本（含适合视频时）

兼容性：
- 旧 Notion 数据库的字段（小白解读&搞钱脑洞、原文内容、原文链接 等）仍正常写入
- 新增字段会通过 databases.update 自动创建（已存在则跳过）
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from notion_client import Client

logger = logging.getLogger(__name__)


AUTO_PROPERTIES: dict[str, dict] = {
    # —— 视频元数据 ——
    "适合视频": {
        "select": {
            "options": [
                {"name": "是", "color": "green"},
                {"name": "否", "color": "gray"},
            ]
        },
    },
    "视频形式": {
        "select": {
            "options": [
                {"name": "工具教程", "color": "blue"},
                {"name": "行业观察", "color": "purple"},
                {"name": "实战案例", "color": "orange"},
                {"name": "其他", "color": "gray"},
            ]
        },
    },
    "视频开场钩子": {"rich_text": {}},
    # —— 引用推文 ——
    "引用原文": {"rich_text": {}},
    "引用作者": {"rich_text": {}},
    # —— 多源 + 双线新字段 ——
    "推荐理由": {"rich_text": {}},
    "反差角度": {"rich_text": {}},
    "适合人群": {
        "select": {
            "options": [
                {"name": "小白副业党", "color": "pink"},
                {"name": "独立开发者", "color": "blue"},
                {"name": "两者皆可", "color": "purple"},
            ]
        },
    },
    "独立开发者解读": {"rich_text": {}},
    "互动指标": {"rich_text": {}},
}

PLATFORM_OPTIONS = (
    "Twitter/X", "Hacker News", "Product Hunt",
    "GitHub Trending", "Reddit",
)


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


# 向后兼容旧函数名
ensure_video_properties = ensure_auto_properties


def save_to_notion(items: list[dict]) -> list[dict]:
    """将多条结构化内容逐条写入 Notion 数据库。"""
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
            page = _create_page(notion, database_id, item)
            logger.info("✅ 写入成功: %s (page_id: %s)", item.get("title", "?"), page["id"])
            results.append({"success": True, "page_id": page["id"], "title": item.get("title", "")})
        except Exception as e:
            logger.error("❌ 写入失败: %s — %s", item.get("title", "?"), e)
            results.append({
                "success": False,
                "page_id": None,
                "title": item.get("title", ""),
                "error": str(e),
            })

    success = sum(1 for r in results if r["success"])
    logger.info("Notion 写入完成: %d/%d 成功", success, len(results))
    return results


# ─────────────────────────── 内部实现 ───────────────────────────

def _create_page(notion: Client, database_id: str, item: dict) -> dict:
    """根据多源 + 双线结构构造 Notion Page 并创建。"""
    title = item.get("title", "") or "（无标题）"

    body_consumer = item.get("body_consumer", "") or ""
    body_builder = item.get("body_builder", "") or ""

    legacy_body = item.get("body", "") or _compose_legacy_body(body_consumer, body_builder)

    source_label = item.get("source_label") or "Twitter/X"
    target_audience = item.get("target_audience", "") or ""

    metrics_str = _format_metrics(item.get("metrics", {}) or {})

    base_props: dict[str, Any] = {
        "爆款标题": {"title": [{"text": {"content": _truncate(title, 100)}}]},
        "小白解读&搞钱脑洞": {
            "rich_text": [{"text": {"content": _truncate(body_consumer or legacy_body, 2000)}}],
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
        "流程状态": {"status": {"name": "Drafting"}},
    }

    if target_audience in ("小白副业党", "独立开发者", "两者皆可"):
        base_props["适合人群"] = {"select": {"name": target_audience}}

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
    if video_format in ("工具教程", "行业观察", "实战案例", "其他"):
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
    """逐步移除可选字段重试，避免因数据库 schema 不完整而整条写入失败。"""
    err_str = str(last_err)
    optional_keys = (
        "配图描述", "适合视频", "视频形式", "视频开场钩子",
        "引用原文", "引用作者",
        "推荐理由", "反差角度", "适合人群",
        "独立开发者解读", "互动指标",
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
        blocks.append(_heading2("⭐ 推荐理由 & 反差角度"))
        if recommendation:
            blocks.append(_callout("🟢", recommendation))
        if angle:
            blocks.append(_callout("💡", f"反差角度：{angle}"))

    body_consumer = (item.get("body_consumer") or "").strip()
    if body_consumer:
        blocks.append(_divider())
        blocks.append(_heading2("🎀 小白副业党线"))
        blocks.extend(_paragraphs_from_text(body_consumer))

    body_builder = (item.get("body_builder") or "").strip()
    if body_builder:
        blocks.append(_divider())
        blocks.append(_heading2("🚀 独立开发者线"))
        blocks.extend(_paragraphs_from_text(body_builder))

    video_script = (item.get("video_script") or "").strip()
    if video_script:
        blocks.append(_divider())
        blocks.append(_heading2("🎬 视频脚本"))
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
        "object": "block",
        "type": "heading_2",
        "heading_2": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _heading3(text: str) -> dict:
    return {
        "object": "block",
        "type": "heading_3",
        "heading_3": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _paragraph(text: str) -> dict:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def _callout(emoji: str, text: str) -> dict:
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
            "icon": {"type": "emoji", "emoji": emoji},
        },
    }


def _divider() -> dict:
    return {"object": "block", "type": "divider", "divider": {}}


def _paragraphs_from_text(text: str) -> list[dict]:
    """把多段文本按双换行拆成段落 block。"""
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


def _compose_legacy_body(body_consumer: str, body_builder: str) -> str:
    out: list[str] = []
    if body_consumer:
        out.append(body_consumer)
    if body_builder:
        out.append("———— 独立开发者视角 ————\n" + body_builder)
    return "\n\n".join(out)


def _safe_tag(name: Any) -> str:
    """Notion multi_select 选项名不能含逗号。"""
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
