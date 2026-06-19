"""
打印最新一批「素材」卡的完整内容(标题 + 正文 + 来源链接)。
用途:让 Claude 读到当天抓取的原始素材,用「人的口味」重新筛选题,
     而不是只看机器打分生成的选题卡。
用法:python3 scripts/今日素材.py
"""

from __future__ import annotations

import os

from dotenv import load_dotenv
from notion_client import Client

load_dotenv()

STAGE_MATERIAL = "素材"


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
    resp = notion.databases.query(
        database_id=database_id,
        filter={"property": "内容阶段", "select": {"equals": STAGE_MATERIAL}},
        sorts=[{"property": "采集日期", "direction": "descending"}],
        page_size=20,
    )
    pages = resp.get("results", [])
    if not pages:
        print("还没有素材卡。先跑 python3 main.py 生成。")
        return

    # 只保留最新一天的那一批
    def _date(p):
        d = (p.get("properties", {}).get("采集日期", {}).get("date") or {})
        return d.get("start", "")

    latest = _date(pages[0])[:10]
    batch = [p for p in pages if _date(p)[:10] == latest]

    print(f"=== 最新一批({latest})共 {len(batch)} 条素材 ===")
    for page in batch:
        title = _rich(page.get("properties", {}).get("爆款标题", {}).get("title", []))
        print(f"\n{'='*50}\n{title}\n{'='*50}")
        for b in notion.blocks.children.list(page["id"]).get("results", []):
            line = _block_text(b)
            if line:
                print(line)


if __name__ == "__main__":
    main()
