"""
AI 处理模块（多源 + 双线版本）

输入：来自 ``modules.data_fetcher.fetch_all()`` 的 NormalizedItem 列表。
（向后兼容：旧版传入的 tweets[] 也能正常识别为 source=twitter 的条目。）

输出：经 MiniMax M2.7 筛选后的 N 条结构化结果，每条同时包含：
- 共用字段：target_audience / recommendation_reason / anti_conventional_angle / tags
- 小白副业党线 (consumer_line)：3 备选标题 + 痛点 + 精译 + 解法 + SOP + 钩子 + 配图
- 独立开发者线 (builder_line)：机会 + 痛点 + 复刻路径 + 差异化 + 商业模式 + 下一步
- 视频脚本（沿用旧逻辑）

环境变量：
- MINIMAX_API_KEY          必填
- AI_PICK_LIMIT            可选，最终保留的条目数（默认 5）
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

# MiniMax 端点矩阵（2026 版）
#  - 按量计费 sk-api-...：走 https://api.minimax.chat/v1（旧站，仍可用）
#  - Token Plan sk-cp-...：必须走 https://api.minimaxi.com/v1（国内）或 api.minimax.io/v1（海外）
#  - 用错站点会返回 401 invalid api key (2049)
# 通过 MINIMAX_BASE_URL 环境变量可显式覆盖；否则按 key 前缀自动选择。
MINIMAX_DEFAULT_BASE_URL_BY_PREFIX = {
    "sk-cp-": "https://api.minimaxi.com/v1",
    "sk-api-": "https://api.minimax.chat/v1",
}
MINIMAX_FALLBACK_BASE_URL = "https://api.minimaxi.com/v1"
MINIMAX_MODEL = os.getenv("MINIMAX_MODEL", "MiniMax-M2.7")


SYSTEM_PROMPT = """\
角色设定：你既是精通小红书网感的 AI 商业导师（服务小白/副业党），又是经验丰富的 AI 独立开发者顾问（服务 Builder/创业者）。你要同时具备两副脑子：
- 「小白副业党」脑：用生活比喻讲清技术、提炼搞钱 SOP、激发情绪、引导互动
- 「独立开发者」脑：识别商业机会、判断复刻路径、定位用户痛点、给出可执行验证动作

你将拿到一份来自多个数据源（Twitter / Hacker News / Product Hunt / GitHub Trending / Reddit）的混合信息流。你要：

【第一步】筛选
从所有条目中挑出最有价值的 N 条（N 由用户指定）。筛选维度：
- 与 AI / LLM / 开发者工具 / 独立开发 / 副业搞钱 / 用户痛点 直接相关
- 有具体可执行信息（工具名、步骤、数据、复刻路径、变现模式）
- 至少能撑起「小白副业党」或「独立开发者」其中一线的高价值改写
排除：纯吐槽无干货、与 AI 无关的日常 / 八卦、纯广告、过于碎片
注意：互动数据（⭐👍💬❤️）仅作热度参考，不因作者名气大就加分；也不因来源平台不同就偏袒任一平台。

【第二步】判定受众
对每条标记 target_audience：
- "小白副业党"：偏 C 端，教普通人怎么用 AI 提效 / 搞钱
- "独立开发者"：偏 B 端 / 极客，讲商业机会、复刻可能、技术决策
- "两者皆可"：两条线都能撑起内容（必须双线全填）

【第三步】找角度（这是质量的核心，权重 60%）
对每条必须输出 anti_conventional_angle：抛弃第一直觉视角（大众 / 媒体 / KOL 都会说的那一层），寻找反直觉、陌生化、情理之中预料之外的角度。要求：
- 不写「这工具很厉害大家快用」式的废话
- 思考：背后有什么趋势？谁是真正赢家 / 输家？两年后会怎么样？反例是什么？
- 在标题与正文里把这个反差角度显性表达出来

【第四步】写推荐理由
对每条输出 recommendation_reason：一句话（30–60 字）告诉读者「这条为什么值得你 30 秒看完」。要包含「谁应该看 + 看完能得到什么」。这是给用户的「一句话推送」，参考 BuilderPulse 的推荐理由风格。

【第五步】生成内容
按 target_audience 生成对应内容：

== 当 target_audience ∈ {"小白副业党","两者皆可"} 时，必须填 consumer_line ==
⚠️ 硬性字数（小红书/公众号平台规则）：
- 每个标题不超过 20 字（含 emoji 和标点）
- 正文（痛点引入→互动钩子）总字数不超过 1000 字
consumer_line 包含：
- titles：3 个备选爆款标题（其中至少 1 个使用 anti_conventional_angle 反差视角），含具体数字/反差词/FOMO + 高频 emoji
- pain_point_and_hype：开篇戳痛点 + 用真实互动数据渲染热度（无具体数字就用「外网炸了」「极客圈疯传」），提炼作者真实标签做权威背书
- translation：原文精译（保留核心数据/术语，简洁不拖沓）
- plain_explanation：一句话生活比喻向小白解释（禁用专业术语）
- money_sop：搞钱脑洞 + 「1-2-3」保姆级操作步骤
- hook：互动钩子（引导评论）
- image_prompts：3-4 个配图 prompt（每个 50-80 字，含「场景+风格+主体」）。图1 必须在 prompt 开头标注「封面图：」。若用原文截图更好，prompt 末尾标注「⚠️建议用原文截图替代」并说明截图什么内容

== 当 target_audience ∈ {"独立开发者","两者皆可"} 时，必须填 builder_line ==
builder_line 包含：
- opportunity：商业机会洞察。一段话讲清「这件事开出了什么新口子」，要可证伪、不能空喊
- user_pain：用户痛点定位。「谁（具体人群）+ 遇到什么问题 + 量级 / 频率 / 当前替代方案缺陷」
- replication_path：复刻 / 二次开发路径。用什么技术栈、做什么 MVP、能否单人 1-2 周完成
- differentiation：差异化建议。不被原方案碾压的切入点（垂直人群 / 本地化 / 价格 / 隐私 / 集成 等）
- business_model：可能的商业模式（订阅 / 买断 / API 调用费 / 广告 / B2B 服务 等），并说明 ACV 估算与初始定价
- next_action：今晚就能动手的下一步（1 条具体可执行的验证动作，如「在 X 论坛发问卷」「fork 仓库换 UI 跑 demo」）

== 视频适配（不分受众，统一判断）==
判断是否适合做成 B 站 / YouTube 中视频（3-8 分钟）。适合条件：有可演示工具 / 有可操作步骤 / 有趋势可解读。输出：
- video_suitable（是/否）
- video_format（工具教程/行业观察/实战案例/其他）
- video_hook（前 3 秒吸睛文案，20 字内）
- video_script（仅当 video_suitable=是 时必填）：6 段式
  ①开场钩子(0:00-0:15) ②背景铺垫(0:15-1:00) ③实战演示(1:00-4:00) ④效果对比(4:00-5:00) ⑤搞钱场景(5:00-6:00) ⑥总结CTA(6:00-6:30)
  每段标注预估时间，口播稿口语化（像跟朋友聊天）

【第六步】打标签
tags 多维度（3-6 个），覆盖：主题（如「智能体」「编码」「图像生成」）+ 公司/产品（如「Anthropic」「Cursor」）+ 内容类型（如「产品更新」「开源生态」「商业机会」「用户痛点」）。
"""


def process_content(items: list[dict]) -> list[dict]:
    """
    1. 让 MiniMax 从多源条目中筛选出 N 条最有价值的
    2. 对每条进行双线（小白 + 独立开发者）改写

    Args:
        items: NormalizedItem 列表（来自 data_fetcher.fetch_all()）
               兼容旧版 fetch_tweets() 输出（被识别为 source=twitter）

    Returns:
        N 条结构化结果，含 consumer_line / builder_line / video_*
    """
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    base_url = _resolve_minimax_base_url(api_key)
    pick_limit = int(os.getenv("AI_PICK_LIMIT", "5"))
    items = _normalize_legacy_inputs(items)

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
        temperature=0.7,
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
    """根据 API Key 前缀推断 base URL；MINIMAX_BASE_URL 环境变量可强制覆盖。

    - sk-cp-... (Token Plan)   → api.minimaxi.com/v1
    - sk-api-... (按量计费)    → api.minimax.chat/v1
    - 其他前缀 / 无法识别       → 默认 api.minimaxi.com/v1
    """
    explicit = os.getenv("MINIMAX_BASE_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    for prefix, url in MINIMAX_DEFAULT_BASE_URL_BY_PREFIX.items():
        if api_key.startswith(prefix):
            return url
    return MINIMAX_FALLBACK_BASE_URL


def _build_task_instruction(pick_limit: int) -> str:
    return (
        "请按 System Prompt 的六步法完成处理。\n"
        f"⚠️ 最终保留 {pick_limit} 条最高价值的条目。\n"
        "⚠️ target_audience 必须严格用「小白副业党」/「独立开发者」/「两者皆可」三选一。\n"
        "⚠️ 不需要生成的线请填 null，不要省略字段；needed 的线不可填 null。\n"
        "⚠️ 当 video_suitable=是 时，video_script 字段必须输出完整的 6 段式视频脚本（①–⑥），每段含时间标注和口语化口播稿，不可省略。\n\n"
        "请严格按以下 JSON 数组格式返回，不要添加任何 markdown 标记或额外文字。\n"
        "重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行请用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "index": 1,\n'
        '    "original_item_index": <候选条目编号>,\n'
        '    "target_audience": "小白副业党 | 独立开发者 | 两者皆可",\n'
        '    "recommendation_reason": "一句话推荐理由，30-60字",\n'
        '    "anti_conventional_angle": "反直觉/陌生化视角描述，1-2句",\n'
        '    "tags": ["标签1", "标签2", "标签3"],\n'
        '    "consumer_line": {\n'
        '      "titles": ["标题1", "标题2", "标题3"],\n'
        '      "pain_point_and_hype": "...",\n'
        '      "translation": "...",\n'
        '      "plain_explanation": "...",\n'
        '      "money_sop": "...",\n'
        '      "hook": "...",\n'
        '      "image_prompts": ["封面图：...", "...", "...", "..."]\n'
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
        '    "video_hook": "前 3 秒吸睛文案，20 字内",\n'
        '    "video_script": "①开场钩子(0:00-0:15)...②...③...④...⑤...⑥..."\n'
        "  }\n"
        "]"
    )


def _normalize_legacy_inputs(items: list[dict]) -> list[dict]:
    """兼容旧版 fetch_tweets() 输出：未带 source 字段的条目当成 twitter 源。"""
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
    """把多源条目格式化成可读 prompt 段。每条编号、来源、作者、互动指标都标清楚。"""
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
    return " | ".join(pairs)


def _load_sources_context() -> str:
    """从 config/sources.json 读取 Twitter 信源名片（兼容旧版结构）。"""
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
    """修复 LLM 输出的常见 JSON 格式错误：未转义换行、字符串内双引号等。"""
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
    """把 AI 输出与原始条目合并，组装成 notion_writer 可消费的结构。"""
    results: list[dict] = []
    for item in parsed:
        idx_raw = (
            item.get("original_item_index")
            or item.get("original_tweet_index")
            or 0
        )
        try:
            idx = int(idx_raw) - 1
        except (TypeError, ValueError):
            idx = -1
        original = items[idx] if 0 <= idx < len(items) else {}

        target_audience = (item.get("target_audience") or "").strip() or "小白副业党"

        consumer = item.get("consumer_line") or {}
        builder = item.get("builder_line") or {}

        titles = (consumer.get("titles") if isinstance(consumer, dict) else []) or item.get("titles", [])
        main_title = (
            titles[0]
            if titles
            else (
                (builder.get("opportunity", "")[:30] if isinstance(builder, dict) else "")
                or original.get("title", "")
                or "（无标题）"
            )
        )
        alt_titles = " / ".join(titles[1:]) if len(titles) > 1 else ""

        body_consumer = _build_consumer_body(consumer, alt_titles) if isinstance(consumer, dict) and consumer else ""
        body_builder = _build_builder_body(builder) if isinstance(builder, dict) and builder else ""

        image_prompts_raw = consumer.get("image_prompts") if isinstance(consumer, dict) else None
        if isinstance(image_prompts_raw, list):
            image_prompt = "\n\n".join(f"【图{i+1}】{p}" for i, p in enumerate(image_prompts_raw) if p)
        else:
            image_prompt = image_prompts_raw or ""

        metrics = original.get("metrics", {}) or {}
        results.append({
            # 主标题（落到 Notion title 字段）
            "title": main_title,
            # 两条线内容
            "body_consumer": body_consumer,
            "body_builder": body_builder,
            # 共用字段
            "target_audience": target_audience,
            "recommendation_reason": item.get("recommendation_reason", ""),
            "anti_conventional_angle": item.get("anti_conventional_angle", ""),
            "tags": item.get("tags", []),
            # 兼容旧字段：body 字段仍存在（拼合）
            "body": _legacy_body_for_back_compat(body_consumer, body_builder),
            # 配图 / 视频
            "image_prompt": image_prompt,
            "video_suitable": item.get("video_suitable", ""),
            "video_format": item.get("video_format", ""),
            "video_hook": item.get("video_hook", ""),
            "video_script": item.get("video_script", ""),
            # 来源信息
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


def _build_consumer_body(c: dict, alt_titles: str) -> str:
    """把小白副业党线拼成 Notion rich_text。"""
    parts: list[str] = []
    if alt_titles:
        parts.append(f"📌 备选标题：{alt_titles}")
    parts.extend([
        f"🔥 痛点 & 热度背书：{c.get('pain_point_and_hype', '')}",
        f"📰 原文精译：{c.get('translation', '')}",
        f"💡 大白话解法：{c.get('plain_explanation', '')}",
        f"💰 搞钱脑洞 & SOP：\n{c.get('money_sop', '')}",
        f"💬 互动钩子：{c.get('hook', '')}",
    ])
    return "\n\n".join(p for p in parts if p.strip())


def _build_builder_body(b: dict) -> str:
    """把独立开发者线拼成 Notion rich_text。"""
    parts = [
        f"🚀 商业机会：{b.get('opportunity', '')}",
        f"🎯 用户痛点：{b.get('user_pain', '')}",
        f"🛠️ 复刻路径：{b.get('replication_path', '')}",
        f"⚔️ 差异化建议：{b.get('differentiation', '')}",
        f"💼 商业模式：{b.get('business_model', '')}",
        f"✅ 下一步动作：{b.get('next_action', '')}",
    ]
    return "\n\n".join(p for p in parts if p.strip() and not p.endswith("："))


def _legacy_body_for_back_compat(body_consumer: str, body_builder: str) -> str:
    """旧 Notion 字段「小白解读&搞钱脑洞」仍存在时的兜底内容。"""
    chunks: list[str] = []
    if body_consumer:
        chunks.append(body_consumer)
    if body_builder:
        chunks.append("———— 独立开发者视角 ————\n" + body_builder)
    return "\n\n".join(chunks)


def _format_author(original: dict) -> str:
    name = original.get("author_name", "")
    handle = original.get("author_handle", "")
    if name and handle and name != handle:
        return f"{name} {handle}".strip()
    return (name or handle or "").strip()


def _truncate(text: str, max_len: int) -> str:
    if not text or len(text) <= max_len:
        return text or ""
    return text[: max_len - 1] + "…"
