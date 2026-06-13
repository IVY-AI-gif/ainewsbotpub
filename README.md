# AI News Bot

> 多源情报聚合 → MiniMax 评分筛选 → 双线解读（入门读者 + 独立开发者）→ Notion 数据库

每日自动从 7 个数据源采集 AI 行业动态，用 LLM 完成评分、筛选、双线解读、视频脚本生成，并把结构化结果落库到 Notion。

> 📌 日常怎么跑、换电脑怎么迁移，看 [`操作手册.md`](操作手册.md)（给非开发者的傻瓜步骤）。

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

7 个数据源：Twitter List（需 `RAPIDAPI_KEY` + `TWITTER_LIST_ID`）、Hacker News、Product Hunt（需 `PRODUCTHUNT_TOKEN`）、GitHub Trending、Reddit、官方博客 RSS（OpenAI / DeepMind / Google AI / HF）、HF Daily Papers。缺凭证的源自动跳过。

各源端点、参数与已知限制详见 [`REQUIREMENTS.md`](REQUIREMENTS.md) 的「数据源清单」。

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

约 2-4 分钟后，Notion 数据库会新增当天的素材简报（≥ `BRIEF_MIN_SCORE` 分，默认 55）和最多 `TOPIC_CARDS_MAX`（默认 3）张「今日选题卡」。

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
- **并行抓取**：所有数据源并发执行，Hacker News 详情接口并行拉取，整体抓取耗时取决于最慢的源。

## 数据库字段

启动时自动 `ensure` 所需字段，已存在则跳过。完整字段表（类型、含义、填写时机、选题卡中的用法）见 [`REQUIREMENTS.md`](REQUIREMENTS.md) 的「数据库字段」——字段规格以那里为唯一出处。

日常只需要记两个字段：「**内容阶段**」（今日选题 / 素材 / 选中待解读 / 解读完成，改成「选中待解读」即触发深度解读）和「**我的角度**」（你手写想法，AI 会围绕它展开）。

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
