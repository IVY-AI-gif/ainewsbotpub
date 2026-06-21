"""
AI 处理模块

两步处理流水线：

Step 1 — 素材简报 ``brief_content()``
    对全部候选条目做轻量研判（评分 + 一句话摘要 + 角度提示 + 关联检测）。
    输出写入 Notion「素材库」，供用户每日浏览、选题、标注自己的角度。

Step 2 — 深度解读 ``deep_process()``
    对用户选中的条目做完整双线解读（consumer_line + builder_line + 视频脚本）。
    如果用户标注了「我的角度」，LLM 会围绕用户角度展开。

环境变量：
- MINIMAX_API_KEY       必填
- AI_PICK_LIMIT         可选，深度解读条数（默认 5）
- BRIEF_MIN_SCORE       可选，素材简报最低入库分（默认 55；设 0 全量入库）
- MINIMAX_MODEL         可选，覆盖默认模型（默认 MiniMax-M2.7）
- MINIMAX_BASE_URL      可选，强制覆盖端点
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date
from pathlib import Path

from openai import OpenAI

from modules.sources.base import format_metrics_inline

logger = logging.getLogger(__name__)

# MiniMax 端点路由
#  - sk-cp-... (Token Plan)    → api.minimaxi.com/v1
#  - sk-api-... (按量计费)     → api.minimax.chat/v1
#  - 用错站点会返回 401 invalid api key (2049)
#  - MINIMAX_BASE_URL 环境变量可显式覆盖
MINIMAX_DEFAULT_BASE_URL_BY_PREFIX = {
    "sk-cp-": "https://api.minimaxi.com/v1",
    "sk-api-": "https://api.minimax.chat/v1",
}
MINIMAX_FALLBACK_BASE_URL = "https://api.minimaxi.com/v1"
MINIMAX_MODEL = os.getenv("MINIMAX_MODEL", "MiniMax-M2.7")


# ─────────────────────────── 受控词表 ───────────────────────────

TECH_DIRECTIONS = [
    "Agent", "推理", "RAG", "多模态", "代码智能",
    "视觉生成", "视频生成", "训练优化", "评测基准",
    "行业动态", "工具与生态", "用户痛点",
]

SELECTION_SIGNALS = [
    "原文权威", "数据点强", "反差视角",
    "复刻潜力", "商业潜力", "社区热度",
]

TARGET_AUDIENCES = ["小白副业党", "独立开发者", "两者皆可"]

VIDEO_FORMATS = ["工具教程", "行业观察", "实战案例", "其他"]


# ═══════════════════════════════════════════════════════════════
# Step 1: 素材简报
# ═══════════════════════════════════════════════════════════════

BRIEF_SYSTEM_PROMPT = f"""\
你是一位 AI 自媒体选题编辑，为面向泛 AI 爱好者 / 创作者的小红书 / 公众号 / 视频号挑选题。每天收到 30-50 条来自 Twitter / Hacker News / Product Hunt / GitHub Trending / Reddit / 官方博客 / HF Daily Papers 的候选，逐条判断：能不能做成一期有人看的选题。

## 怎么判选题价值

看命中几类钩子，命中越多分越高：
1. **能亲手玩**——能在浏览器 / App / 命令行上手的产品、模型、工具（Codex / Claude Code / MCP / Agent 等开发者向也算，只要能跑出一手结果）。
2. **有反差**——能跑出意外好 / 意外翻车 / 与预期不符的一手结果，可截图、可口播。
3. **玩法变现**——能拆出普通人可复制的 AI 搞钱 / 内容玩法。
4. **科普 / 八卦**——能讲明白的前沿科普，或可追溯的 AI 圈人物 / 事件八卦。

按来源调整重点：官方博客来源即第一手，看普通人能否上手；论文（HF Papers）按「能否科普化讲明白、有无反直觉发现」给分，只堆方法名和指标、无法转述的才低分。

## 写每条研判时守住

- 克制：不用「颠覆 / 革命 / 突破 / 震惊 / 必看 / 月入过万」这类夸张词。
- 数字只用原文给出的；推测标「（推测）」「（待验证）」；引用须能从链接追溯。
- 站泛受众视角想「这条能给爱好者 / 创作者讲出什么」，不是「对工程师意味着什么」。
- 来源平台、作者名气不直接加分。

## 每条都要输出（不筛掉任何条目）

1. `selection_score`：0-100 综合评分。
2. `selection_signals`：1-3 个入选信号，从受控词表选：{', '.join(SELECTION_SIGNALS)}
3. `tech_directions`：1-3 个技术方向，从受控词表选：{' / '.join(TECH_DIRECTIONS)}
4. `target_audience`：三选一 — 小白副业党 / 独立开发者 / 两者皆可
5. `main_title`：≤ 30 字完整标题，不断尾。
6. `one_line_summary`：≤ 60 字，只写「发生了什么」，不做解读。
7. `recommendation_reason`：≤ 40 字，「谁该看 + 为什么」。
8. `angle_hints`：2-3 个选题角度（每个 ≤ 30 字），就近覆盖不同钩子：实测反差 / 玩法变现 / 科普讲法 / 人物八卦。
9. `related_items`：讨论同一事件的条目编号列表，无则空数组。
10. `tags`：3-6 个自由标签。

深度字段（consumer_line / builder_line / video_script 等）在后续「深度解读」步骤生成，这里不输出。
"""


def brief_content(items: list[dict]) -> list[dict]:
    """Step 1：对全部候选做轻量研判。返回带评分和摘要的完整列表。"""
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    base_url = _resolve_minimax_base_url(api_key)
    items = _normalize_inputs(items)
    if not items:
        logger.warning("没有可处理的输入条目")
        return []

    logger.info("使用 MiniMax base_url=%s, model=%s", base_url, MINIMAX_MODEL)
    client = OpenAI(api_key=api_key, base_url=base_url)

    sources_context = _load_sources_context()
    # 低于此分的条目不入库：典型噪音是「信息待补充」类空仓库（40-50 分），
    # 它们只会增加每日浏览成本。需要全量入库时设 BRIEF_MIN_SCORE=0。
    min_score = int(os.getenv("BRIEF_MIN_SCORE", "55"))

    # 分批调用：一次塞几十条会让输出超过 max_tokens 被截断，整批 JSON 解析失败全部丢弃；
    # 分批后单批失败只影响该批。批内编号（original_item_index / related_items）相对各批独立。
    batch_size = max(1, int(os.getenv("BRIEF_BATCH_SIZE", "20")))
    batches = [items[i: i + batch_size] for i in range(0, len(items), batch_size)]

    results: list[dict] = []
    for bi, batch in enumerate(batches, 1):
        items_block = _format_items_for_prompt(batch)
        user_prompt = (
            f"以下是今天（{date.today().isoformat()}）从多源信息流中聚合得到的 {len(batch)} 条候选条目：\n\n"
            f"{items_block}\n\n"
        )
        if sources_context:
            user_prompt += f"## Twitter 作者名片\n{sources_context}\n\n"

        user_prompt += _build_brief_instruction()

        logger.info(
            "调用 MiniMax %s（素材简报 第 %d/%d 批）：%d 条候选",
            MINIMAX_MODEL, bi, len(batches), len(batch),
        )
        try:
            response = client.chat.completions.create(
                model=MINIMAX_MODEL,
                messages=[
                    {"role": "system", "content": BRIEF_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.5,
                max_tokens=16384,
            )
            raw_output = response.choices[0].message.content.strip()
            logger.debug("MiniMax 素材简报原始输出（第 %d 批）:\n%s", bi, raw_output)
            parsed = _parse_ai_response(raw_output)
        except Exception as e:
            logger.error("素材简报第 %d/%d 批处理失败，跳过该批: %s", bi, len(batches), e)
            continue
        results.extend(_merge_briefs_with_originals(parsed, batch, min_score))

    logger.info("素材简报完成：%d 条（最低分过滤 %d）", len(results), min_score)
    return results


def _build_brief_instruction() -> str:
    audiences = " | ".join(TARGET_AUDIENCES)
    return (
        f"请为上述**每一条**候选输出研判结果。不要筛掉低分条目。\n"
        f"⚠️ `target_audience` 严格用「{audiences}」三选一。\n"
        f"⚠️ `main_title` 必填（≤ 30 字完整句，不能断尾）。\n"
        f"⚠️ `one_line_summary` 只写事实（「发生了什么」），不做价值判断。\n"
        f"⚠️ `angle_hints` 给出 2-3 个提示性角度，不是完整解读。\n"
        f"⚠️ `related_items` 检查哪些条目在讨论同一事件，填编号列表。\n"
        f"⚠️ `tech_directions` / `selection_signals` 必须从受控词表选。\n\n"
        f"请严格按以下 JSON 数组格式返回，不要附加 markdown 或额外文字。\n"
        f"重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "original_item_index": <条目编号>,\n'
        '    "selection_score": <0-100>,\n'
        '    "selection_signals": ["..."],\n'
        '    "tech_directions": ["..."],\n'
        f'    "target_audience": "{audiences}",\n'
        '    "main_title": "≤30字完整标题",\n'
        '    "one_line_summary": "≤60字事实摘要",\n'
        '    "recommendation_reason": "≤40字推荐理由",\n'
        '    "angle_hints": ["角度1", "角度2", "角度3"],\n'
        '    "related_items": [<其他条目编号>],\n'
        '    "tags": ["...", "..."]\n'
        "  }\n"
        "]"
    )


def _merge_briefs_with_originals(
    parsed: list[dict], items: list[dict], min_score: int = 0
) -> list[dict]:
    """合并 AI 简报输出与原始条目，组装成 save_briefs_to_notion 可消费的结构。"""
    results: list[dict] = []
    for brief in parsed:
        idx_raw = brief.get("original_item_index") or 0
        try:
            idx = int(idx_raw) - 1
        except (TypeError, ValueError):
            idx = -1
        original = items[idx] if 0 <= idx < len(items) else {}

        score = _coerce_int(brief.get("selection_score"))
        if score is not None and score < min_score:
            continue

        target_audience = (brief.get("target_audience") or "").strip()
        if target_audience not in TARGET_AUDIENCES:
            target_audience = "两者皆可"

        main_title = _pick_main_title(
            ai_main_title=brief.get("main_title"),
            consumer_titles=[],
            builder={},
            original_title=original.get("title", ""),
        )

        tech_directions = _filter_controlled(brief.get("tech_directions"), TECH_DIRECTIONS)
        selection_signals = _filter_controlled(brief.get("selection_signals"), SELECTION_SIGNALS)

        angle_hints = brief.get("angle_hints") or []
        if isinstance(angle_hints, list):
            angle_hints_str = "\n".join(f"• {h}" for h in angle_hints if isinstance(h, str))
        else:
            angle_hints_str = str(angle_hints)

        related_items = brief.get("related_items") or []
        related_str = ""
        if isinstance(related_items, list) and related_items:
            related_titles = []
            for ri in related_items:
                try:
                    ri_idx = int(ri) - 1
                    if 0 <= ri_idx < len(items) and ri_idx != idx:
                        rt = items[ri_idx].get("title", f"条目{ri}")
                        rs = items[ri_idx].get("source_label", "")
                        related_titles.append(f"[{rs}] {_truncate(rt, 40)}")
                except (TypeError, ValueError):
                    continue
            if related_titles:
                related_str = "\n".join(related_titles)

        metrics = original.get("metrics", {}) or {}
        results.append({
            "title": main_title,
            "one_line_summary": (brief.get("one_line_summary") or "").strip(),
            "angle_hints": angle_hints_str,
            "recommendation_reason": (brief.get("recommendation_reason") or "").strip(),
            "target_audience": target_audience,
            "selection_score": score,
            "selection_signals": selection_signals,
            "tech_directions": tech_directions,
            "tags": brief.get("tags", []),
            "related_items_text": related_str,
            "source": original.get("source", ""),
            "source_label": original.get("source_label", ""),
            "original_text": original.get("text", ""),
            "original_url": original.get("url", ""),
            "original_author": _format_author(original),
            "metrics": metrics,
            "quoted_text": original.get("quoted_text", ""),
            "quoted_author": original.get("quoted_author", ""),
        })
    return results


# ═══════════════════════════════════════════════════════════════
# Step 2: 深度解读
# ═══════════════════════════════════════════════════════════════

DEEP_SYSTEM_PROMPT = f"""\
你是一位 AI 自媒体选题编辑。用户从今日素材里选中了若干条，要把它们做成小红书 / 公众号 / 视频号能用的深度内容。

## 写的时候守住

- 克制：不用「颠覆 / 革命 / 突破 / 震惊 / 必看 / 月入过万 / 财富密码 / 领先同行 X 个月」这类夸张词。
- 数字只用原文给出的；没有数据时热度用定性表述（「讨论较多」「小范围传播」），不编「外网炸了」这类。
- 推测标「（推测）」「（待验证）」；引用的工具 / 数据 / 项目须能从链接追溯。
- 站泛受众视角想「这条能给爱好者 / 创作者讲出什么」，不只是复述原文。
- 来源平台、作者名气不直接加分。

## 用户角度优先

用户若标了「我的角度」，围绕它展开——这是内容差异化的核心。没标就按你的判断选最有看点的切入点。

## 要输出的内容

### 1. 反差角度
`anti_conventional_angle`：1-2 句指出大众 / 媒体不会立刻提到的视角；用户标了角度就围绕它深化。

### 2. 推荐理由
`recommendation_reason`：30-60 字，「谁该看 + 看完能得到什么」。

### 3. 双线内容

#### 入门读者线（consumer_line，target_audience ∈ {{小白副业党, 两者皆可}} 时必填）

- `titles`：3 个备选标题，每个 ≤ 20 字，至少 1 个体现反差角度。
- `context`：50-150 字背景。
- `core_takeaway`：一句话核心要点。
- `practical_application`：≤ 300 字实操建议，写成正常段落。
- `discussion_prompt`：一句开放式问题（不用「评论区扣 1」话术）。
- `image_prompts`：3-4 个配图 prompt，图 1 标「封面图：」；原文截图更合适时末尾标「⚠️建议用原文截图替代」并说明截什么。

#### 独立开发者线（builder_line，target_audience ∈ {{独立开发者, 两者皆可}} 时必填）

- `opportunity`：这件事开出了什么新口子，可证伪。
- `user_pain`：谁 + 什么问题 + 量级 + 替代方案缺陷。
- `replication_path`：复刻路径（技术栈 + MVP + 关键风险）。
- `differentiation`：差异化切入点。
- `business_model`：可能的商业模式，估不出填「待验证」。
- `next_action`：今晚就能动手的 1 条验证动作。

### 4. 视频判断
- `video_suitable`：是 / 否
- `video_format`：{' / '.join(VIDEO_FORMATS)}
- `video_hook`：≤ 20 字开场文案
- `video_script`：video_suitable=是 时必填，6 段式，每段标时间，口语化。

### 5. 标签更新
`tags`：在已有标签上补到 3-6 个。
"""


def deep_process(selected_items: list[dict]) -> list[dict]:
    """Step 2：对用户选中的条目做完整深度解读。

    Args:
        selected_items: 从 Notion 读取的选中条目列表，每条包含：
            - page_id: Notion 页面 ID
            - title, original_text, original_url, original_author
            - one_line_summary, angle_hints, recommendation_reason
            - selection_score, selection_signals, tech_directions
            - target_audience
            - user_angle: 用户标注的角度（可能为空）
            - related_items_text: 关联条目摘要

    Returns:
        深度解读结果列表，每条包含 page_id + 双线解读内容。
    """
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    if not selected_items:
        logger.info("没有待深度解读的条目")
        return []

    base_url = _resolve_minimax_base_url(api_key)
    client = OpenAI(api_key=api_key, base_url=base_url)

    # 深度解读单条输出很长（双线 + 视频脚本），小批处理避免输出被 max_tokens 截断
    batch_size = max(1, int(os.getenv("DEEP_BATCH_SIZE", "3")))
    batches = [selected_items[i: i + batch_size] for i in range(0, len(selected_items), batch_size)]

    results: list[dict] = []
    for bi, batch in enumerate(batches, 1):
        items_block = _format_selected_for_prompt(batch)
        user_prompt = (
            f"以下是用户从今日素材中选出的 {len(batch)} 条待深度解读的条目：\n\n"
            f"{items_block}\n\n"
        )
        user_prompt += _build_deep_instruction(len(batch))

        logger.info(
            "调用 MiniMax %s（深度解读 第 %d/%d 批）：%d 条",
            MINIMAX_MODEL, bi, len(batches), len(batch),
        )
        try:
            response = client.chat.completions.create(
                model=MINIMAX_MODEL,
                messages=[
                    {"role": "system", "content": DEEP_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.6,
                max_tokens=16384,
            )
            raw_output = response.choices[0].message.content.strip()
            logger.debug("MiniMax 深度解读原始输出（第 %d 批）:\n%s", bi, raw_output)
            parsed = _parse_ai_response(raw_output)
        except Exception as e:
            logger.error("深度解读第 %d/%d 批处理失败，跳过该批: %s", bi, len(batches), e)
            continue
        results.extend(_merge_deep_with_selected(parsed, batch))

    logger.info("深度解读完成：%d 条", len(results))
    return results


def _format_selected_for_prompt(selected_items: list[dict]) -> str:
    """把选中条目格式化成 prompt 段，附带用户批注和关联上下文。"""
    blocks: list[str] = []
    for i, item in enumerate(selected_items, 1):
        lines = [
            f"【条目 {i}】",
            f"标题：{item.get('title', '')}",
            f"一句话摘要：{item.get('one_line_summary', '')}",
        ]
        original_text = (item.get("original_text") or "").strip()
        if original_text:
            lines.append(f"原文：{_truncate(original_text, 1200)}")
        if item.get("original_url"):
            lines.append(f"链接：{item['original_url']}")
        if item.get("original_author"):
            lines.append(f"作者：{item['original_author']}")

        ta = item.get("target_audience", "")
        if ta:
            lines.append(f"适合人群：{ta}")

        score = item.get("selection_score")
        if score is not None:
            lines.append(f"评分：{score}")

        signals = item.get("selection_signals")
        if signals:
            sig_str = ", ".join(signals) if isinstance(signals, list) else str(signals)
            lines.append(f"入选信号：{sig_str}")

        angle_hints = item.get("angle_hints", "")
        if angle_hints:
            lines.append(f"角度提示：\n{angle_hints}")

        user_angle = (item.get("user_angle") or "").strip()
        if user_angle:
            lines.append(f"⭐ 用户角度：「{user_angle}」")

        related = item.get("related_items_text", "")
        if related:
            lines.append(f"关联讨论：\n{related}")

        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks)


def _build_deep_instruction(count: int) -> str:
    audiences = " | ".join(TARGET_AUDIENCES)
    return (
        f"请为以上 {count} 条做深度解读。\n"
        f"⚠️ 如果用户标注了「用户角度」，围绕用户角度展开，这是内容差异化的核心。\n"
        f"⚠️ `target_audience` 严格用「{audiences}」三选一。\n"
        f"⚠️ 不需要生成的线请填 null，不要省略字段。\n"
        f"⚠️ `video_suitable=是` 时 `video_script` 必须完整 6 段。\n\n"
        f"请严格按以下 JSON 数组格式返回：\n"
        f"重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "index": 1,\n'
        '    "anti_conventional_angle": "...",\n'
        '    "recommendation_reason": "30-60字完整推荐理由",\n'
        '    "consumer_line": {\n'
        '      "titles": ["≤20字标题1", "≤20字标题2", "≤20字标题3"],\n'
        '      "context": "...",\n'
        '      "core_takeaway": "...",\n'
        '      "practical_application": "...",\n'
        '      "discussion_prompt": "...",\n'
        '      "image_prompts": ["封面图：...", "...", "..."]\n'
        "    },\n"
        '    "builder_line": {\n'
        '      "opportunity": "...",\n'
        '      "user_pain": "...",\n'
        '      "replication_path": "...",\n'
        '      "differentiation": "...",\n'
        '      "business_model": "...",\n'
        '      "next_action": "..."\n'
        "    },\n"
        '    "video_suitable": "是 | 否",\n'
        '    "video_format": "工具教程 | 行业观察 | 实战案例 | 其他",\n'
        '    "video_hook": "...",\n'
        '    "video_script": "①...②...③...④...⑤...⑥...",\n'
        '    "tags": ["...", "..."]\n'
        "  }\n"
        "]"
    )


def _merge_deep_with_selected(parsed: list[dict], selected: list[dict]) -> list[dict]:
    """合并深度解读输出与选中条目，保留 page_id 以便回写 Notion。"""
    results: list[dict] = []
    for i, deep in enumerate(parsed):
        idx = i
        if idx >= len(selected):
            break
        sel = selected[idx]

        consumer = deep.get("consumer_line") or {}
        builder = deep.get("builder_line") or {}

        titles = (consumer.get("titles") if isinstance(consumer, dict) else []) or []
        alt_titles = " / ".join(titles[1:]) if len(titles) > 1 else ""

        body_consumer = _build_consumer_body(consumer, alt_titles) if isinstance(consumer, dict) and consumer else ""
        body_builder = _build_builder_body(builder) if isinstance(builder, dict) and builder else ""

        image_prompts_raw = consumer.get("image_prompts") if isinstance(consumer, dict) else None
        if isinstance(image_prompts_raw, list):
            image_prompt = "\n\n".join(f"【图{j+1}】{p}" for j, p in enumerate(image_prompts_raw) if p)
        else:
            image_prompt = image_prompts_raw or ""

        results.append({
            "page_id": sel.get("page_id"),
            "title": sel.get("title", ""),
            "anti_conventional_angle": deep.get("anti_conventional_angle", ""),
            "recommendation_reason": deep.get("recommendation_reason", sel.get("recommendation_reason", "")),
            "body_consumer": body_consumer,
            "body_builder": body_builder,
            "body": _compose_combined_body(body_consumer, body_builder),
            "image_prompt": image_prompt,
            "video_suitable": deep.get("video_suitable", ""),
            "video_format": deep.get("video_format", ""),
            "video_hook": deep.get("video_hook", ""),
            "video_script": deep.get("video_script", ""),
            "tags": deep.get("tags", sel.get("tags", [])),
            "target_audience": sel.get("target_audience", ""),
        })
    return results


# ═══════════════════════════════════════════════════════════════
# 兼容旧流程：一步到位（保留备用）
# ═══════════════════════════════════════════════════════════════

SYSTEM_PROMPT = f"""\
你是一位 AI 自媒体选题编辑，为面向泛 AI 爱好者 / 创作者的小红书 / 公众号 / 视频号挑选题。每天会拿到 30-50 条来自 Twitter / Hacker News / Product Hunt / GitHub Trending / Reddit 的混合候选条目，需要从中筛出最有价值的 N 条，并为每条生成入门读者与独立开发者两条解读，以及可选的视频脚本。

## 核心原则（务必遵守）

1. **保持克制**：不使用"颠覆 / 革命 / 突破 / 震惊 / 必看 / 月入过万 / 财富密码 / 领先同行 X 个月"等夸张词。
2. **不编造数字**：不写原文未给出的具体数字（如"省 30%"、"日省几十美元"、"准确率提升 5 倍"）。原文没有数据时，热度用定性表述（"讨论较多"、"小范围传播"），不编造"外网炸了"、"极客圈疯传"。
3. **不确定显式标注**：推测性判断必须以 "（推测）" 或 "（待验证）" 标注。
4. **可验证**：引用的工具 / 数据 / 项目必须能从原文链接追溯。
5. **泛受众视角**：解读的重点是"这条能给爱好者 / 创作者讲出什么"，而不是简单复述原文。
6. **平台中立**：来源平台 / 作者名气不直接加分；互动数据仅作热度参考。

## 处理步骤

### 步骤 1：评分与筛选
对每条候选给一个 0-100 的 `selection_score`，并标 1-3 个 `selection_signals`：
{', '.join(SELECTION_SIGNALS)}

含义：
- 原文权威：来自一线团队 / 顶级机构 / 知名开发者本人
- 数据点强：原文给出了具体可验证的数据 / 实验结果
- 反差视角：与主流叙事相反，有"陌生化"价值
- 复刻潜力：技术路径清晰，可单人或小团队实现
- 商业潜力：能拆出明确的商业机会 / 变现路径
- 社区热度：在专业社区有显著讨论

只保留得分最高的 N 条；其余条目不输出。

### 步骤 2：技术方向（multi_select，1-3 个）
`tech_directions` 必须从下列受控词表中选：
{' / '.join(TECH_DIRECTIONS)}

### 步骤 3：判定受众
`target_audience` 三选一：
- `小白副业党`：关心 AI 但不写代码的入门读者（产品 / 运营 / 创业 / 自媒体）
- `独立开发者`：偏极客 / 小团队 / 工程导向
- `两者皆可`：两条线都能撑起高价值解读

### 步骤 4：找角度（质量核心）
`anti_conventional_angle`：1-2 句指出大众 / 媒体不会立刻提到的视角。可选切入点：真正的赢家与输家、一年后的衍生影响、已被验证的反例、被忽略的代价。不要写"这工具很厉害大家快用"这种平庸结论。

### 步骤 5：推荐理由
`recommendation_reason`：30-60 字一句话，说明"谁应该看 + 看完能得到一个什么具体认知或动作"。不写"涨知识"、"领先同行 X 个月"这类空话。

### 步骤 6：主标题
`main_title`：本条的主标题，落到 Notion 数据库的 title 字段。要求：
- 长度 ≤ 30 字（含 emoji 和标点）
- 一句完整的话，**不能在中途断开**（如「某项目证明了……」必须把后半句写完）
- 客观描述本条信息的核心事实或视角；语气克制
- 不用"颠覆 / 必看 / 月入过万 / 领先同行 X 个月"等夸张词
- 不论 `target_audience` 是什么，**始终必填**（独立开发者类条目也要有 main_title）

### 步骤 7：双线内容

#### 入门读者线（consumer_line，当 target_audience ∈ {{小白副业党, 两者皆可}} 时必填）

- `titles`：3 个备选小红书 / 公众号短图文标题，每个 ≤ 20 字（含 emoji 和标点），**至少 1 个体现反差角度**。这是给前端发布平台用的，与 `main_title` 互补。语气克制，不堆砌 emoji，不用"颠覆 / 月入过万 / 必看 / 震惊"等词。
- `context`：50-150 字，把原文背景和关键信息讲清楚。允许引用原文给出的数据，**不编造数据**。
- `core_takeaway`：一句话讲清"这件事最关键的一点是什么"。
- `practical_application`：1-2 段（≤ 300 字），给关心 AI 的非开发者读者一个具体可执行建议（试用某个工具 / 关注某个动态 / 调整某种工作流）。写成正常段落，不要"1-2-3 保姆级 SOP"。
- `discussion_prompt`：一句开放式问题引导评论（不要"评论区扣 1"这类话术）。
- `image_prompts`：3-4 个配图 prompt（每个 50-80 字，含「场景 + 风格 + 主体」）。图 1 开头标注「封面图：」。如果原文截图更合适，prompt 末尾标注「⚠️建议用原文截图替代」并说明截图什么。

#### 独立开发者线（builder_line，当 target_audience ∈ {{独立开发者, 两者皆可}} 时必填）

- `opportunity`：商业机会洞察。一段话讲清"这件事开出了什么新口子"，可证伪、不空喊。
- `user_pain`：用户痛点定位，格式「谁（具体人群）+ 遇到什么问题 + 量级或频率 + 当前替代方案缺陷」。
- `replication_path`：复刻 / 二次开发路径（技术栈选择 + MVP 范围 + 关键风险）。
- `differentiation`：差异化建议（垂直人群 / 本地化 / 隐私 / 价格 / 集成 等切入点）。
- `business_model`：可能的商业模式（订阅 / 买断 / API / 广告 / B2B 等）。可估算时给出量级参考；估算不出时填「待验证」。
- `next_action`：1 条今晚就能动手的验证动作（如「在 r/SideProject 发问卷」、「fork 仓库换 UI 跑 demo」）。

### 步骤 8：视频判断
判断是否适合做 3-8 分钟中视频（有可演示工具 / 有可操作步骤 / 有趋势可解读）。输出：
- `video_suitable`：是 / 否
- `video_format`：{' / '.join(VIDEO_FORMATS)}
- `video_hook`：开场前 3 秒文案，20 字内
- `video_script`：当 video_suitable=是 时必填，6 段式，每段标注预估时间，口播稿口语化：
  ①开场钩子(0:00-0:15) ②背景铺垫(0:15-1:00) ③实战演示(1:00-4:00) ④效果对比(4:00-5:00) ⑤应用场景(5:00-6:00) ⑥总结CTA(6:00-6:30)

### 步骤 9：标签
`tags` 3-6 个自由标签，覆盖：主题 + 公司或产品 + 内容类型。优先复用候选条目中已出现的标签，避免无限新增近义词。
"""


def process_content(items: list[dict]) -> list[dict]:
    """兼容旧流程：一步到位完成评分 + 双线解读。"""
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    base_url = _resolve_minimax_base_url(api_key)
    pick_limit = int(os.getenv("AI_PICK_LIMIT", "5"))
    items = _normalize_inputs(items)

    if not items:
        logger.warning("没有可处理的输入条目")
        return []

    logger.info("使用 MiniMax base_url=%s, model=%s", base_url, MINIMAX_MODEL)
    client = OpenAI(api_key=api_key, base_url=base_url)

    items_block = _format_items_for_prompt(items)
    sources_context = _load_sources_context()

    user_prompt = (
        f"以下是今天（{date.today().isoformat()}）从多源信息流中聚合得到的 {len(items)} 条候选条目（已统一格式）：\n\n"
        f"{items_block}\n\n"
    )
    if sources_context:
        user_prompt += f"## Twitter 作者名片（仅供理解作者背景；其他平台直接用条目内字段）\n{sources_context}\n\n"

    user_prompt += _build_task_instruction(pick_limit)

    logger.info("调用 MiniMax %s：候选 %d 条 → 期望挑出 %d 条", MINIMAX_MODEL, len(items), pick_limit)
    response = client.chat.completions.create(
        model=MINIMAX_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.6,
        max_tokens=16384,
    )

    raw_output = response.choices[0].message.content.strip()
    logger.debug("MiniMax 原始输出:\n%s", raw_output)

    parsed = _parse_ai_response(raw_output)
    results = _merge_with_originals(parsed, items)
    logger.info("AI 处理完成，生成 %d 条结构化结果", len(results))
    return results


# ─────────────────────────── 私有辅助 ───────────────────────────

def _resolve_minimax_base_url(api_key: str) -> str:
    """根据 API Key 前缀推断 base URL；MINIMAX_BASE_URL 环境变量可强制覆盖。"""
    explicit = os.getenv("MINIMAX_BASE_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    for prefix, url in MINIMAX_DEFAULT_BASE_URL_BY_PREFIX.items():
        if api_key.startswith(prefix):
            return url
    return MINIMAX_FALLBACK_BASE_URL


def _build_task_instruction(pick_limit: int) -> str:
    audiences = " | ".join(TARGET_AUDIENCES)
    tech_list = json.dumps(TECH_DIRECTIONS[:2], ensure_ascii=False)
    signal_list = json.dumps(SELECTION_SIGNALS[:2], ensure_ascii=False)
    return (
        f"请按 System Prompt 的 9 步法处理。\n"
        f"⚠️ 最终保留 {pick_limit} 条最高 `selection_score` 的条目。\n"
        f"⚠️ `target_audience` 严格用「{audiences}」三选一。\n"
        f"⚠️ `main_title` 必填（≤ 30 字，一句完整的话不能断尾），与 `consumer_line.titles` 互补。\n"
        f"⚠️ `tech_directions` / `selection_signals` 必须从受控词表中选；不要造新词。\n"
        f"⚠️ 不需要生成的线请填 null，不要省略字段。\n"
        f"⚠️ `video_suitable=是` 时，`video_script` 必须输出完整 6 段（①–⑥），含时间标注和口语化口播稿。\n\n"
        f"请严格按以下 JSON 数组格式返回，不要附加任何 markdown 或额外文字。\n"
        f"重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "index": 1,\n'
        '    "original_item_index": <候选条目编号>,\n'
        '    "selection_score": <0-100 整数>,\n'
        f'    "selection_signals": {signal_list},\n'
        f'    "tech_directions": {tech_list},\n'
        f'    "target_audience": "{audiences}",\n'
        '    "main_title": "≤30 字的完整标题，落到 Notion title 字段",\n'
        '    "recommendation_reason": "...",\n'
        '    "anti_conventional_angle": "...",\n'
        '    "tags": ["...", "...", "..."],\n'
        '    "consumer_line": {\n'
        '      "titles": ["≤20 字短标题1", "≤20 字短标题2", "≤20 字短标题3"],\n'
        '      "context": "...",\n'
        '      "core_takeaway": "...",\n'
        '      "practical_application": "...",\n'
        '      "discussion_prompt": "...",\n'
        '      "image_prompts": ["封面图：...", "...", "..."]\n'
        "    },\n"
        '    "builder_line": {\n'
        '      "opportunity": "...",\n'
        '      "user_pain": "...",\n'
        '      "replication_path": "...",\n'
        '      "differentiation": "...",\n'
        '      "business_model": "...",\n'
        '      "next_action": "..."\n'
        "    },\n"
        '    "video_suitable": "是 | 否",\n'
        '    "video_format": "工具教程 | 行业观察 | 实战案例 | 其他",\n'
        '    "video_hook": "...",\n'
        '    "video_script": "①...②...③...④...⑤...⑥..."\n'
        "  }\n"
        "]"
    )


def _normalize_inputs(items: list[dict]) -> list[dict]:
    """统一输入形态：未带 source/item_id 的条目按 Twitter 形态归一。"""
    normalized: list[dict] = []
    for it in items:
        if "source" in it and "item_id" in it:
            normalized.append(it)
            continue
        normalized.append({
            "source": "twitter",
            "source_label": "Twitter/X",
            "item_id": it.get("tweet_id", ""),
            "title": (it.get("text", "") or "").split("\n", 1)[0][:80],
            "text": it.get("text", ""),
            "url": it.get("url", ""),
            "author_name": it.get("author_name", ""),
            "author_handle": it.get("author_handle", ""),
            "created_at": it.get("created_at", ""),
            "metrics": {
                "like_count": it.get("like_count", 0),
                "retweet_count": it.get("retweet_count", 0),
                "reply_count": it.get("reply_count", 0),
            },
            "quoted_text": it.get("quoted_text", ""),
            "quoted_author": it.get("quoted_author", ""),
            "extra": {},
        })
    return normalized


def _format_items_for_prompt(items: list[dict]) -> str:
    """把多源条目格式化成可读 prompt 段。"""
    lines: list[str] = []
    for i, it in enumerate(items, 1):
        source_label = it.get("source_label", it.get("source", ""))
        author = it.get("author_name") or it.get("author_handle") or "—"
        handle = it.get("author_handle", "")
        author_line = f"{author}" if not handle or handle == author else f"{author} ({handle})"
        metrics_str = format_metrics_inline(it.get("metrics", {}))

        block_lines = [
            f"【条目 {i}】[{source_label}]",
            f"标题：{it.get('title', '').strip()}",
        ]
        text = (it.get("text", "") or "").strip()
        if text and text != it.get("title", "").strip():
            block_lines.append(f"正文：{_truncate(text, 800)}")
        block_lines.append(f"作者：{author_line}")
        if it.get("url"):
            block_lines.append(f"链接：{it['url']}")
        if metrics_str:
            block_lines.append(f"互动：{metrics_str}")

        quoted_text = it.get("quoted_text", "")
        if quoted_text:
            quoted_author = it.get("quoted_author") or "未知"
            block_lines.append(f"┗ 引用推文（{quoted_author}）：{_truncate(quoted_text, 400)}")

        extra = it.get("extra", {}) or {}
        extra_hints = _format_extra_hints(it.get("source", ""), extra)
        if extra_hints:
            block_lines.append(f"额外信息：{extra_hints}")

        lines.append("\n".join(block_lines))
    return "\n\n".join(lines)


def _format_extra_hints(source: str, extra: dict) -> str:
    """把每个数据源特有的字段拼成一行 hint。"""
    if not extra:
        return ""
    pairs: list[str] = []
    if source == "github":
        if extra.get("language"):
            pairs.append(f"语言={extra['language']}")
        topics = extra.get("topics") or []
        if topics:
            pairs.append(f"主题={','.join(topics[:5])}")
        if extra.get("homepage"):
            pairs.append(f"主页={extra['homepage']}")
        if extra.get("looks_commercial") is not None:
            pairs.append(f"疑似已商业化={extra['looks_commercial']}")
    elif source == "reddit":
        if extra.get("subreddit"):
            pairs.append(f"sub=r/{extra['subreddit']}")
        if extra.get("is_painpoint"):
            pairs.append("类型=用户抱怨/痛点")
        if extra.get("link_flair"):
            pairs.append(f"flair={extra['link_flair']}")
    elif source == "hackernews":
        if extra.get("is_show_hn"):
            pairs.append("类型=Show HN（新品发布）")
        elif extra.get("is_ask_hn"):
            pairs.append("类型=Ask HN（社区提问）")
        if extra.get("hn_discussion"):
            pairs.append(f"讨论={extra['hn_discussion']}")
    elif source == "producthunt":
        if extra.get("website"):
            pairs.append(f"官网={extra['website']}")
        topics = extra.get("topics") or []
        if topics:
            pairs.append(f"主题={','.join(topics[:5])}")
    elif source == "official_blogs":
        if extra.get("feed"):
            pairs.append(f"博客={extra['feed']}")
    elif source == "hf_papers":
        if extra.get("arxiv_id"):
            pairs.append(f"arXiv={extra['arxiv_id']}")
    return " | ".join(pairs)


def _load_sources_context() -> str:
    """从 config/sources.json 读取 Twitter 信源名片。"""
    sources_path = Path(__file__).resolve().parent.parent / "config" / "sources.json"
    if not sources_path.exists():
        return ""
    try:
        data = json.loads(sources_path.read_text(encoding="utf-8"))
        accounts = data.get("accounts", [])
        if not accounts:
            return ""
        lines = [f"@{a['handle']} — {a['name']}，{a.get('note', '')}" for a in accounts]
        return "\n".join(lines)
    except Exception as e:
        logger.warning("加载信源配置失败: %s", e)
        return ""


# ─────────────────────────── 响应解析 ───────────────────────────

def _parse_ai_response(raw: str) -> list[dict]:
    """从 AI 输出中提取 JSON 数组，兼容 <think>、markdown 代码块和常见格式错误。"""
    cleaned = raw.strip()
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL).strip()

    if cleaned.startswith("```"):
        first_newline = cleaned.index("\n")
        cleaned = cleaned[first_newline + 1:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

    match = re.search(r"\[.*\]", cleaned, flags=re.DOTALL)
    if match:
        cleaned = match.group(0)

    for attempt, loader in enumerate([
        lambda t: json.loads(t),
        lambda t: json.loads(t, strict=False),
        lambda t: json.loads(_repair_json(t)),
    ], 1):
        try:
            result = loader(cleaned)
            if isinstance(result, list):
                if attempt > 1:
                    logger.info("JSON 第 %d 次尝试解析成功", attempt)
                return result
        except (json.JSONDecodeError, ValueError):
            continue

    logger.error("JSON 全部解析策略失败\n原始文本前500字符: %s", cleaned[:500])
    raise ValueError("AI 返回的内容无法解析为 JSON，已尝试多种修复策略")


def _repair_json(text: str) -> str:
    """修复 LLM 输出的常见 JSON 格式错误。"""
    result: list[str] = []
    in_string = False
    i = 0
    while i < len(text):
        ch = text[i]

        if ch == '\\' and in_string and i + 1 < len(text):
            result.append(ch)
            result.append(text[i + 1])
            i += 2
            continue

        if ch == '"':
            if not in_string:
                in_string = True
                result.append(ch)
            else:
                next_meaningful = _next_non_whitespace(text, i + 1)
                if next_meaningful in ('', ',', '}', ']', ':'):
                    in_string = False
                    result.append(ch)
                else:
                    result.append('\u201c' if result[-1:] == [' '] or not result else '\u201d')
            i += 1
            continue

        if in_string and ch == '\n':
            result.append('\\n')
        elif in_string and ch == '\r':
            pass
        elif in_string and ch == '\t':
            result.append('\\t')
        else:
            result.append(ch)
        i += 1

    return ''.join(result)


def _next_non_whitespace(text: str, pos: int) -> str:
    while pos < len(text) and text[pos] in ' \t\r\n':
        pos += 1
    return text[pos] if pos < len(text) else ''


# ─────────────────────────── 合并归一化 ───────────────────────────

def _merge_with_originals(parsed: list[dict], items: list[dict]) -> list[dict]:
    """把 AI 输出与原始条目合并（兼容旧流程）。"""
    results: list[dict] = []
    for item in parsed:
        idx_raw = item.get("original_item_index") or 0
        try:
            idx = int(idx_raw) - 1
        except (TypeError, ValueError):
            idx = -1
        original = items[idx] if 0 <= idx < len(items) else {}

        target_audience = (item.get("target_audience") or "").strip()
        if target_audience not in TARGET_AUDIENCES:
            target_audience = "小白副业党"

        consumer = item.get("consumer_line") or {}
        builder = item.get("builder_line") or {}

        titles = (consumer.get("titles") if isinstance(consumer, dict) else []) or []
        main_title = _pick_main_title(
            ai_main_title=item.get("main_title"),
            consumer_titles=titles,
            builder=builder if isinstance(builder, dict) else {},
            original_title=original.get("title", ""),
        )
        alt_titles = " / ".join(titles[1:]) if len(titles) > 1 else ""

        body_consumer = _build_consumer_body(consumer, alt_titles) if isinstance(consumer, dict) and consumer else ""
        body_builder = _build_builder_body(builder) if isinstance(builder, dict) and builder else ""

        image_prompts_raw = consumer.get("image_prompts") if isinstance(consumer, dict) else None
        if isinstance(image_prompts_raw, list):
            image_prompt = "\n\n".join(f"【图{i+1}】{p}" for i, p in enumerate(image_prompts_raw) if p)
        else:
            image_prompt = image_prompts_raw or ""

        tech_directions = _filter_controlled(item.get("tech_directions"), TECH_DIRECTIONS)
        selection_signals = _filter_controlled(item.get("selection_signals"), SELECTION_SIGNALS)
        selection_score = _coerce_int(item.get("selection_score"))

        metrics = original.get("metrics", {}) or {}
        results.append({
            "title": main_title,
            "body_consumer": body_consumer,
            "body_builder": body_builder,
            "target_audience": target_audience,
            "recommendation_reason": item.get("recommendation_reason", ""),
            "anti_conventional_angle": item.get("anti_conventional_angle", ""),
            "tags": item.get("tags", []),
            "selection_score": selection_score,
            "selection_signals": selection_signals,
            "tech_directions": tech_directions,
            "body": _compose_combined_body(body_consumer, body_builder),
            "image_prompt": image_prompt,
            "video_suitable": item.get("video_suitable", ""),
            "video_format": item.get("video_format", ""),
            "video_hook": item.get("video_hook", ""),
            "video_script": item.get("video_script", ""),
            "source": original.get("source", ""),
            "source_label": original.get("source_label", ""),
            "original_text": original.get("text", ""),
            "original_url": original.get("url", ""),
            "original_author": _format_author(original),
            "metrics": metrics,
            "quoted_text": original.get("quoted_text", ""),
            "quoted_author": original.get("quoted_author", ""),
        })
    return results


# ─────────────────────────── 内容拼装 ───────────────────────────

def _build_consumer_body(c: dict, alt_titles: str) -> str:
    parts: list[str] = []
    if alt_titles:
        parts.append(f"备选标题：{alt_titles}")
    parts.extend([
        f"背景：{c.get('context', '')}",
        f"核心要点：{c.get('core_takeaway', '')}",
        f"实操建议：\n{c.get('practical_application', '')}",
        f"讨论引子：{c.get('discussion_prompt', '')}",
    ])
    return "\n\n".join(p for p in parts if p.strip() and not p.endswith("："))


def _build_builder_body(b: dict) -> str:
    parts = [
        f"商业机会：{b.get('opportunity', '')}",
        f"用户痛点：{b.get('user_pain', '')}",
        f"复刻路径：{b.get('replication_path', '')}",
        f"差异化建议：{b.get('differentiation', '')}",
        f"商业模式：{b.get('business_model', '')}",
        f"下一步动作：{b.get('next_action', '')}",
    ]
    return "\n\n".join(p for p in parts if p.strip() and not p.endswith("："))


def _compose_combined_body(body_consumer: str, body_builder: str) -> str:
    chunks: list[str] = []
    if body_consumer:
        chunks.append(body_consumer)
    if body_builder:
        chunks.append("———— 独立开发者视角 ————\n" + body_builder)
    return "\n\n".join(chunks)


def _pick_main_title(
    ai_main_title: str | None,
    consumer_titles: list,
    builder: dict,
    original_title: str,
) -> str:
    """按优先级选 main_title，避免在句子中段硬切。"""
    if isinstance(ai_main_title, str) and ai_main_title.strip():
        return ai_main_title.strip()
    if consumer_titles and isinstance(consumer_titles[0], str) and consumer_titles[0].strip():
        return consumer_titles[0].strip()
    opp = (builder.get("opportunity", "") or "").strip()
    if opp:
        sentence = _first_complete_sentence(opp, max_len=40)
        if sentence:
            return sentence
    if original_title.strip():
        return original_title.strip()
    return "（无标题）"


def _first_complete_sentence(text: str, max_len: int = 40) -> str:
    for sep in ("。", "！", "？", "\n", ". ", "; ", "；"):
        idx = text.find(sep)
        if 0 < idx <= max_len:
            return text[: idx + (1 if sep in "。！？" else 0)].strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def _format_author(original: dict) -> str:
    name = original.get("author_name", "")
    handle = original.get("author_handle", "")
    if name and handle and name != handle:
        return f"{name} {handle}".strip()
    return (name or handle or "").strip()


def _filter_controlled(values, allowed: list[str]) -> list[str]:
    if not isinstance(values, list):
        return []
    seen, out = set(), []
    for v in values:
        if not isinstance(v, str):
            continue
        v = v.strip()
        if v in allowed and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _coerce_int(value) -> int | None:
    try:
        n = int(value)
        return max(0, min(100, n))
    except (TypeError, ValueError):
        return None


def _truncate(text: str, max_len: int) -> str:
    if not text or len(text) <= max_len:
        return text or ""
    return text[: max_len - 1] + "…"
