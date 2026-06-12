"""
每日选题官模块

Step 1.5 — 选题卡 ``select_topic_cards()``
    输入当天素材简报，先把讨论同一事件的条目聚类合并，再结合热度信号
    （多平台同现、互动数据、评分）选出 1-3 张「今日选题卡」。

    选题卡不是摘要，而是行动指引：每张卡回答「今天写什么、用什么形式、
    第一步亲手做什么」，并为小红书 / 公众号 / 视频号分别给出钩子写法。

环境变量：
- TOPIC_CARDS_MAX   可选，每日选题卡上限（默认 3，设 0 关闭选题环节）
"""

from __future__ import annotations

import logging
import os
from datetime import date

from openai import OpenAI

from modules.ai_processor import (
    MINIMAX_MODEL,
    _parse_ai_response,
    _resolve_minimax_base_url,
    _truncate,
)

logger = logging.getLogger(__name__)

# 三平台吃法受控词表
CONTENT_FORMATS = ["小红书快讯", "公众号实测", "视频号"]

TOPIC_SYSTEM_PROMPT = f"""\
你是一位中文 AI 自媒体的选题主编。创作者是一个人运营三个号：
- 小红书：每天 1 条图文（快讯卡片或实测拆条）
- 公众号：每周 2-3 篇实测长文（亲手跑工具 + 过程截图 + 真实感受）
- 视频号：每周 1 条口播视频（只投给当周最确定的选题）

每天你会收到当日素材简报（已评分），你的任务**不是做摘要**，而是回答三个问题：
今天写什么、用什么形式、创作者第一步亲手做什么。

## 选题方法

1. **先聚类**：讨论同一事件 / 同一项目的条目合并成一个选题。同一件事在多个
   平台（Twitter + GitHub + HN）同时出现，是最强的选题信号。
2. **再排序**，依据四个维度：
   - 热度窗口：今天不写是不是就过期了（发布 / 刷屏类事件窗口约 48 小时）
   - 故事性：有没有冲突、反差、具体的人和后果（事故、争议、翻车都是好故事）
   - 可实测性：创作者能不能亲手跑起来、截到图（能实测的选题优先级显著更高）
   - 受众匹配：关心 AI 的入门读者和独立开发者是否在乎
3. **宁缺毋滥**：平淡的日子输出 1 张卡甚至建议「今天只发盘点」也可以，
   不要硬凑满上限。纯库存类、信息待补充类条目不配成卡。

## 形式判断（每张卡选 1-3 个）

- 小红书快讯：当天就发，结论前置 + 大白话，几乎所有入选选题都配
- 公众号实测：只给可实测、值得花 2-3 小时深挖的选题
- 视频号：只给当天故事性最强 / 演示效果最好的 1 个选题，没有就不给

## 写作原则（必须遵守）

1. 不使用「颠覆 / 革命 / 震惊 / 必看 / 月入过万 / 财富密码」等夸张词。
2. 不编造数字；原文没有的数据不写。
3. 钩子可以有情绪、有悬念，但必须能被原文事实支撑。
4. 待办清单必须具体到动作（装什么、跑什么、截什么图），不写「深入研究」这种空话。
"""


def select_topic_cards(briefs: list[dict], recent_titles: list[str] | None = None) -> list[dict]:
    """从当日素材简报中选出 Top N 选题卡。返回已解析并补全来源引用的卡片列表。

    Args:
        briefs: 今日素材简报列表。
        recent_titles: 最近几天已出过的选题卡标题，选题官会避免重复
            （除非该事件有重大新进展）。
    """
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    max_cards = max(1, int(os.getenv("TOPIC_CARDS_MAX", "3")))
    if not briefs:
        return []

    base_url = _resolve_minimax_base_url(api_key)
    client = OpenAI(api_key=api_key, base_url=base_url)

    user_prompt = (
        f"以下是今天（{date.today().isoformat()}）的 {len(briefs)} 条素材简报：\n\n"
        f"{_format_briefs_for_prompt(briefs)}\n\n"
    )
    if recent_titles:
        recent_block = "\n".join(f"- {t}" for t in recent_titles)
        user_prompt += (
            f"## 最近几天已出过的选题（避免重复；除非今天有重大新进展才允许跟进，"
            f"且卡内说明新进展是什么）\n{recent_block}\n\n"
        )
    user_prompt += _build_topic_instruction(max_cards)

    logger.info("调用 MiniMax %s（每日选题官）：%d 条素材 → 最多 %d 张选题卡",
                MINIMAX_MODEL, len(briefs), max_cards)
    response = client.chat.completions.create(
        model=MINIMAX_MODEL,
        messages=[
            {"role": "system", "content": TOPIC_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.6,
        max_tokens=8192,
    )
    raw_output = response.choices[0].message.content.strip()
    logger.debug("MiniMax 选题官原始输出:\n%s", raw_output)

    parsed = _parse_ai_response(raw_output)
    cards = _normalize_cards(parsed, briefs, max_cards)
    logger.info("选题完成：%d 张选题卡", len(cards))
    return cards


def _format_briefs_for_prompt(briefs: list[dict]) -> str:
    blocks: list[str] = []
    for i, b in enumerate(briefs, 1):
        lines = [
            f"【条目 {i}】[{b.get('source_label', '')}] 评分 {b.get('selection_score', '—')}",
            f"标题：{b.get('title', '')}",
        ]
        summary = (b.get("one_line_summary") or "").strip()
        if summary:
            lines.append(f"摘要：{summary}")
        signals = b.get("selection_signals") or []
        if signals:
            sig = ", ".join(signals) if isinstance(signals, list) else str(signals)
            lines.append(f"信号：{sig}")
        metrics = (b.get("metrics_inline") or "").strip()
        if metrics:
            lines.append(f"互动：{metrics}")
        related = (b.get("related_items_text") or "").strip()
        if related:
            lines.append(f"关联：{_truncate(related, 120)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _build_topic_instruction(max_cards: int) -> str:
    formats = " / ".join(CONTENT_FORMATS)
    return (
        f"请先聚类，再选出今天最值得写的选题，**最多 {max_cards} 张卡**（可以更少）。\n"
        f"⚠️ `formats` 从「{formats}」中选 1-3 个。\n"
        f"⚠️ `source_indexes` 填该选题涉及的所有条目编号（聚类结果）。\n"
        f"⚠️ `todo_list` 给 2-4 条创作者今天要亲手做的动作，每条 ≤ 40 字；"
        f"提及来源时写名称（如「HN 道歉帖」），不要写条目编号。\n"
        f"⚠️ 不建议做视频时 `video_hook` 填 null。\n\n"
        f"请严格按以下 JSON 数组格式返回，不要附加 markdown 或额外文字。\n"
        f"重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "priority": 1,\n'
        '    "card_title": "≤25字选题名",\n'
        '    "event_summary": "≤80字这件事是什么",\n'
        '    "heat_window": "为什么是今天写：热度信号 + 时间窗口判断，≤60字",\n'
        '    "source_indexes": [3, 7],\n'
        f'    "formats": ["{CONTENT_FORMATS[0]}"],\n'
        '    "xhs_hook": "小红书封面标题：大白话带情绪 ≤20字",\n'
        '    "wechat_hook": "公众号标题：信息量+好奇缺口 ≤30字",\n'
        '    "video_hook": "视频号前3秒口播钩子 ≤20字，或 null",\n'
        '    "todo_list": ["动作1", "动作2"],\n'
        '    "first_line": "建议的正文第一句 ≤40字"\n'
        "  }\n"
        "]"
    )


def _normalize_cards(parsed: list[dict], briefs: list[dict], max_cards: int) -> list[dict]:
    """校验 LLM 输出并把 source_indexes 解析成可写入 Notion 的来源引用。"""
    cards: list[dict] = []
    for raw in parsed[:max_cards]:
        if not isinstance(raw, dict):
            continue
        title = (raw.get("card_title") or "").strip()
        if not title:
            continue

        formats = [f for f in (raw.get("formats") or []) if f in CONTENT_FORMATS]
        if not formats:
            formats = [CONTENT_FORMATS[0]]

        refs: list[dict] = []
        for ri in raw.get("source_indexes") or []:
            try:
                idx = int(ri) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(briefs):
                b = briefs[idx]
                refs.append({
                    "title": b.get("title", ""),
                    "url": b.get("original_url", ""),
                    "source_label": b.get("source_label", ""),
                })

        todo_list = [t.strip() for t in (raw.get("todo_list") or [])
                     if isinstance(t, str) and t.strip()]

        video_hook = raw.get("video_hook")
        if not isinstance(video_hook, str) or video_hook.strip().lower() in ("", "null", "无"):
            video_hook = ""

        cards.append({
            "priority": len(cards) + 1,
            "card_title": _truncate(title, 40),
            "event_summary": (raw.get("event_summary") or "").strip(),
            "heat_window": (raw.get("heat_window") or "").strip(),
            "formats": formats,
            "xhs_hook": (raw.get("xhs_hook") or "").strip(),
            "wechat_hook": (raw.get("wechat_hook") or "").strip(),
            "video_hook": video_hook.strip(),
            "todo_list": todo_list,
            "first_line": (raw.get("first_line") or "").strip(),
            "source_refs": refs,
        })
    return cards
