"""
打印今天的「今日选题」卡完整内容（标题 + 正文所有文字）。
用途：新开 Claude 窗口时跑一下，让它读到今天的选题，再帮你写文案。
用法：python3 scripts/今日选题.py
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from notion_client import Client

load_dotenv()

STAGE_TOPIC = "今日选题"


def _rich(arr):
    return "".join(t.get("plain_text", "") for t in (arr or []))


def _block_text(b):
    t = b.get("type")
    data = b.get(t, {})
    txt = _rich(data.get("rich_text"))
    if not txt:
        return ""
    if t == "heading_2":
        return f"\n## {txt}"
    if t == "heading_3":
        return f"\n### {txt}"
    if t == "bulleted_list_item":
        return f"  - {txt}"
    if t == "to_do":
        mark = "☑" if data.get("checked") else "☐"
        return f"  {mark} {txt}"
    if t == "callout":
        return f"  💡 {txt}"
    return txt


def main():
    api_key = os.getenv("NOTION_API_KEY")
    database_id = os.getenv("NOTION_DATABASE_ID")
    if not api_key or not database_id:
        print("缺少 NOTION_API_KEY / NOTION_DATABASE_ID")
        return

    notion = Client(auth=api_key)
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")

    resp = notion.databases.query(
        database_id=database_id,
        filter={"and": [
            {"property": "采集日期", "date": {"on_or_after": today}},
            {"property": "内容阶段", "select": {"equals": STAGE_TOPIC}},
        ]},
    )
    pages = resp.get("results", [])
    if not pages:
        print(f"今天（{today}）还没有选题卡。先跑 python3 main.py 生成。")
        return

    print(f"=== 今天（{today}）共 {len(pages)} 张选题卡 ===")
    for page in pages:
        title_prop = page.get("properties", {}).get("爆款标题", {}).get("title", [])
        title = _rich(title_prop)
        print(f"\n{'='*50}\n{title}\n{'='*50}")
        children = notion.blocks.children.list(page["id"]).get("results", [])
        for b in children:
            line = _block_text(b)
            if line:
                print(line)


if __name__ == "__main__":
    main()
