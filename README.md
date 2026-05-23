# AI News Bot · 多源 + 双线版本

> 多源情报聚合（Twitter + Hacker News + Product Hunt + GitHub Trending + Reddit）→ MiniMax M2.7 筛选 + **双线改写**（小白副业党线 + 独立开发者线）→ Notion 数据库

参考 [刘小排 BuilderPulse 公开方案](https://github.com/BuilderPulse/BuilderPulse) 的多源交叉验证思路，
结合「反差 / 陌生化」内容创作方法论，把单源 Twitter 流水线升级为：

- ✅ **5 个数据源**：Twitter List + Hacker News + Product Hunt + GitHub Trending + Reddit（多 subreddit）
- ✅ **双线产出**：每条同时面向「小白副业党」和「独立开发者」两类受众
- ✅ **推荐理由 + 反差角度**：仿 BuilderPulse 的「为什么值得看」字段 + 反直觉视角
- ✅ **失败容错**：任一数据源挂了不影响其他源
- ✅ **零密钥可启动**：仅 HN / GitHub / Reddit 三源即可运行；其他源缺密钥自动跳过

## 效果预览

![Notion 数据库效果](docs/notion-preview.png)

## 项目结构

```
ainewsbot/
├── main.py                      # 主程序入口（三步流水线）
├── .env.example                 # 环境变量模板（含所有数据源开关）
├── requirements.txt             # Python 依赖
├── REQUIREMENTS.md              # 需求文档 + 字段设计
├── CONTENT_GUIDE.md             # 内容创作指南（双线方法论、配图流程）
├── config/
│   ├── sources.json             # Twitter List 账号名片（喂给 LLM 理解作者）
│   └── sources_config.json      # 多源配置文档（默认值参考）
└── modules/
    ├── data_fetcher.py          # 多源聚合编排器
    ├── ai_processor.py          # AI 筛选 + 双线改写（MiniMax M2.7，可通过 MINIMAX_MODEL 覆盖）
    ├── notion_writer.py         # 写入 Notion 数据库
    ├── image_generator.py       # 可选：MiniMax 文生图配图
    └── sources/                 # 各数据源实现（统一 NormalizedItem 格式）
        ├── base.py              # 公共 schema + build_item
        ├── twitter.py           # Twitter List（RapidAPI 代理）
        ├── hackernews.py        # Hacker News（Firebase API，免 Key）
        ├── producthunt.py       # Product Hunt（GraphQL，需 OAuth Token）
        ├── github_trending.py   # GitHub Search API 模拟 Trending
        └── reddit.py            # Reddit 公共 JSON（多 subreddit）
```

## 数据流

```
┌─ Twitter List ───────┐
├─ Hacker News ────────┤
├─ Product Hunt ───────┼──→ fetch_all() ──→ NormalizedItem[]
├─ GitHub Trending ────┤        ↓
└─ Reddit (多 sub) ────┘        ↓
                          MiniMax M2.7 筛选 + 双线改写
                                ↓
                  ┌───────────────┴───────────────┐
                  │  consumer_line (小白副业党)    │
                  │  ─ 3 备选标题 + 痛点 + 精译     │
                  │  ─ 大白话解法 + SOP + 钩子     │
                  │  ─ 3-4 张配图 prompt          │
                  └───────────────┬───────────────┘
                                  │
                  ┌───────────────┴───────────────┐
                  │  builder_line (独立开发者)     │
                  │  ─ 商业机会 + 用户痛点         │
                  │  ─ 复刻路径 + 差异化            │
                  │  ─ 商业模式 + 下一步动作       │
                  └───────────────┬───────────────┘
                                  ↓
                       Notion 数据库 + 页面正文
                       （多源 / 双线 / 视频脚本）
```

## 数据源一览

| 数据源 | 用途 | 是否需 Key | 默认抓取量 |
|--------|------|-----------|-----------|
| Twitter List | 行业 KOL、独立开发者推文 | 需 RAPIDAPI_KEY + TWITTER_LIST_ID | 20 |
| Hacker News | 新品发布（Show HN）、技术深度 | **免 Key** | 15（score ≥ 50） |
| Product Hunt | 每日热门产品 | 需 PRODUCTHUNT_TOKEN | 15 |
| GitHub Trending | 高 stars 增速、未商业化潜力项目 | 可选 GITHUB_TOKEN | 15 |
| Reddit | 独立开发者社区 + 用户抱怨/痛点 | **免 Key** | 25（9 个 sub） |

**默认 Reddit 订阅**：`SideProject` / `IndieHackers` / `SaaS` / `Entrepreneur` / `startups` / `ArtificialIntelligence` / `LocalLLaMA` / `ChatGPT` / `ProductManagement`

## 双线产出结构

每次运行后，每条结构化结果同时包含（视 `target_audience` 决定哪条线必填）：

| 字段 | 内容 |
|------|------|
| `target_audience` | 小白副业党 / 独立开发者 / 两者皆可 |
| `recommendation_reason` | 30-60 字「为什么值得看」一句话（仿 BuilderPulse） |
| `anti_conventional_angle` | 反直觉视角（避开第一直觉观点） |
| `consumer_line.titles` | 3 个备选爆款标题（其中至少 1 个用反差角度） |
| `consumer_line.{pain_point_and_hype, translation, plain_explanation, money_sop, hook}` | 小红书结构 |
| `consumer_line.image_prompts` | 3-4 张配图 prompt（首图标注「封面图：」） |
| `builder_line.opportunity` | 商业机会洞察 |
| `builder_line.user_pain` | 用户痛点定位（谁/什么问题/量级） |
| `builder_line.replication_path` | 复刻或二次开发路径（技术栈 + MVP 范围） |
| `builder_line.differentiation` | 差异化建议 |
| `builder_line.business_model` | 商业模式（订阅/买断/API/广告 等）+ ACV 估算 |
| `builder_line.next_action` | 今晚就能动手的下一步（1 条可执行验证动作） |
| `video_*` | 视频判断 + 6 段式脚本（沿用旧版） |
| `tags` | 多维度（主题 + 公司/产品 + 内容类型） |

## 快速开始

1. **安装依赖**

```bash
pip install -r requirements.txt
```

2. **配置环境变量**

```bash
cp .env.example .env
```

最少填三项即可启动（仅靠 HN + GitHub + Reddit 三个免 Key 源）：

```
MINIMAX_API_KEY=...
NOTION_API_KEY=...
NOTION_DATABASE_ID=...
```

如要启用 Twitter / Product Hunt，再加上对应密钥。

3. **运行**

```bash
python main.py
```

约 2-4 分钟后，Notion 数据库会新增 `AI_PICK_LIMIT` 条（默认 5）双线结构化结果。

## 启用/禁用数据源

通过 `ENABLED_SOURCES` 环境变量精确控制：

```bash
# 只跑 HackerNews + GitHub
ENABLED_SOURCES=hackernews,github python main.py
```

留空则启用全部已注册的源（缺凭证的会自动跳过）。

## 数据库字段（新版）

| 字段 | 类型 | 说明 |
|------|------|------|
| 爆款标题 | Title | 主标题（小白线 titles[0]，或 fallback） |
| **推荐理由** | Rich Text | 30-60 字一句话推荐（仿 BuilderPulse） |
| **反差角度** | Rich Text | 反直觉视角 |
| **适合人群** | Select | 小白副业党 / 独立开发者 / 两者皆可 |
| 小白解读&搞钱脑洞 | Rich Text | 小白副业党线正文 |
| **独立开发者解读** | Rich Text | 独立开发者线正文 |
| 配图描述 | Rich Text | 3-4 张图 prompt |
| 数据来源平台 | Select | Twitter/X、Hacker News、Product Hunt、GitHub Trending、Reddit |
| **互动指标** | Rich Text | 来源平台原生 metrics（⬆️⭐👍💬❤️ 等） |
| 原文内容 / 原文链接 / 原文作者 | — | 不变 |
| 引用原文 / 引用作者 | Rich Text | Twitter quote tweet 时填充 |
| 关键词/Tags | Multi-select | 多维度标签 |
| 适合视频 / 视频形式 / 视频开场钩子 | — | 不变 |
| 采集日期 / 流程状态 | — | 不变 |

**页面正文**包含完整双线内容（callout 推荐理由 + 反差角度 + 小白线全文 + 独立开发者线全文 + 视频脚本）。

新增字段会在首次运行时自动调用 `databases.update` 同步到数据库；已存在则跳过。

## 内容创作方法论

详见 [CONTENT_GUIDE.md](CONTENT_GUIDE.md)，核心要点：

- **信息 30% + 角度 60% + 创作 10%**：把功夫花在「找反差角度」上
- **T 型信息摄入**：垂直 AI 资讯 + 跨平台交叉验证 + 用户抱怨
- **节奏设计**：波峰波谷，开场钩 → 反差 → 解法 → 互动
- **双线适配**：同一条信息，对小白说情绪 + 搞钱 SOP，对开发者说机会 + 复刻 + 差异化

## API 依赖

| 服务 | 用途 | 备注 |
|------|------|------|
| RapidAPI twitter241 | Twitter List 抓取 | 免费档可用 |
| Hacker News Firebase | HN 列表与详情 | 免 Key |
| Product Hunt GraphQL | 每日热门产品 | 需 OAuth Token |
| GitHub Search API | 模拟 Trending | 免 Key（带 Token 提升速率） |
| Reddit 公共 JSON | 多 subreddit | 免 Key（注意 UA + IP 限流） |
| MiniMax M2.7 | LLM 筛选 + 双线改写 | OpenAI 兼容（默认；可用 `MINIMAX_MODEL` 切回 M2.5） |
| Notion API | 结构化沉淀 | 需 Integration + 共享数据库 |
