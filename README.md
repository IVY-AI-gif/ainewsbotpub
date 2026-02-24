# AI News Bot

从 Twitter List 获取 AI 相关推文 → MiniMax M2.5 筛选改写为小红书图文大纲 → 自动写入 Notion 数据库。

## 效果预览

![Notion 数据库效果](docs/notion-preview.png)

## 项目结构

```
ainewsbot/
├── main.py                 # 主程序入口（三步流水线）
├── .env                    # 环境变量配置（API Keys）
├── requirements.txt        # Python 依赖
├── REQUIREMENTS.md         # 需求文档（含字段设计 + 信源名单）
├── CONTENT_GUIDE.md        # 内容创作指南（爆款方法论、配图流程）
├── config/
│   └── sources.json        # 信源配置
└── modules/
    ├── __init__.py
    ├── data_fetcher.py     # Twitter 推文获取（RapidAPI 代理）
    ├── ai_processor.py     # AI 筛选 + 改写（MiniMax M2.5）
    ├── notion_writer.py    # 写入 Notion 数据库
    └── image_generator.py # 可选：MiniMax 文生图配图
```

## 数据流

```
Twitter List (20条推文)
    ↓  data_fetcher.fetch_tweets()
标准化推文列表
    ↓  ai_processor.process_content()
3 条结构化图文大纲（标题 / 解读 / 脑洞 / 行动指南）
    ↓  notion_writer.save_to_notion()
Notion 数据库页面
```

当前支持**图文大纲**产出。多形式（短视频/中视频脚本）与配图流程见 [CONTENT_GUIDE.md](CONTENT_GUIDE.md)。

## 配图生成

从 Notion 中的大纲可提取配图描述，用于文生图工具：

- **Prompt 模板**：场景 + 风格 + 主体，50–80 字，见 [CONTENT_GUIDE.md](CONTENT_GUIDE.md)
- **平台尺寸**：小红书 3:4 竖版 1080×1440，公众号首图 900×383
- **可选 API**：MiniMax image-01 文生图（与现有 LLM 同平台）

## 模块说明

| 模块 | 职责 | 输入 → 输出 |
|------|------|-------------|
| `data_fetcher` | 调用 RapidAPI Twitter 代理获取 List 推文 | List ID → 标准化推文列表 |
| `ai_processor` | 调用 MiniMax M2.5 筛选 3 条 + 小红书风格改写 | 推文列表 → 结构化图文大纲 |
| `notion_writer` | 将结构化数据逐条写入 Notion Database | 图文大纲 → Notion Page |

## 快速开始

1. **安装依赖**：

```bash
pip install -r requirements.txt
```

2. **配置环境变量**：编辑 `.env` 文件，填入你的 API 密钥：

```
RAPIDAPI_KEY=你的RapidAPI密钥
TWITTER_LIST_ID=你的TwitterListID
MINIMAX_API_KEY=你的MiniMax密钥
NOTION_API_KEY=你的Notion集成Token
NOTION_DATABASE_ID=你的Notion数据库ID
```

3. **运行**：

```bash
python main.py
```

## 日常运行

每次想抓取新内容时，在项目目录下执行：

```bash
python main.py
```

约 1–2 分钟后，Notion 数据库会新增 3 条图文大纲。可配合 cron 定时运行（如每天早 9 点）。

## 在另一台电脑运行

1. **克隆/拷贝项目**：`git clone` 或直接复制整个 `ainewsbot` 文件夹  
2. **安装 Python 3.9+** 和依赖：`pip install -r requirements.txt`  
3. **新建 `.env` 文件**（与当前电脑相同配置）：

```
RAPIDAPI_KEY=你的RapidAPI密钥
TWITTER_LIST_ID=你的TwitterListID
MINIMAX_API_KEY=你的MiniMax密钥
NOTION_API_KEY=你的Notion集成Token
NOTION_DATABASE_ID=你的Notion数据库ID
```

4. **运行**：`python main.py`

注意：`.env` 含敏感密钥，不要提交到 Git。可用 `.env.example` 存模板（不含真实密钥），另一台电脑复制为 `.env` 后填入密钥。

## API 依赖

| 服务 | 用途 | 备注 |
|------|------|------|
| RapidAPI Twitter Proxy | 获取 Twitter List 推文 | 免费档满足 MVP |
| MiniMax M2.5 | AI 筛选 + 小红书风格改写 | OpenAI 兼容格式，成本极低 |
| Notion API | 写入结构化数据 | 需创建 Integration 并共享数据库 |

## Notion 数据库字段

详见 [REQUIREMENTS.md](REQUIREMENTS.md) 中的数据库字段设计部分。
