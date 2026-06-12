# AI News Bot · 需求文档

## 核心功能

一个 Python 自动化脚本，每日运行一次，流水线分三步（设计原则见 `docs/decisions.md` 决策 9 / 11：**机器只做到选题卡，实测与角度必须人工**）：

1. **多源聚合 + 素材简报（Step 1，brief）**：并行聚合 7 个数据源 — Twitter List / Hacker News / Product Hunt / GitHub Trending / Reddit / 官方博客 RSS / HF Daily Papers。每个源失败不影响其他源，统一归一为 `NormalizedItem` 结构（见 `modules/sources/base.py`）。入库前按最近 `DEDUP_LOOKBACK_DAYS` 天的「原文链接」增量去重，再调用 MiniMax 对每条做轻量研判（0-100 评分 + 一句话摘要 + 角度提示 + 关联检测），≥ `BRIEF_MIN_SCORE`（默认 55）分的写入 Notion，`内容阶段=素材`。
2. **每日选题卡（Step 1.5，cards）**：读取今天全部素材，聚类同一事件（多平台同现 = 最强选题信号），按热度窗口 / 故事性 / 可实测性排序，输出最多 `TOPIC_CARDS_MAX`（默认 3）张选题卡，`内容阶段=今日选题`。每张卡含三平台（小红书 / 公众号 / 视频号）吃法建议、各平台钩子、可勾选的实测待办清单。当天重跑先归档旧卡；选题避开最近 3 天已出过的选题。
3. **深度解读（Step 2，deep）**：创作者在 Notion 把选中素材的 `内容阶段` 改为 `选中待解读`（可在「我的角度」写自己的想法），脚本读取后做完整双线解读（consumer_line + builder_line + 6 段式视频脚本），回写页面属性 + 正文 blocks，`内容阶段=解读完成`。

旧的一步到位流程通过 `python main.py --legacy` 保留。

## 内容形式与配图

- 入门读者线 → 小红书 / 公众号短图文（≤ 1000 字 + 3-4 张配图）
- 独立开发者线 → 公众号深度 / Twitter 长帖 / Telegram 频道（无字数限制，强逻辑）
- 视频脚本 → B 站 / YouTube 中视频（3-8 min，6 段式）

写作原则（克制 / 反差视角 / 双线适配）见 [`CONTENT_GUIDE.md`](CONTENT_GUIDE.md)。

## 数据库字段

启动时由 `ensure_auto_properties()` 自动同步。已存在的字段不会被覆盖。

| 字段 | 类型 | 说明 |
|------|------|------|
| `爆款标题` | Title | Step 1 的 main_title；选题卡为「🎯 选题N｜选题名」 |
| `一句话摘要` | Rich Text | ≤60 字事实摘要（Step 1 填写） |
| `角度提示` | Rich Text | 2-3 个解读角度提示（Step 1）；选题卡中为三平台钩子 |
| `我的角度` | Rich Text | **创作者手写**，Step 2 围绕它展开解读 |
| `关联条目` | Rich Text | 同一事件在其他平台的讨论；选题卡中为来源链接 |
| `内容阶段` | Select | 今日选题 / 素材 / 选中待解读 / 解读完成 |
| `推荐理由` | Rich Text | 30-60 字一句话推荐；选题卡中为「建议形式 + 为什么是今天写」 |
| `反差角度` | Rich Text | 反直觉视角 |
| `适合人群` | Select | 小白副业党 / 独立开发者 / 两者皆可 |
| `入选分数` | Number | 0-100 综合评分 |
| `入选信号` | Multi-select | 原文权威 / 数据点强 / 反差视角 / 复刻潜力 / 商业潜力 / 社区热度 |
| `技术方向` | Multi-select | Agent / 推理 / RAG / 多模态 / 代码智能 / 视觉生成 / 视频生成 / 训练优化 / 评测基准 / 行业动态 / 工具与生态 / 用户痛点 |
| `小白解读&搞钱脑洞` | Rich Text | 入门读者线正文（字段名为历史命名） |
| `独立开发者解读` | Rich Text | 独立开发者线正文 |
| `配图描述` | Rich Text | 3-4 张图 prompt |
| `原文内容` / `原文链接` / `原文作者/账号` | Rich Text / URL / Rich Text | 原始信息 |
| `引用原文` / `引用作者` | Rich Text | Twitter quote tweet 时填充 |
| `数据来源平台` | Select | `Twitter/X` / `Hacker News` / `Product Hunt` / `GitHub Trending` / `Reddit` / `官方博客` / `HF Papers` |
| `关键词/Tags` | Multi-select | 自由标签 |
| `互动指标` | Rich Text | 平台原生 metrics |
| `适合视频` / `视频形式` / `视频开场钩子` | Select / Select / Rich Text | 视频元数据 |
| `采集日期` | Date | 写入时间 |
| `流程状态` | Status | 默认 `Drafting` |

视频脚本写入页面正文 blocks（不占属性字段），与双线内容一起呈现。

## 数据源清单

### 1. Twitter List（RapidAPI twitter241 代理）

- 凭证：`RAPIDAPI_KEY` + `TWITTER_LIST_ID`
- 信源名片：`config/sources.json`，AI 在筛选时只读不打分
- 类别：官方/实验室、行业领袖、研究/工程、中文圈、独立开发/创业

### 2. Hacker News（免 Key）

- 端点：`https://hacker-news.firebaseio.com/v0`
- 默认参数：扫描 topstories 前 60 条，过滤 `score ≥ 50`，48h 内
- 可选 `HN_KEYWORDS` 做标题关键词过滤
- 识别 `Show HN:` / `Ask HN:` 标记，作为额外提示传给 LLM

### 3. Product Hunt（需 OAuth Token）

- 端点：`https://api.producthunt.com/v2/api/graphql`
- 凭证：[platform 申请](https://www.producthunt.com/v2/oauth/applications)
- 抓取每日热门产品（按 votes 排序），可选 `PH_TOPIC` 筛选主题

### 4. GitHub Trending（免 Key，可加 Token 提速）

- 端点：`https://api.github.com/search/repositories`
- 默认查询：`ai` / `llm` / `agent` / `rag` / `mcp` 等关键词分别查询，按 `stars:>{min} created:>{since}` 过滤，再合并去重
- 默认排除已商业化仓库（heuristic：description / homepage / topics 命中 SaaS / pricing / enterprise 等关键词）

### 5. Reddit（公共 JSON，免 Key）

- 默认订阅 9 个 subreddit（独立开发者 + AI 社区 + 产品社区）
- 自动标记疑似「用户抱怨 / 痛点」条目（标题命中 `i hate` / `frustrated` / `wish there was` / `looking for` 等）
- 已知限制：Reddit 对云 IP / 通用 UA 容易 403。生产环境建议本地运行或改走 OAuth 端点

### 6. 官方博客 RSS（免 Key）

- 源列表：OpenAI / Google DeepMind / Google AI / Hugging Face（见 `modules/sources/official_blogs.py: FEEDS`）
- stdlib 解析 RSS 2.0 + Atom 双格式，无第三方依赖；默认每源 5 条、48h 时间窗口
- Anthropic 无官方 RSS，其动态由 HN / Twitter 覆盖

### 7. HF Daily Papers（免 Key）

- 端点：`https://huggingface.co/api/daily_papers`
- 社区投票筛过的论文层（替代直抓 arXiv），默认取 ≥5 票的前 10 篇
- 研判规则：看「能否向非研究员讲明白、有无落地启发」，纯理论给低分

## API 选型

- **LLM**：MiniMax（OpenAI 兼容协议）。默认 `MiniMax-M2.7`；可通过 `MINIMAX_MODEL` 切换其他模型。端点按 API Key 前缀自动路由（`sk-cp-` → `api.minimaxi.com`，`sk-api-` → `api.minimax.chat`），可用 `MINIMAX_BASE_URL` 显式覆盖。
- **数据存储**：Notion API（Integration Token + 共享数据库）
- 数据源端点见上文

## System Prompt

当前流水线使用三套 prompt：

- **素材简报**：`modules/ai_processor.py: BRIEF_SYSTEM_PROMPT` — 轻量研判，每条都输出，不做完整解读
- **每日选题**：`modules/topic_selector.py: TOPIC_SYSTEM_PROMPT` — 聚类 + 排序 + 三平台吃法判断
- **深度解读**：`modules/ai_processor.py: DEEP_SYSTEM_PROMPT` — 双线解读 + 视频脚本，用户角度优先

三套 prompt 共用「克制四原则」（不夸张 / 不编造数字 / 不确定显式标注 / 可验证）。

### 旧版八步法（--legacy 模式）

完整 prompt 见 `modules/ai_processor.py: SYSTEM_PROMPT`。核心结构：

1. **评分与筛选**：每条给 0-100 `selection_score`；标 1-3 个 `selection_signals`；保留 top N。
2. **技术方向**：从 12 项受控词表中选 1-3 个。
3. **判定受众**：`小白副业党` / `独立开发者` / `两者皆可`。
4. **找角度**：每条输出 `anti_conventional_angle`（反直觉 / 陌生化视角）。
5. **推荐理由**：30-60 字一句话，含「谁应该看 + 看完得到什么」。
6. **生成双线内容**：按受众类型生成 `consumer_line` 或 `builder_line`（或两者）。
7. **视频判断**：判断是否适合中视频，适合时输出 6 段式脚本。
8. **打标签**：3-6 个自由标签，覆盖主题 + 公司/产品 + 内容类型。

## 失败容错

- 任一数据源抓取失败（凭证缺失 / 网络错误 / 限流）→ 该源返回空列表，主流程继续
- AI 返回 JSON 解析失败 → 走 3 阶段修复（standard / non-strict / 自研 `_repair_json`）
- Notion 写入失败（字段不存在）→ 自动剥离可选字段重试，并 log 警告
- LLM 输出受控词表外的值 → 在 `_filter_controlled` 处被丢弃，不会进入 Notion

## 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `MINIMAX_API_KEY` | ✅ | MiniMax API Key（sk-cp- 或 sk-api-） |
| `NOTION_API_KEY` | ✅ | Notion Internal Integration Token |
| `NOTION_DATABASE_ID` | ✅ | 目标数据库 ID |
| `RAPIDAPI_KEY` | Twitter 用 | RapidAPI key（twitter241） |
| `TWITTER_LIST_ID` | Twitter 用 | Twitter List ID |
| `PRODUCTHUNT_TOKEN` | PH 用 | Product Hunt OAuth Token |
| `GITHUB_TOKEN` | 可选 | GitHub Personal Token，提升 Search API 速率 |
| `ENABLED_SOURCES` | 可选 | 逗号分隔的源名称，默认全开 |
| `AI_PICK_LIMIT` | 可选 | 深度解读 / legacy 模式保留条数，默认 5 |
| `BRIEF_MIN_SCORE` | 可选 | 素材简报最低入库分数，默认 55（设 0 全量入库） |
| `TOPIC_CARDS_MAX` | 可选 | 每日选题卡上限，默认 3（设 0 关闭选题环节） |
| `DEDUP_LOOKBACK_DAYS` | 可选 | 增量去重回看天数，默认 7（设 0 关闭） |
| `BRIEF_BATCH_SIZE` / `DEEP_BATCH_SIZE` | 可选 | LLM 分批大小，默认 20 / 3 |
| `MINIMAX_MODEL` | 可选 | 覆盖默认模型 `MiniMax-M2.7` |
| `MINIMAX_BASE_URL` | 可选 | 强制覆盖端点 |
| `HN_KEYWORDS` / `HN_FETCH_LIMIT` | 可选 | HN 关键词过滤 / 抓取上限 |
| `PH_TOPIC` / `PH_FETCH_LIMIT` | 可选 | PH 主题过滤 / 抓取上限 |
| `GH_FETCH_LIMIT` / `GH_MIN_STARS` / `GH_DAYS` | 可选 | GitHub 参数 |
| `REDDIT_SUBS` / `REDDIT_USER_AGENT` | 可选 | Reddit 订阅列表 / UA |
| `OFFICIAL_BLOG_LIMIT` / `OFFICIAL_BLOG_MAX_AGE_HOURS` | 可选 | 官方博客每源条数 / 时间窗口，默认 5 / 48 |
| `HF_PAPERS_LIMIT` / `HF_PAPERS_MIN_UPVOTES` | 可选 | HF Papers 条数 / 最低票数，默认 10 / 5 |
