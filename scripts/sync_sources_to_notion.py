"""
把 Twitter List 信源名单分类写进 Notion 页面「信源名单」。
只写入指定页面，不碰内容数据库。
"""

from __future__ import annotations

import json
import os

from dotenv import load_dotenv
from notion_client import Client

load_dotenv()

PAGE_ID = "d1c38e09169f4360ae0e724febe911e7"
UPDATED = "2026-06-15"

# 分类：handle -> 归类（按当前 45 人手工归类）
CATEGORY = {
    "官方 / 实验室": ["OpenAI", "OpenAIDevs", "AnthropicAI", "GoogleDeepMind",
                  "GoogleAI", "AIatMeta", "huggingface"],
    "行业领袖 / 学者": ["geoffreyhinton", "ylecun", "AndrewYNg", "drfeifei",
                  "ilyasut", "karpathy", "gdb", "sama", "elonmusk",
                  "DrJimFan", "AmandaAskell", "lexfridman"],
    "研究 / 工程 / Prompt": ["_akhaliq", "goodside", "simonw", "swyx"],
    "中文 AI 圈": ["Khazix0918", "op7418", "dotey", "vista8", "nateleex",
               "FinanceYF5", "onenewbite", "AI_Jasonyu", "wangray",
               "bourneliu66", "tualatrix", "iamluokai", "JefferyTatsuya"],
    "独立开发 / 出海": ["levelsio", "tdinh_me", "arvidkahl", "randyloop",
                  "dannypostma", "steipete", "moltbook"],
    "待确认 / 新发现": ["lydiahallie", "StephanieLink_X"],
}

# 建议补充的一手爆料源（仅写入名单文档，加进 List 需用户在 X 上操作）
RECOMMEND = [
    ("@elder_plinius", "Pliny — 越狱 / 泄露系统 prompt 代表人物（如 Fable 5 轻量版那类）"),
    ("@btibor91", "Tibor Blaho — 专扒各家未发布功能 / 内部邮件（Claude 要身份证那类爆料源）"),
    ("@testingcatalog", "新功能抢先实测 / 截图"),
    ("@alexalbert__", "Alex Albert — Anthropic 开发者关系，Claude 动态第一口径"),
    ("@rowancheung", "Rowan Cheung — The Rundown AI，每日高质量 AI 资讯聚合"),
]


def _h2(text):
    return {"object": "block", "type": "heading_2",
            "heading_2": {"rich_text": [{"text": {"content": text}}]}}


def _h3(text):
    return {"object": "block", "type": "heading_3",
            "heading_3": {"rich_text": [{"text": {"content": text}}]}}


def _p(text):
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": [{"text": {"content": text}}]}}


def _bullet(text):
    return {"object": "block", "type": "bulleted_list_item",
            "bulleted_list_item": {"rich_text": [{"text": {"content": text[:1900]}}]}}


def main():
    members = json.load(open("/tmp/list_members.json", encoding="utf-8"))
    by_handle = {m["handle"].lower(): m for m in members}

    blocks = [
        _p(f"更新日期：{UPDATED}　｜　Twitter List 实际成员 {len(members)} 人。"
           f"本页由脚本 scripts/sync_sources_to_notion.py 从 List 实时同步生成。"),
    ]

    used = set()
    for cat, handles in CATEGORY.items():
        blocks.append(_h3(cat))
        for h in handles:
            m = by_handle.get(h.lower())
            if not m:
                continue
            used.add(h.lower())
            note = (m.get("note") or "").split("http")[0].strip()
            note = note[:60]
            line = f"@{m['handle']} — {m['name']}"
            if note:
                line += f"｜{note}"
            blocks.append(_bullet(line))

    # 没归到类的兜底
    leftover = [m for k, m in by_handle.items() if k not in used]
    if leftover:
        blocks.append(_h3("未归类"))
        for m in leftover:
            blocks.append(_bullet(f"@{m['handle']} — {m['name']}"))

    blocks.append(_h2("⭐ 建议补充（一手爆料 / 实测源）"))
    blocks.append(_p("加进 List 需你在 X 上手动操作；确认是本人后告诉我，我来补名片。"))
    for handle, desc in RECOMMEND:
        blocks.append(_bullet(f"{handle} — {desc}"))

    blocks.append(_h2("⚠️ 已失效 / 已移出"))
    blocks.append(_bullet("@DrJimFanchat（Jim Fan 个人号）已不在 List，主号 @DrJimFan 仍在。"))

    n = Client(auth=os.getenv("NOTION_API_KEY"))

    # 先清空页面已有内容（归档旧块），避免重复写入
    existing = n.blocks.children.list(PAGE_ID).get("results", [])
    for b in existing:
        n.blocks.delete(b["id"])
    if existing:
        print(f"  已清空旧内容 {len(existing)} 块")

    # 分批 append（Notion 单次上限 100 块）
    for i in range(0, len(blocks), 90):
        n.blocks.children.append(PAGE_ID, children=blocks[i:i + 90])
    print(f"✓ 已写入 {len(blocks)} 个块到 Notion 页面「信源名单」")


if __name__ == "__main__":
    main()
