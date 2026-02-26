# AI News Bot

从 Twitter List 获取 AI 相关推文（含引用推文原文） → MiniMax M2.5 筛选改写为小红书图文大纲 + 视频脚本 → 自动写入 Notion 数据库。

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
Twitter List (20条推文，自动提取引用推文原文)
    ↓  data_fetcher.fetch_tweets()
标准化推文列表（含 quoted_text / quoted_author）
    ↓  ai_processor.process_content()
3 条结构化产出：
  ├─ 图文大纲（标题 / 痛点 / 精译 / 解法 / SOP / 钩子）
  ├─ 配图描述（3–4 张，图1 标注封面，需截图时提示）
  └─ 视频脚本（适合视频时生成 6 段式秋芝2046 风格脚本）
    ↓  notion_writer.save_to_notion()
Notion 数据库（属性字段） + 页面正文（视频脚本）
```

当前支持**图文大纲 + 视频脚本**产出。爆款方法论与配图流程详见 [CONTENT_GUIDE.md](CONTENT_GUIDE.md)。

## 配图生成

每条内容自动产出 3–4 个配图 prompt，写入 Notion「配图描述」字段：

- **图1**：标注「封面图」，用于小红书首图，突出痛点或工具亮点
- **图2–4**：工具展示 / 操作效果 / 搞钱场景
- **截图提示**：需要用 Twitter 原文截图时会标注「⚠️建议用原文截图替代」
- **平台尺寸**：小红书 3:4 竖版 1080×1440，公众号首图 900×383
- **可选 API**：MiniMax image-01 文生图（与现有 LLM 同平台）

## 模块说明

| 模块 | 职责 | 输入 → 输出 |
|------|------|-------------|
| `data_fetcher` | 调用 RapidAPI Twitter 代理获取 List 推文，提取引用推文原文 | List ID → 标准化推文列表（含 quoted_text） |
| `ai_processor` | 调用 MiniMax M2.5 筛选 3 条 + 图文大纲 + 配图 prompt + 视频脚本 | 推文列表 → 结构化产出 |
| `notion_writer` | 写入 Notion 属性字段 + 视频脚本写入页面正文 | 结构化产出 → Notion Page |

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
NO_PROXY="*" python main.py
```

> `NO_PROXY="*"` 绕过本地代理，避免网络连接失败。

约 2–3 分钟后，Notion 数据库会新增 3 条图文大纲。适合视频的内容页面正文还会包含完整视频脚本。可配合 cron 定时运行（如每天早 9 点）。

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

| 字段 | 类型 | 说明 |
|------|------|------|
| 爆款标题 | Title | 3 个备选标题中的主标题 |
| 小白解读&搞钱脑洞 | Rich Text | 痛点 + 精译 + 解法 + SOP + 钩子 |
| 配图描述 | Rich Text | 3–4 张图的 prompt（图1 标注封面） |
| 原文内容 | Rich Text | 推文原文 |
| 原文链接 | URL | 推文链接 |
| 原文作者/账号 | Rich Text | 推文作者 |
| 引用原文 | Rich Text | 被引用/转发的推文原文（无引用时为空） |
| 引用作者 | Rich Text | 被引用推文的作者（无引用时为空） |
| 适合视频 | Select | 是 / 否 |
| 视频形式 | Select | 工具教程 / 行业观察 / 实战案例 / 其他 |
| 视频开场钩子 | Rich Text | 前 3 秒吸睛文案 |
| 关键词/Tags | Multi-select | 主题标签 |
| 数据来源平台 | Select | 固定 Twitter/X |
| 采集日期 | Date | 精确到分钟 |
| 流程状态 | Status | 默认 Drafting |

视频脚本写在**页面正文**中（不占属性字段），打开页面即可看到 6 段式结构化脚本。

完整字段设计详见 [REQUIREMENTS.md](REQUIREMENTS.md)。
