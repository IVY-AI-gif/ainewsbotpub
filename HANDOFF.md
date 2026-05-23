# Agent 交接文档

> 给下一个接手这个项目的 Cloud Agent / Cursor 会话看的。
> 上一个 agent 写在了分支 `cursor/multi-source-builder-line-77c2` 上，对应 PR：[#1](https://github.com/IVY-AI-gif/ainewsbot-private/pull/1)。

## TL;DR — 你接手时该做什么

1. `git fetch && git checkout cursor/multi-source-builder-line-77c2`
2. **不要**重写已经做好的部分（多源 + 双线 + Notion 写入），那块已经成熟
3. 你需要做的（按优先级）：
   - [ ] 用最新的 Secrets 跑一次端到端测试，确认整条流水线打通
   - [ ] 验证 Notion 数据库新字段 + 双线内容已经按预期写入
   - [ ] 根据用户后续需求迭代（见下方"待办池"）

## 项目快速回忆

- **项目本质**：多源情报聚合 → MiniMax M2.5 双线改写（小白副业党 + 独立开发者）→ Notion 数据库
- **核心改造**：上一个 agent 把单源 Twitter 的旧版本，升级成 5 数据源 + 双线产出（参考刘小排 BuilderPulse + AI 时代内容创作方法论）
- **关键文件**：
  - [`main.py`](main.py) — 三步流水线入口
  - [`modules/sources/`](modules/sources/) — 5 个数据源（base + twitter + hackernews + producthunt + github_trending + reddit）
  - [`modules/data_fetcher.py`](modules/data_fetcher.py) — 多源聚合编排器
  - [`modules/ai_processor.py`](modules/ai_processor.py) — System Prompt + 双线改写 + base URL 自适应
  - [`modules/notion_writer.py`](modules/notion_writer.py) — 写 Notion + 自动 ensure 新字段
  - [`README.md`](README.md) / [`REQUIREMENTS.md`](REQUIREMENTS.md) / [`CONTENT_GUIDE.md`](CONTENT_GUIDE.md) — 已全部更新

## 凭证 & Secrets 现状

用户已在 Cursor Dashboard → Cloud Agents → Secrets 配好。**新 VM 启动时全部会自动注入为环境变量**，代码不要硬编码：

| Secret 名 | 状态 | 备注 |
|-----------|------|------|
| `MINIMAX_API_KEY` | ✅ 已配（sk-cp Token Plan key，或新建的 sk-api 按量计费 key） | 代码已自动按前缀分发 base URL |
| `NOTION_API_KEY` | ✅ 已配 | 已共享多个页面 + 1 个数据库 |
| `NOTION_DATABASE_ID` | ✅ 已配 | 指向 `AI 自媒体内容流水线` 数据库（id `b64c8ae6-5ee3-4321-9257-614584d05976`） |
| `RAPIDAPI_KEY` | ✅ 已配 | twitter241 代理 |
| `TWITTER_LIST_ID` | ✅ 已配 | List ID `2018008547544760493` |
| `GITHUB_TOKEN` | ✅ 已配（绑 repo） | GitHub Search API 提速 |
| `PRODUCTHUNT_TOKEN` | ✅ 已配（绑 repo） | PH GraphQL Developer Token |

**用户已知的 Notion 父页面**：

- 顶级页面 `mmmmmmmon`（id `184fd8e4-8bf4-804e-ae28-d2a71cef49ef`）— 用户准备让我们在这下面建"AI 日报"等扩展库
- 数据库 `AI 自媒体内容流水线` — 当前主流水线落库点
- 还有：`自媒体数据指标`、`流水线`、`自动化指令` 等顶级页面已共享

## ⚠️ 关键踩坑记录（避免重复掉坑）

### 1. MiniMax 双 key 体系（重要）

MiniMax 有两种完全独立的认证体系，**不互通**：

| Key 前缀 | 来源 | 必须走的端点 |
|----------|------|--------------|
| `sk-api-...` | 按量计费（"接口密钥 → 创建新 API Key"） | `https://api.minimax.chat/v1` 或 `https://api.minimaxi.com/v1` |
| `sk-cp-...` | Token Plan & 积分（订阅套餐） | **必须** `https://api.minimaxi.com/v1`（国内）或 `api.minimax.io/v1`（海外） |

用错端点会返回 `401 invalid api key (2049)`。

代码里已经做了 `_resolve_minimax_base_url(api_key)` 自动按前缀路由：

```67:79:modules/ai_processor.py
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
```

如果未来 MiniMax 改端点，设 `MINIMAX_BASE_URL` 环境变量覆盖即可，不用改代码。

### 2. Cursor Secrets 同步机制（影响测试节奏）

- Secrets 在 **VM 首次启动**时一次性注入
- 启动后再加 / 改的 secret，**当前 VM 拉不到**
- 所以**改完 secret → 必须重新发起新的 Cloud Agent 任务**才能生效
- "All Repositories" scope 在某些 cloud agent 上不生效，**绑定到具体 repo（`ivy-ai-gif/ainewsbot-private`）才稳**

### 3. Reddit 在云 IP 上 403

Reddit 公开 JSON 对云服务器 IP 限流严格，会返回 403。在 Cloud Agent 上跑这个数据源**预期会拉到 0 条**，这不是 bug。

解决路径（暂未做）：改造为 OAuth 调用 `oauth.reddit.com`，需要用户额外创建 Reddit 应用拿 client_id / client_secret。**优先级低**，因为其他 4 源已经够用。

### 4. GitHub Search API 查询语法

GitHub Search 不支持带括号的 OR 表达式 + 单引号短语。代码已改为多关键词分别查询再合并去重（见 `modules/sources/github_trending.py` 的 `DEFAULT_KEYWORDS`）。如果加新关键词，**逐个加进去**，不要拼成一个大 OR 字符串。

### 5. Notion API 权限边界

- Integration 能访问 / 修改：**只有显式共享给它的页面 / 数据库**
- 在 workspace 根目录建顶级页面：默认 Internal Integration **不能**做（需要 workspace-level access）
- 在已共享的父页面下建子页面 / 子数据库：✅ 能
- 用 `notion.search(query='', page_size=10)` 可以列出当前 Integration 能看到的全部内容（调试常用）

### 6. Notion 数据库 select 选项自增

Notion API 在写入 select / multi_select 时，**如果字段值是新选项名，会自动创建**这个选项。所以 `数据来源平台`、`适合人群` 这类字段不需要预先在 schema 里加完所有选项。

## 已知端到端测试结果

由上一个 agent 在 sk-cp 旧 key 状态下测过：

- ✅ Twitter 数据源：拉到 20 条
- ✅ Hacker News：拉到 5 条（score ≥ 80）
- ✅ GitHub Trending：5 条（min_stars=500, exclude_commercial=True）
- ⏭️ Reddit：云 IP 403，跳过
- ⏭️ Product Hunt：缺 token 时自动跳过
- ❌ MiniMax：旧 key 401（用户已重置 → 你接手时应该已修复）
- 整条流水线在 LLM 步骤断开，**Notion 写入步骤未实测**（但代码逻辑已 smoke test 过）

## 你接手时的标准动作

```bash
# 1. 拉最新代码
git fetch origin
git checkout cursor/multi-source-builder-line-77c2
git pull

# 2. 安装依赖（如果新 VM）
pip install -r requirements.txt

# 3. 验证 secrets 全部注入
python3 -c "
import os
keys = ['MINIMAX_API_KEY','NOTION_API_KEY','NOTION_DATABASE_ID',
        'RAPIDAPI_KEY','TWITTER_LIST_ID','GITHUB_TOKEN','PRODUCTHUNT_TOKEN']
for k in keys:
    v = os.getenv(k)
    print(f'{k:<22} = {\"OK\" if v else \"MISSING\"}')"

# 4. 小批量端到端测试（推荐先用 4 源，跳过 Reddit）
ENABLED_SOURCES=twitter,hackernews,producthunt,github \
HN_FETCH_LIMIT=5 GH_FETCH_LIMIT=5 PH_FETCH_LIMIT=5 \
AI_PICK_LIMIT=3 \
python3 main.py

# 5. 检查 Notion 数据库是否有新行 + 新字段
```

## 待办池（用户后续会迭代的方向）

按优先级 / 可能性排序：

### P0：本次没跑通的端到端测试（接手第一件事）

- [ ] 用新 MiniMax key 跑通 4 源端到端，验证 Notion 写入
- [ ] 用户实际查看 Notion 数据库新字段（推荐理由 / 反差角度 / 适合人群 / 独立开发者解读 / 互动指标）是否符合预期
- [ ] 如果 prompt 输出质量不好，调 `SYSTEM_PROMPT`（在 `modules/ai_processor.py` 顶部）

### P1：用户提及的可能扩展

- [ ] **BuilderPulse 风格的「AI 日报」独立数据库**：在 `mmmmmmmon` 父页面下建一个新数据库，每天产出一条 row + 一个 detail page，包含 7 大固定模块（独立开发新品 / GitHub 潜力 / 用户痛点 / 增长工具 / 趋势 / 反直觉 / 历史回顾）。需要新增 `modules/daily_report.py` 模块。
- [ ] **「精选 / 全量」二级数据库**：仿对方产品界面，全量数据进一个 source 库，AI 筛选后的精品进一个 picked 库，前端可以分开看。
- [ ] **Reddit OAuth 改造**：解决云 IP 403。
- [ ] **顶 / 踩反馈回流到 Prompt**：用户在 Notion 数据库给条目打"顶/踩"，下次运行时把历史好/差案例 few-shot 给 LLM。

### P2：质量提升

- [ ] 重复条目去重（多源同一新闻被抓多次）
- [ ] 历史回顾模块（沉寂项目突然复活的检测）
- [ ] 内容创作 KPI 自动跟踪（公众号常读/赞阅/转阅/完读率回流）

## 用户工作风格备忘

- 中文回复（用户在 user_rule 里明确要求）
- 用户对技术细节理解扎实，但对"我能 / 不能做"边界容易困惑（比如"是不是要那么多授权"、"VM 是什么"），**主动给清晰对比表 + 具体步骤**比较受用
- 用户偏好**先看到效果再决定下一步**，不要一次性提太多扩展方向
- 用户的 GitHub 是 `ivy-ai-gif`，账号 / Notion / 项目通过她自己 Mac 上 `/Users/ivy/我的项目/ainewsbot-private/.env` 管理（你拿不到 .env，凭密钥靠 Cursor Secrets）
- 用户喜欢拍截图沟通，**有截图就直接看截图**，不要让她描述

## 用户回看修改的方式

用户会通过这两个地方看你的更新：

1. **GitHub PR 页面**：[https://github.com/IVY-AI-gif/ainewsbot-private/pull/1](https://github.com/IVY-AI-gif/ainewsbot-private/pull/1) —— 每次 commit + push 后这里能看到 diff
2. **本地 git pull**：`git pull origin cursor/multi-source-builder-line-77c2` —— 拉到本地 IDE 里看

你新做的工作可以选择：
- 继续在同一分支 `cursor/multi-source-builder-line-77c2` 上加 commit（用户在同一个 PR 看进展）
- 或开新分支 + 新 PR（适合做较独立的功能，比如 AI 日报）

## 关键命令速查

```bash
# 看当前可启用的数据源
python3 -c "from modules.data_fetcher import SOURCE_REGISTRY; print(list(SOURCE_REGISTRY.keys()))"

# 单独测一个数据源（不调 LLM，不写 Notion）
ENABLED_SOURCES=hackernews python3 -c "
from modules.data_fetcher import fetch_all
items = fetch_all()
for it in items[:3]:
    print(it['source_label'], '|', it['title'][:60])"

# 看 Notion Integration 当前能访问什么
python3 -c "
import os
from notion_client import Client
n = Client(auth=os.getenv('NOTION_API_KEY'))
for r in n.search(query='').get('results', [])[:20]:
    t = ''
    if r['object'] == 'page':
        for k, v in (r.get('properties') or {}).items():
            if v.get('type') == 'title' and v.get('title'):
                t = v['title'][0]['plain_text']
    elif r['object'] == 'database' and r.get('title'):
        t = r['title'][0]['plain_text']
    print(r['object'], r['id'], '→', t)"
```

---

**写这份交接文档的 agent 最后一次提交：**

```bash
$ git log --oneline -n 5
d895d8c fix(minimax): auto-resolve base URL by API key prefix
b62deb8 docs: rewrite README / REQUIREMENTS / CONTENT_GUIDE for multi-source + dual-line
1ff1bbf feat(pipeline): dual-line audience + multi-source aggregation
f7e90ea feat(sources): introduce multi-source data fetch package
7059cc4 feat: 视频脚本写入页面正文 + 引用推文独立字段 + 信源44人 + 文档同步
```

祝顺利。
