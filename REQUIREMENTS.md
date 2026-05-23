# AI News Bot 需求文档（多源 + 双线版本）

## 🎯 核心功能

本项目是一个基于 Python 的自动化脚本，目标是为「AI 自媒体 + 独立开发者情报」同时服务：

1. **多源聚合**：定时聚合 5 个数据源 — Twitter List / Hacker News / Product Hunt / GitHub Trending / Reddit（多 subreddit）。每个源失败不影响其他源。所有源统一归一为 `NormalizedItem` 结构（见 `modules/sources/base.py`）。
2. **AI 双线筛选与改写**：调用 MiniMax M2.7（默认，可通过 `MINIMAX_MODEL` 切到旧版 M2.5），从候选条目中筛选 `AI_PICK_LIMIT`（默认 5）条最高价值条目，并为每条**同时**产出：
   - 「小白副业党线」（consumer_line）：3 备选爆款标题 + 痛点引入 + 原文精译 + 大白话解法 + 搞钱 SOP + 互动钩子 + 3-4 张配图 prompt
   - 「独立开发者线」（builder_line）：商业机会 + 用户痛点 + 复刻路径 + 差异化建议 + 商业模式 + 下一步动作
   - 共用字段：`target_audience` + `recommendation_reason`（仿 BuilderPulse 一句话推荐）+ `anti_conventional_angle`（反差角度）+ `tags`
3. **自动沉淀**：写入 Notion 数据库属性 + 页面正文（callout / heading / paragraph 结构）。

## 📋 内容形式与配图

- 小白副业党线 → 小红书 / 公众号短图文（≤ 1000 字 + 3-4 张配图）
- 独立开发者线 → 公众号深度 / Twitter 长帖 / Telegram 频道（无字数限制，强逻辑）
- 视频脚本（沿用旧版）→ B 站 / YouTube 中视频（3-8 min，6 段式秋芝 2046 风格）

爆款方法论、双线写作差异、配图流程见 [CONTENT_GUIDE.md](CONTENT_GUIDE.md)。

## 🗄️ 数据库字段（新版）

### 既有字段（保留）

- `爆款标题` (Title)
- `小白解读&搞钱脑洞` (Rich Text) — 现在仅承载小白副业党线
- `配图描述` (Rich Text)
- `原文内容` / `原文链接` / `原文作者/账号` (Rich Text / URL / Rich Text)
- `引用原文` / `引用作者` (Rich Text) — 仅 Twitter quote tweet 时填充
- `数据来源平台` (Select) — 选项扩展为 `Twitter/X` / `Hacker News` / `Product Hunt` / `GitHub Trending` / `Reddit`
- `关键词/Tags` (Multi-select)
- `适合视频` / `视频形式` / `视频开场钩子` (Select / Select / Rich Text)
- `采集日期` (Date)
- `流程状态` (Status，默认 `Drafting`)

### 新增字段（脚本会自动 ensure 创建）

| 字段 | 类型 | 说明 |
|------|------|------|
| `推荐理由` | Rich Text | 30-60 字一句话「为什么值得看」（参考 BuilderPulse） |
| `反差角度` | Rich Text | 反直觉/陌生化视角，避开第一直觉观点 |
| `适合人群` | Select | 小白副业党 / 独立开发者 / 两者皆可 |
| `独立开发者解读` | Rich Text | builder_line 摘要（完整内容在页面正文） |
| `互动指标` | Rich Text | 平台原生热度指标（⬆️⭐👍💬❤️ 等） |

⚠️ 视频脚本仍写入页面正文 blocks（不占属性字段），与小白线、独立开发者线、推荐理由/反差角度一起呈现。

## 📡 数据源清单

### 1. Twitter List（RapidAPI twitter241 代理）

- 凭证：`RAPIDAPI_KEY` + `TWITTER_LIST_ID`
- 信源名片：`config/sources.json` 共 44 个精选账号，AI 筛选不区分权重
- 类别：官方/实验室、行业领袖、研究/工程、中文圈、独立开发/创业

### 2. Hacker News（免 Key）

- 端点：`https://hacker-news.firebaseio.com/v0`
- 默认参数：扫描 topstories 前 60 条，过滤 score ≥ 50，48h 内
- 可选 `HN_KEYWORDS` 做标题关键词过滤
- 识别 `Show HN:` / `Ask HN:` 标记，作为额外提示传给 LLM

### 3. Product Hunt（需 OAuth Token）

- 端点：`https://api.producthunt.com/v2/api/graphql`
- 凭证：在 https://www.producthunt.com/v2/oauth/applications 申请
- 抓取每日热门产品（按 votes 排序），可选 `PH_TOPIC` 筛选主题

### 4. GitHub Trending（免 Key，可加 Token 提速）

- 端点：`https://api.github.com/search/repositories`
- 默认查询：分别用 `ai` / `llm` / `agent` / `rag` / `mcp` 等关键词，
  按 `stars:>{min} created:>{since}` 过滤，再合并去重
- 默认排除已商业化仓库（heuristic：description/homepage/topics 命中 SaaS/pricing/enterprise 等关键词）

### 5. Reddit（公共 JSON，免 Key）

- 默认订阅 9 个 subreddit（含独立开发者社区 + AI 社区 + 产品社区）
- 自动标记疑似「用户抱怨/痛点」条目（标题命中 `i hate` / `frustrated` / `wish there was` / `looking for` 等关键词）
- ⚠️ Reddit 对云 IP / 通用 UA 会 403，建议本地或代理后运行，并在 `REDDIT_USER_AGENT` 中填入自己的 handle

## 🔌 API 选型

- **LLM**：MiniMax M2.7（OpenAI 兼容格式，自带 interleaved thinking，中文网感好；可用 `MINIMAX_MODEL` 切回 M2.5）
- **数据存储**：Notion API（Integration Token + 共享数据库）
- 其他数据源端点见上文

## 📝 System Prompt（六步法核心）

详细 prompt 见 `modules/ai_processor.py: SYSTEM_PROMPT`。核心结构：

1. **筛选**：从混合多源条目中挑出 N 条最高价值，平台中立
2. **判定受众**：小白副业党 / 独立开发者 / 两者皆可
3. **找角度（权重 60%）**：必须输出 `anti_conventional_angle`，避开第一直觉
4. **推荐理由**：30-60 字一句话，含「谁应该看 + 看完得到什么」
5. **生成内容**：按受众类型生成 consumer_line / builder_line（或两者）
6. **打标签**：多维度（主题 + 公司/产品 + 内容类型）

## 🔄 失败容错

- 任一数据源抓取失败（凭证缺失、网络错误、限流）→ 该源返回空列表，主流程继续
- AI 返回 JSON 解析失败 → 走 3 阶段修复（standard / non-strict / 自研 `_repair_json`）
- Notion 写入失败（字段不存在）→ 自动剥离可选字段重试，并 log 警告
