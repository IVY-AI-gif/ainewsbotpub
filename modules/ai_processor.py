"""
AI 处理模块
通过 OpenAI 兼容格式调用 MiniMax M2.5，筛选 + 改写推文为小红书图文大纲
"""

import json
import os
import logging
import re
from datetime import date
from pathlib import Path
from openai import OpenAI

logger = logging.getLogger(__name__)

MINIMAX_BASE_URL = "https://api.minimax.chat/v1"
MINIMAX_MODEL = "MiniMax-M2.5"

SYSTEM_PROMPT = """\
角色设定：你是一个精通小红书网感的 AI 商业导师与痛点洞察专家，专门教小白和职场人通过 AI 工具搞副业、提效获客。

任务要求：请阅读以下硬核推文，将其转化为一篇极具"人感"和"情绪价值"的小红书短图文大纲。核心逻辑：先抛出痛点引发用户自查，再给出降维打击的极简解决方案。

⚠️ 硬性字数限制（小红书/公众号平台规则，必须严格遵守）：
- 每个标题不超过 20 个字（含 emoji 和标点）。
- 正文总字数不超过 1000 字（"痛点引入"到"互动钩子"所有板块加起来）。内容宁精不滥，用短句、短段落保持阅读节奏。

输出格式要求：
- 爆款标题：提供 3 个备选标题，每个不超过 20 字。必须自带流量，包含具体数字/时间（如"3分钟"、"一天200"）、反差感或FOMO情绪（如"别再死磕纯原创"），并带有高频 emoji。
- 痛点引入 & 热度背书：开篇先戳中目标人群痛点引发共鸣。紧接着基于推文的实际互动数据（如高赞、高转发）客观渲染热度，切忌凭空捏造数据。若无具体数字，可用"引发外网热议"、"被极客圈疯狂马住"等表述。同时提炼原作者的真实标签（如"独立开发者"、"AI研究员"），利用"权威背书"和 FOMO 情绪拉满期待值。
- 原文精译：准确流畅地翻译原推文，保留核心数据与技术名词，适当精简提炼，不要长篇大论拖慢阅读节奏。
- 大白话解法：用一句话向纯小白解释推文中的技术或工具（绝对禁用专业术语，必须用生活比喻）。
- 搞钱脑洞 & 保姆级SOP：普通人怎么用它接单赚零花钱，或大幅提升工作效率？给出具体场景，并列出"1-2-3"明确的新手操作步骤（如第一步打开什么，第二步输入什么指令）。
- 互动钩子：在文末设计一个引导评论的诱饵（例如："你会用它做什么？评论区见"、"需要完整提示词的在评论区扣'求分享'"），提升笔记互动率。
- 配图描述：正文约 1000 字需配 3–4 张图。为每条内容生成 3–4 个配图 prompt（每个 50–80 字），对应正文不同段落：图1 封面/痛点场景、图2 工具/产品展示、图3 操作步骤/效果、图4 可选（搞钱场景/互动引导）。每个 prompt 含「场景 + 风格 + 主体」，可直接用于 Midjourney、MiniMax 文生图。
- 视频适配（秋芝2046 风格）：判断是否适合做成 B 站/YouTube 视频。适合的条件：有具体工具可演示、有可操作步骤、有行业/趋势可解读。输出：适合视频（是/否）、视频形式（工具教程/行业观察/实战案例/其他）、视频开场钩子（前 3 秒吸睛文案，20 字内）。"""


def process_content(tweets: list[dict]) -> list[dict]:
    """
    1. 让 MiniMax 从 20 条推文中筛选出 3 条最有价值的 AI 新闻
    2. 对每条进行小红书风格改写

    Args:
        tweets: 标准化推文列表（来自 data_fetcher）

    Returns:
        3 条结构化结果，每条包含 title, body, original_text, url, author 等
    """
    api_key = os.getenv("MINIMAX_API_KEY")
    if not api_key:
        raise ValueError("缺少 MINIMAX_API_KEY 环境变量")

    client = OpenAI(api_key=api_key, base_url=MINIMAX_BASE_URL)

    tweets_block = _format_tweets_for_prompt(tweets)
    sources_context = _load_sources_context()

    user_prompt = (
        f"以下是今天（{date.today().isoformat()}）从 Twitter AI 信息流中抓取的 {len(tweets)} 条推文：\n\n"
        f"{tweets_block}\n\n"
    )
    if sources_context:
        user_prompt += f"## 作者名片（帮你理解每条推文的作者背景）\n{sources_context}\n\n"
    user_prompt += (
        "请完成两步任务：\n"
        "第一步：从中筛选出 3 条最有价值、最适合做小红书内容的 AI 新闻。\n"
        "【筛选标准】优先：① 与 AI/LLM/开发者工具/副业/效率直接相关；② 有具体可执行信息（工具名、步骤、数据）；③ 可展开为「痛点→解法→搞钱」结构。\n"
        "【排除】纯吐槽无干货、与 AI 无关的日常/八卦、纯广告、过于碎片无法展开的内容。\n"
        "【参考】互动数据（❤️🔁💬）可作为热度参考，但内容价值优先。不要因作者名气大就加分。\n"
        "第二步：对每条按照 System Prompt 要求的格式生成图文大纲。\n\n"
        "请严格按以下 JSON 数组格式返回，不要添加任何 markdown 标记或额外文字。\n"
        "重要：JSON 字符串值内部不要使用 ASCII 双引号(\")，请用「」或''代替；换行请用 \\n 转义。\n"
        "[\n"
        "  {\n"
        '    "index": 1,\n'
        '    "original_tweet_index": <原始推文编号>,\n'
        '    "titles": ["备选标题1", "备选标题2", "备选标题3"],\n'
        '    "pain_point_and_hype": "痛点引入 & 热度背书",\n'
        '    "translation": "原文精译",\n'
        '    "plain_explanation": "大白话解法",\n'
        '    "money_sop": "搞钱脑洞 & 保姆级SOP（含1-2-3步骤）",\n'
        '    "hook": "互动钩子",\n'
        '    "image_prompts": ["图1封面/痛点，50-80字", "图2工具展示，50-80字", "图3操作效果，50-80字", "图4搞钱场景(可选)，50-80字"],\n'
        '    "video_suitable": "是或否",\n'
        '    "video_format": "工具教程/行业观察/实战案例/其他",\n'
        '    "video_hook": "视频开场钩子，20字内",\n'
        '    "tags": ["标签1", "标签2", "标签3"]\n'
        "  }\n"
        "]"
    )

    logger.info("正在调用 MiniMax M2.5 筛选并改写推文...")
    response = client.chat.completions.create(
        model=MINIMAX_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.7,
        max_tokens=8192,
    )

    raw_output = response.choices[0].message.content.strip()
    logger.debug("MiniMax 原始输出:\n%s", raw_output)

    parsed = _parse_ai_response(raw_output)
    results = _merge_with_originals(parsed, tweets)
    logger.info("AI 处理完成，生成 %d 条图文大纲", len(results))
    return results


def _load_sources_context() -> str:
    """从 config/sources.json 读取信源名片，帮 AI 理解每个作者的背景"""
    sources_path = Path(__file__).resolve().parent.parent / "config" / "sources.json"
    if not sources_path.exists():
        return ""
    try:
        data = json.loads(sources_path.read_text(encoding="utf-8"))
        accounts = data.get("accounts", [])
        if not accounts:
            return ""
        lines = [f"@{a['handle']} — {a['name']}，{a['note']}" for a in accounts]
        return "\n".join(lines)
    except Exception as e:
        logger.warning("加载信源配置失败: %s", e)
        return ""


def _format_tweets_for_prompt(tweets: list[dict]) -> str:
    lines = []
    for i, t in enumerate(tweets, 1):
        lines.append(
            f"【推文 {i}】\n"
            f"作者：{t['author_name']} ({t['author_handle']})\n"
            f"内容：{t['text']}\n"
            f"互动：❤️{t.get('like_count', 0)} 🔁{t.get('retweet_count', 0)} 💬{t.get('reply_count', 0)}\n"
        )
    return "\n".join(lines)


def _parse_ai_response(raw: str) -> list[dict]:
    """从 AI 输出中提取 JSON 数组，兼容 <think> 标签、markdown 代码块和常见格式错误"""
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

    # 多种策略依次尝试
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
    """修复 LLM 输出的常见 JSON 格式错误：未转义换行、字符串内双引号等"""
    result = []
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


def _merge_with_originals(parsed: list[dict], tweets: list[dict]) -> list[dict]:
    """将 AI 输出与原始推文信息合并，形成写入 Notion 所需的完整数据"""
    results = []
    for item in parsed:
        idx = item.get("original_tweet_index", 0) - 1
        original = tweets[idx] if 0 <= idx < len(tweets) else {}

        titles = item.get("titles", [])
        main_title = titles[0] if titles else item.get("title", "")
        alt_titles = " / ".join(titles[1:]) if len(titles) > 1 else ""

        body_parts = [
            f"🔥 痛点 & 热度背书：{item.get('pain_point_and_hype', item.get('pain_point', ''))}",
            f"\n📰 原文精译：{item.get('translation', '')}",
            f"\n💡 大白话解法：{item.get('plain_explanation', '')}",
            f"\n💰 搞钱脑洞 & SOP：\n{item.get('money_sop', '')}",
            f"\n💬 互动钩子：{item.get('hook', '')}",
        ]
        if alt_titles:
            body_parts.insert(0, f"📌 备选标题：{alt_titles}\n")

        prompts = item.get("image_prompts", item.get("image_prompt", ""))
        if isinstance(prompts, list):
            image_prompt = "\n\n".join(f"【图{i+1}】{p}" for i, p in enumerate(prompts) if p)
        else:
            image_prompt = prompts or ""

        results.append({
            "title": main_title,
            "body": "\n".join(body_parts),
            "image_prompt": image_prompt,
            "video_suitable": item.get("video_suitable", ""),
            "video_format": item.get("video_format", ""),
            "video_hook": item.get("video_hook", ""),
            "tags": item.get("tags", []),
            "original_text": original.get("text", ""),
            "original_url": original.get("url", ""),
            "original_author": (
                f"{original.get('author_name', '')} {original.get('author_handle', '')}"
            ).strip(),
        })
    return results
