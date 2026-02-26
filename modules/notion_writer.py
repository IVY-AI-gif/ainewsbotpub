"""
数据持久化模块
将 AI 处理后的结构化内容写入 Notion 数据库
"""

import os
import logging
from datetime import datetime, timezone, timedelta
from notion_client import Client

logger = logging.getLogger(__name__)

AUTO_PROPERTIES = {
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
    "引用原文": {"rich_text": {}},
    "引用作者": {"rich_text": {}},
}


def ensure_video_properties() -> bool:
    """确保 Notion 数据库包含自动创建的字段。若已存在则跳过。"""
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        return False
    try:
        notion = Client(auth=api_key)
        notion.databases.update(database_id=database_id, properties=AUTO_PROPERTIES)
        logger.info("已添加/确认字段：适合视频、视频形式、视频开场钩子、引用原文、引用作者")
        return True
    except Exception as e:
        logger.warning("添加视频字段失败（可能已存在）: %s", e)
        return False


def save_to_notion(items: list[dict]) -> list[dict]:
    """
    将多条结构化内容逐条写入 Notion 数据库

    Args:
        items: AI 处理后的结构化列表，每条包含 title, body, tags,
               original_text, original_url, original_author

    Returns:
        每条写入的结果 [{success, page_id, title}, ...]
    """
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")

    if not api_key:
        raise ValueError("缺少 NOTION_API_KEY 环境变量")
    if not database_id:
        raise ValueError("缺少 NOTION_DATABASE_ID 环境变量")

    notion = Client(auth=api_key)
    ensure_video_properties()
    results = []

    for item in items:
        try:
            page = _create_page(notion, database_id, item)
            page_id = page["id"]
            logger.info("✅ 写入成功: %s (page_id: %s)", item["title"], page_id)
            results.append({
                "success": True,
                "page_id": page_id,
                "title": item["title"],
            })
        except Exception as e:
            logger.error("❌ 写入失败: %s — %s", item.get("title", "?"), e)
            results.append({
                "success": False,
                "page_id": None,
                "title": item.get("title", ""),
                "error": str(e),
            })

    success_count = sum(1 for r in results if r["success"])
    logger.info("Notion 写入完成: %d/%d 成功", success_count, len(results))
    return results


def _create_page(notion: Client, database_id: str, item: dict) -> dict:
    """根据数据库字段设计构造 Notion Page 并创建"""
    base_props = {
        "爆款标题": {
            "title": [{"text": {"content": item["title"]}}],
        },
        "小白解读&搞钱脑洞": {
            "rich_text": [{"text": {"content": _truncate(item["body"], 2000)}}],
        },
        "原文内容": {
            "rich_text": [{"text": {"content": _truncate(item["original_text"], 2000)}}],
        },
        "原文链接": {
            "url": item["original_url"] or None,
        },
        "原文作者/账号": {
            "rich_text": [{"text": {"content": item["original_author"]}}],
        },
        "关键词/Tags": {
            "multi_select": [{"name": tag} for tag in item.get("tags", [])[:5]],
        },
        "数据来源平台": {
            "select": {"name": "Twitter/X"},
        },
        "采集日期": {
            "date": {
                "start": datetime.now(timezone(timedelta(hours=8)))
                .strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            },
        },
        "流程状态": {
            "status": {"name": "Drafting"},
        },
    }
    quoted_text = item.get("quoted_text", "") or ""
    if quoted_text:
        quoted_author = item.get("quoted_author", "") or "未知"
        base_props["引用原文"] = {
            "rich_text": [{"text": {"content": _truncate(quoted_text, 2000)}}],
        }
        base_props["引用作者"] = {
            "rich_text": [{"text": {"content": quoted_author}}],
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
        err_str = str(e).lower()
        optional_keys = ("配图描述", "适合视频", "视频形式", "视频开场钩子", "引用原文", "引用作者")
        if any(k in str(e) for k in optional_keys) or "property" in err_str:
            for key in optional_keys:
                base_props.pop(key, None)
            logger.warning("部分字段写入失败已跳过，请确认数据库包含：%s", "、".join(optional_keys))
            page = notion.pages.create(parent={"database_id": database_id}, properties=base_props)
        else:
            raise

    video_script = item.get("video_script", "") or ""
    if video_script:
        _append_video_script(notion, page["id"], video_script)

    return page


def _append_video_script(notion: Client, page_id: str, script: str):
    """将视频脚本以结构化 blocks 写入页面正文"""
    import re

    blocks: list[dict] = [
        {"object": "block", "type": "divider", "divider": {}},
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {
                "rich_text": [{"type": "text", "text": {"content": "🎬 视频脚本"}}],
            },
        },
    ]

    sections = re.split(r"(①|②|③|④|⑤|⑥)", script)

    i = 0
    while i < len(sections):
        part = sections[i].strip()
        if part in ("①", "②", "③", "④", "⑤", "⑥"):
            body = sections[i + 1].strip() if i + 1 < len(sections) else ""
            heading = part + " " + body.split("\n")[0] if body else part
            rest = "\n".join(body.split("\n")[1:]).strip()

            blocks.append({
                "object": "block",
                "type": "heading_3",
                "heading_3": {
                    "rich_text": [{"type": "text", "text": {"content": _truncate(heading, 2000)}}],
                },
            })
            if rest:
                blocks.append({
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{"type": "text", "text": {"content": _truncate(rest, 2000)}}],
                    },
                })
            i += 2
        elif part:
            blocks.append({
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": _truncate(part, 2000)}}],
                },
            })
            i += 1
        else:
            i += 1

    try:
        notion.blocks.children.append(block_id=page_id, children=blocks)
        logger.info("视频脚本已写入页面正文 (page_id: %s)", page_id)
    except Exception as e:
        logger.warning("视频脚本写入页面正文失败: %s", e)


def _truncate(text: str, max_len: int) -> str:
    """Notion rich_text 单段限制 2000 字符"""
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
