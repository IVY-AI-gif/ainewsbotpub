# CLAUDE.md — 给 Claude 的项目说明

这是一个 AI 自媒体选题流水线。**先读这份,再动手。**

## 用户是谁

中文 AI 自媒体创作者(小红书 + 公众号 + 视频号三号齐做),**非专业开发者**。
- 需要 **GUI 级别的指引**(在哪点、按什么键),不要只甩命令
- 能代办的操作尽量代办(改文件、跑脚本、提交 git)
- 用中文交流

## 这个项目在干嘛

每天从多源采集 AI 动态 → MiniMax 评分筛选 → 生成「今日选题卡」→(人工实测后)深度解读 → 落库 Notion。

**核心理念(护城河,别违背):机器只做到「选题卡」,实测 / 截图 / 一手感受必须人工。**
不要提议"全自动写作"——那条路产出的是没魅力的搬运内容,用户刻意不走。对标的是数字生命卡兹克的"一手体验"路线。

## 每天怎么跑

```bash
cd ~/ainewsbot
python3 main.py            # 抓取→评分→选题卡,一天可重复跑(自动去重)
python3 main.py --cards-only   # 只重新选题(更快)
```
深度解读:在 Notion 把某条「内容阶段」改成「选中待解读」→ 再跑 `python3 main.py`。

信源维护:
```bash
python3 scripts/audit_twitter_list.py       # 查 List 与名片漂移
python3 scripts/sync_sources_to_notion.py    # 刷新 Notion「信源名单」页
```

## 关键事实

- 模型:**MiniMax-M3**(.env 里设),比 M2.7 新但慢(整跑约 10 分钟)
- 数据源:Twitter List / HN / GitHub / 官方博客RSS / HF论文(**Reddit 已关**,云IP被屏)
- 评分:0-100 是模型**主观综合判断**,无公式;`BRIEF_MIN_SCORE=55` 是入库线
- 信源名单在 Notion 线上页(d1c38e09...),不在本地;`config/sources.json` 是给AI看的名片
- 文档分工(决策13):每个事实只写一处,prompt 内容只在代码、文档不复述

## 帮用户写作 / 润色文案时(最常见诉求)

用户主要用 Claude **帮写和润色三平台文案**。流程:
1. 读今天选题:`python3 scripts/今日选题.py`(打印今天选题卡全文)
   —— 用户也可能直接粘贴选题卡或自己的草稿,那就用粘贴的。
2. 严格按 `CONTENT_GUIDE.md` 的风格写:克制(不夸张词/不编造数字)、从业者视角、反差角度。
3. 平台区分:小红书=结论前置+大白话+情绪钩子;公众号=实测长文有逻辑;视频号=口播脚本。
4. **实测细节(亲手跑的结果/截图/真实感受)只能问用户要,不要替他编造**——这是项目护城河。

## 规格 / 方法论去哪查

- 字段、流水线规格 → `REQUIREMENTS.md`
- 写作方法论(克制原则/双线视角) → `CONTENT_GUIDE.md`
- 为什么这么设计 → `docs/decisions.md`(ADR,改设计就追加一条)
- 日常操作 → `操作手册.md`

## Git 纪律(重要)

- `private` 远程 = ainewsbot-private(推这里);`origin` = 公开仓,**不要推**
- **直接 push main 会被拦**,必须走分支 + PR + `gh pr merge --merge --delete-branch`
- `.env` 是 gitignore 的,**绝不打印密钥值**
