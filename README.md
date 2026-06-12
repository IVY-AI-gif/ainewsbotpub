# AI News Bot

> 多源情报聚合 → MiniMax 评分筛选 → 双线解读（入门读者 + 独立开发者）→ Notion 数据库

每日自动从 5 个数据源采集 AI 行业动态，用 LLM 完成评分、筛选、双线解读、视频脚本生成，并把结构化结果落库到 Notion。

## 项目结构

```
ainewsbot/
├── main.py                      # 主程序入口
├── .env.example                 # 环境变量模板
├── requirements.txt             # Python 依赖
├── REQUIREMENTS.md              # 数据库字段 + 流水线规格
├── CONTENT_GUIDE.md             # 内容方法论（克制原则 + 双线视角 + 视频脚本结构）
├── docs/
│   └── decisions.md             # 设计决策记录（ADR）— 为什么这么设计
├── config/
│   ├── sources.json             # Twitter List 账号名片
│   └── sources_config.json      # 多源参数 + 受控词表文档
└── modules/
    ├── data_fetcher.py          # 多源聚合编排器
    ├── ai_processor.py          # 评分筛选 + 双线解读（MiniMax）
    ├── notion_writer.py         # 写入 Notion 数据库
    ├── image_generator.py       # 可选：MiniMax 文生图配图
    └── sources/                 # 各数据源实现（统一 NormalizedItem 格式）
        ├── base.py
        ├── twitter.py
        ├── hackernews.py
        ├── producthunt.py
        ├── github_trending.py
        └── reddit.py
```

## 数据流

```
┌─ Twitter List ───────┐
├─ Hacker News ────────┤
├─ Product Hunt ───────┼──→ fetch_all() ──→ NormalizedItem[]
├─ GitHub Trending ────┤        ↓
└─ Reddit (多 sub) ────┘        ↓
                          MiniMax 评分 → 取 top N → 双线解读
                                ↓
                  ┌─────────────────────────────┐
                  │  consumer_line（入门读者）  │
                  │   背景 + 核心要点 + 实操    │
                  │   3 备选标题 + 配图 prompt  │
                  └─────────────────────────────┘
                  ┌─────────────────────────────┐
                  │  builder_line（独立开发者） │
                  │   机会 + 痛点 + 复刻路径    │
                  │   差异化 + 商业模式 + 动作  │
                  └─────────────────────────────┘
                                ↓
                       Notion 数据库 + 页面正文
```

## 数据源

| 数据源 | 用途 | 凭证 | 默认抓取量 |
|--------|------|------|-----------|
| Twitter List | 行业 KOL、独立开发者推文 | `RAPIDAPI_KEY` + `TWITTER_LIST_ID` | 20 |
| Hacker News | 新品发布（Show HN）、技术深度 | 免 Key | 15（score ≥ 50） |
| Product Hunt | 每日热门产品 | `PRODUCTHUNT_TOKEN` | 15 |
| GitHub Trending | 高 stars 增速、未商业化潜力项目 | 可选 `GITHUB_TOKEN` 提速 | 15 |
| Reddit | 独立开发者社区 + 用户抱怨/痛点 | 免 Key（云 IP 易被 403） | 25（9 个 sub） |
| 官方博客 | OpenAI / DeepMind / Google AI / HF 第一手发布 | 免 Key（RSS） | 每源 5（48h 内） |
| HF Daily Papers | 社区投票筛过的论文 | 免 Key | 10（≥5 票） |

**Reddit 默认订阅**：`SideProject` / `IndieHackers` / `SaaS` / `Entrepreneur` / `startups` / `ArtificialIntelligence` / `LocalLLaMA` / `ChatGPT` / `ProductManagement`

## 输出结构

每条筛选后的条目包含以下字段：

| 字段 | 内容 |
|------|------|
| `selection_score` | 0-100 综合评分 |
| `selection_signals` | 入选信号（受控）：原文权威 / 数据点强 / 反差视角 / 复刻潜力 / 商业潜力 / 社区热度 |
| `tech_directions` | 技术方向（受控）：Agent / 推理 / RAG / 多模态 / 代码智能 / 视觉生成 / 视频生成 / 训练优化 / 评测基准 / 行业动态 / 工具与生态 / 用户痛点 |
| `target_audience` | 小白副业党 / 独立开发者 / 两者皆可 |
| `recommendation_reason` | 30-60 字一句话推荐理由 |
| `anti_conventional_angle` | 反直觉视角 |
| `consumer_line` | `titles` × 3 / `context` / `core_takeaway` / `practical_application` / `discussion_prompt` / `image_prompts` × 3-4 |
| `builder_line` | `opportunity` / `user_pain` / `replication_path` / `differentiation` / `business_model` / `next_action` |
| `video_*` | 视频判断 + 6 段式脚本（适合视频时） |
| `tags` | 自由标签（3-6 个） |

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，最少填 3 项：MINIMAX_API_KEY / NOTION_API_KEY / NOTION_DATABASE_ID
# 不填 Twitter / ProductHunt 的凭证时，对应源会自动跳过

# 3. 运行
python main.py
```

约 2-4 分钟后，Notion 数据库会新增 `AI_PICK_LIMIT` 条（默认 5）双线结构化结果。

## 启用 / 禁用数据源

通过 `ENABLED_SOURCES` 环境变量精确控制：

```bash
# 只跑 HackerNews + GitHub
ENABLED_SOURCES=hackernews,github python main.py
```

留空则启用全部已注册的源（缺凭证的会自动跳过）。

## 每日选题卡（Step 1.5）

素材库解决「收集」，选题卡解决「今天写什么」。brief 有新素材入库时自动触发，也可单独执行：

```bash
python main.py --cards-only   # 基于今天已入库的素材重新选题
```

选题官会把讨论同一事件的条目聚类合并（同一件事多平台同现 = 最强选题信号），按热度窗口、故事性、可实测性排序，输出最多 `TOPIC_CARDS_MAX`（默认 3）张「今日选题卡」，写入同一个数据库，内容阶段为「今日选题」。每张卡包含：

- **为什么是今天写**：热度信号 + 时间窗口判断
- **三平台吃法**：小红书快讯 / 公众号实测 / 视频号 的取舍，以及各平台钩子写法
- **你要亲手做的事**：2-4 条可勾选的实测动作清单（装什么、跑什么、截什么图）
- **来源条目**：聚类涉及的原始素材链接

重跑选题环节会先归档当天旧卡，不产生重复。配合 `BRIEF_MIN_SCORE`（默认 55）过滤低分噪音，每天打开 Notion 先看 3 张卡，而不是 50 行表格。

## 去重与分批

- **增量去重**：每次入库前查询 Notion 中最近 `DEDUP_LOOKBACK_DAYS`（默认 7）天的「原文链接」，已存在的条目直接跳过，不再重复评分与写入；设为 `0` 关闭。同一批内的跨源重复链接也会自动去掉。
- **LLM 分批**：素材简报按 `BRIEF_BATCH_SIZE`（默认 20）条一批、深度解读按 `DEEP_BATCH_SIZE`（默认 3）条一批调用模型，避免单次输出超过 max_tokens 被截断导致整批丢失；单批失败只影响该批。
- **并行抓取**：5 个数据源并发执行，Hacker News 详情接口并行拉取，整体抓取耗时取决于最慢的源。

## 数据库字段

启动时自动 `ensure` 下列字段；已存在则跳过。

### 两步流水线新增字段

| 字段 | 类型 | 说明 | 填写时机 |
|------|------|------|---------|
| 一句话摘要 | Rich Text | ≤60 字事实摘要（"发生了什么"） | Step 1 |
| 角度提示 | Rich Text | 2-3 个可能的解读角度 | Step 1 |
| 我的角度 | Rich Text | **你自己写**：你对这条信息的独立思考 | 人工 |
| 关联条目 | Rich Text | 同一事件在其他平台的讨论 | Step 1 |
| 内容阶段 | Select | 素材 → 选中待解读 → 解读完成 | 自动+人工 |

### 评分与元信息

| 字段 | 类型 | 说明 |
|------|------|------|
| 爆款标题 | Title | ≤30 字完整标题 |
| 推荐理由 | Rich Text | Step 1 简短版 / Step 2 完整版 |
| 反差角度 | Rich Text | Step 2 填写 |
| 适合人群 | Select | 小白副业党 / 独立开发者 / 两者皆可 |
| 入选分数 | Number | 0-100 综合评分 |
| 入选信号 | Multi-select | 受控词表（6 项） |
| 技术方向 | Multi-select | 受控词表（12 项） |

### 内容字段（Step 2 填写）

| 字段 | 类型 | 说明 |
|------|------|------|
| 小白解读&搞钱脑洞 | Rich Text | 入门读者线正文（字段名为历史命名） |
| 独立开发者解读 | Rich Text | 独立开发者线正文 |
| 配图描述 | Rich Text | 3-4 张图 prompt |
| 适合视频 / 视频形式 / 视频开场钩子 | Select / Select / Rich Text | 视频元数据 |

### 来源信息（Step 1 填写）

| 字段 | 类型 | 说明 |
|------|------|------|
| 数据来源平台 | Select | Twitter/X / Hacker News / Product Hunt / GitHub Trending / Reddit |
| 互动指标 | Rich Text | 平台原生 metrics |
| 原文内容 / 原文链接 / 原文作者/账号 | Rich Text / URL / Rich Text | 原始信息 |
| 引用原文 / 引用作者 | Rich Text | Twitter quote tweet 时填充 |
| 关键词/Tags | Multi-select | 自由标签 |
| 采集日期 | Date | 写入时间 |

页面正文（Step 2 追加）包含 callout（推荐理由 + 反差角度）+ 入门读者视角段落 + 独立开发者视角段落 + 视频脚本（适合视频时）。

## 内容方法论

详见 [`CONTENT_GUIDE.md`](CONTENT_GUIDE.md)，核心要点：

- **保持克制**：不堆夸张词、不编造数字、不确定显式标注
- **从业者视角**：解读重点是"这件事对从业者意味着什么"
- **反差角度**：每条必须显式表达陌生化 / 反直觉视角
- **双线适配**：同一条信息分别面向「入门读者」和「独立开发者」生成两份解读

## 设计决策

关键架构 / 配置 / 流程的"为什么这么选"记录在 [`docs/decisions.md`](docs/decisions.md)。
做新的设计改动时按文档顶部的模板追加一条 ADR，便于未来回溯。

## 故障排查

### MiniMax 路由与配额

- `sk-cp-...`（Token Plan）→ 端点 `api.minimaxi.com/v1`
- `sk-api-...`（按量计费）→ 端点 `api.minimax.chat/v1`
- 用错端点：`401 invalid api key (2049)`
- 套餐过期 / 配额耗尽：`429 usage limit exceeded (2056)` 或 `2062 no active token plan subscription`
- 切换模型：`MINIMAX_MODEL=MiniMax-M2.5 python main.py`
- 临时强制端点：`MINIMAX_BASE_URL=https://api.minimaxi.com/v1 python main.py`

查询当前账号余额：

```bash
curl -H "Authorization: Bearer $MINIMAX_API_KEY" \
     https://api.minimaxi.com/v1/token_plan/remains
```

### Notion 权限边界

- Internal Integration **不能**直接在 workspace 根目录建顶级页面（API 验证拒绝）
- 在已共享的父页面 / 数据库下面建子项：可以
- 查看当前 Integration 可见范围：

```bash
python -c "
import os
from notion_client import Client
n = Client(auth=os.getenv('NOTION_API_KEY'))
for r in n.search(query='').get('results', [])[:20]:
    print(r['object'], r['id'])
"
```

### Reddit 403

Reddit 公开 JSON 对云服务器 IP 限流严格。本地运行不受影响；云服务器跑此源建议改用 OAuth (`oauth.reddit.com` + 自建应用 client_id / client_secret)。

### GitHub Search 语法

GitHub Search API 不支持带括号的 OR 表达式。`modules/sources/github_trending.py` 已改为逐关键词查询再去重；如要扩关键词，逐个加进 `DEFAULT_KEYWORDS`，不要拼成一个大 OR 字符串。

### Notion 字段历史命名

`小白解读&搞钱脑洞` 是早期字段名，现在写入的是新版克制版入门读者解读。如需重命名，在 Notion UI 把字段改名即可（已有数据不丢失）。

## API 依赖

| 服务 | 用途 | 备注 |
|------|------|------|
| RapidAPI twitter241 | Twitter List 抓取 | 免费档可用 |
| Hacker News Firebase | HN 列表与详情 | 免 Key |
| Product Hunt GraphQL | 每日热门产品 | 需 OAuth Token |
| GitHub Search API | 模拟 Trending | 免 Key（带 Token 提速） |
| Reddit 公共 JSON | 多 subreddit | 免 Key |
| MiniMax | LLM 评分 + 双线解读 | OpenAI 兼容（默认 `MiniMax-M2.7`） |
| Notion API | 结构化沉淀 | 需 Integration + 共享数据库 |
