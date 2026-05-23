# 设计决策记录（ADR）

本文档记录项目关键设计决策。每条决策一旦写下不再原地修改；如果决策被推翻，新增一条标 `❌ 已废弃（被决策 N 替代）`，并保留旧条目供回溯。

## 怎么写新决策

每次做了一个有"为什么这么选"价值的决策，按下方模板追加一条。

**判断标准**：未来 3 个月后的协作者会不会问"为什么当初这么做"？
- 会问 → 写一条
- 不会问 → 不写（不为写而写）

ADR ≠ TODO 清单。待办放 GitHub Issues，**本文档只记录已发生的决策**。

## 模板

```markdown
## 决策 N：标题（动词 + 宾语）

**状态**：✅ 已采用 / 🟡 试验中 / ❌ 已废弃（被决策 M 替代）
**日期**：YYYY-MM-DD

### 背景
3-5 句话讲清楚问题是什么、当时面对什么约束。

### 选项
- A：xxx。优点 / 缺点。
- B：xxx。优点 / 缺点。
- C：xxx。优点 / 缺点。

（如果没有真正考虑过其他选项，可省略本段。）

### 决定
选 X，因为 ……

### 后果
- 受影响的代码 / 工作流：……
- 后续若想反悔需要做的事：……
```

---

## 决策 1：采用 MiniMax 作为唯一 LLM 提供方

**状态**：✅ 已采用
**日期**：2026-05

### 背景
项目需要一个中文友好、调用成本低、OpenAI 兼容协议的 LLM，用于评分筛选 + 双线解读 + 视频脚本生成。

### 决定
默认 `MiniMax-M2.7`（可通过 `MINIMAX_MODEL` 环境变量切换其他 MiniMax 模型）。

理由：中文网感好、价格低、走 OpenAI SDK 集成成本低。

### 后果
- 强依赖 MiniMax 的端点 / 计费体系
- 出现配额或路由问题时按决策 2 处理
- 若未来换 LLM 提供方，主要改 `modules/ai_processor.py`（约 200 行）

---

## 决策 2：MiniMax 端点按 API Key 前缀自动路由

**状态**：✅ 已采用
**日期**：2026-05

### 背景
MiniMax 有两套独立鉴权体系，互不打通：
- `sk-cp-` (Token Plan)：必须走 `api.minimaxi.com` 或 `api.minimax.io`
- `sk-api-` (按量计费)：必须走 `api.minimax.chat` 或 `api.minimaxi.com`

用错站会返回 `401 invalid api key (2049)`。

### 决定
代码层按 key 前缀自动选 base URL（`modules/ai_processor.py:_resolve_minimax_base_url`）。`MINIMAX_BASE_URL` 环境变量可显式覆盖。

### 后果
- 切换 key 时无需改代码 / 环境变量
- 若 MiniMax 未来改端点，设 `MINIMAX_BASE_URL` 即可临时绕过

---

## 决策 3：受控词表 + 自由标签并存

**状态**：✅ 已采用
**日期**：2026-05

### 背景
早期版本 `关键词/Tags` 字段对 LLM 完全开放，累积到 276 个 options 后失去过滤和复盘能力（无法按主题追踪）。

### 选项
- A：全部受控 — 牺牲灵活性
- B：全部自由 — 重回失控
- C：受控 + 自由分两层 — 关键维度强受控，长尾自由打

### 决定
方案 C。分两层：
- **强受控字段**（`modules/ai_processor.py` 顶部常量 + `_filter_controlled()` 过滤越界）：
  - `tech_directions`（12 项：Agent / 推理 / RAG / 多模态 / 代码智能 / 视觉生成 / 视频生成 / 训练优化 / 评测基准 / 行业动态 / 工具与生态 / 用户痛点）
  - `selection_signals`（6 项：原文权威 / 数据点强 / 反差视角 / 复刻潜力 / 商业潜力 / 社区热度）
  - `target_audiences`（3 项：小白副业党 / 独立开发者 / 两者皆可）
- **自由字段**：`关键词/Tags`，LLM 可自由打但 prompt 限制每条 ≤ 5 个

### 后果
- 改受控词表必须同步两处：`modules/ai_processor.py` 常量 + `config/sources_config.json` 的 `controlled_vocabularies` 段
- Notion 视图按"技术方向"/"入选信号"过滤是稳定可用的

---

## 决策 4：SYSTEM_PROMPT 采用「克制四原则」

**状态**：✅ 已采用
**日期**：2026-05

### 背景
早期 prompt 含大量"小红书爆款"要求：FOMO / 搞钱 SOP / 高频 emoji / "外网炸了"兜底等，输出大量过度承诺与编造数字（如 "月入过万"、"省 30%"、"领先同行 3 个月"）。这种风格与目标用户（AI 行业从业者）的口味不匹配。

### 决定
SYSTEM_PROMPT 顶部固定四条原则，所有写作要求都在这四条约束下：

1. **保持克制**：禁用"颠覆 / 革命 / 突破 / 月入过万 / 领先同行 X 个月"等夸张词
2. **不编造数字**：原文未给出的具体数字一律不写；热度用定性表述
3. **不确定显式标注**：推测性判断必须以「（推测）」或「（待验证）」标注
4. **从业者视角，可验证**：每条引用都能从原文链接追溯

### 后果
- 输出质量从"小红书 KOL 口吻"切到"行业从业者口吻"
- 改 prompt 时这四条不能砍，砍了就破坏整个克制风格
- 写新方法论文档（`CONTENT_GUIDE.md`）时必须围绕这四条展开，不能与之冲突

---

## 决策 5：保留 `小白解读&搞钱脑洞` Notion 字段名不重命名

**状态**：✅ 已采用
**日期**：2026-05

### 背景
重写 prompt 后，内部 JSON schema 字段从 `money_sop` 改成 `practical_application`，但 Notion 数据库里的字段名是早期命名的 `小白解读&搞钱脑洞`，已有大量历史数据关联。

### 选项
- A：在 Notion 新建中性命名的字段，旧字段双写或废弃 — 兼容稳但 schema 冗余
- B：保留旧字段名，写入的内容是新版克制版 — 命名落差，但零迁移成本
- C：直接改字段名 — 会丢失历史 select / 视图配置

### 决定
方案 B。代码内部字段名中性化，Notion 字段名保留；如需重命名由用户在 Notion UI 自己改名（已有数据不会丢失）。

### 后果
- 读代码的人会看到 `body_consumer` 和 Notion 字段名 `小白解读&搞钱脑洞` 有命名落差
- 已在 `README.md > Troubleshooting > Notion 字段历史命名` 段说明
- `modules/notion_writer.py:140-143` 注释解释了字段名为历史命名

---

## 决策 6：Notion select option 创建时不指定 color

**状态**：✅ 已采用
**日期**：2026-05

### 背景
Notion 的 `databases.update` 在已存在的 select option 上提供新 color 会返回 `400 Cannot update color of select with name: X.`。首次 ensure 失败会连锁导致新增字段不被创建，进而让 `pages.create` 触发 fallback 把所有新字段剥掉。

### 决定
`modules/notion_writer.py:_select_options()` 只输出 `{"name": ...}`，不带 color。Notion 会自动分配（新选项）或保留（已存在选项）颜色。

### 后果
- 数据库 select 颜色由用户在 Notion UI 自己挑（一次性事情）
- 代码层不再有 color 冲突风险

---

## 决策 7：不在 repo 维护 agent 交接文档

**状态**：✅ 已采用
**日期**：2026-05

### 背景
早期 repo 有 `HANDOFF.md`，混合了项目说明、设计决策、临时待办池、"上一个/下一个 agent" 叙事。这种结构存在两个问题：
1. **污染项目印象**：每个新协作者 / 新 agent 看到"上一个人留的笔记"，项目像二手货而非首发设计
2. **混淆文档类型**：永久信息和临时信息混在一起，永久部分价值被时效部分稀释

### 决定
按文档生命周期分离：

| 内容类型 | 落地位置 |
|---|---|
| 项目说明 / 故障排查 | `README.md`（含 Troubleshooting 段） |
| 字段规格 / 流水线 | `REQUIREMENTS.md` |
| 内容方法论 | `CONTENT_GUIDE.md` |
| 设计决策 | 本文档 `docs/decisions.md` |
| 临时会话交接 | 对话消息，**不入 repo** |
| 待办 | GitHub Issues |

### 后果
- 后续协作者读 repo 时看到的都是"项目当前状态"，不是"上一个人的待办"
- 跨会话 / 跨 agent 的状态交接通过对话消息或 Issues 完成
- 写本文档新条目时必须保持客观陈述风格，**禁用第二人称指令**（"你应该 ……"）和 agent 视角（"上一个 agent 留下"）

---

## 决策 8：用顶层 `main_title` 字段统一 Notion title 来源

**状态**：✅ 已采用
**日期**：2026-05

### 背景
早期 `_merge_with_originals` 选 title 的逻辑是：

```python
main_title = titles[0] if titles else builder.opportunity[:30] or ...
```

当 `target_audience=独立开发者` 时，`consumer_line` 为 null（按 prompt 要求），导致 `titles=[]`，直接走 `builder.opportunity[:30]` —— **在句子中段硬切 30 字**。实际写入 Notion 的标题变成「ZeroLang的出现填补了「专门为AI Agent工作流设」这种引号未闭合、句意不完整的片段。

### 选项
- A：让 `builder_line` 也产出标题字段 — schema 复杂、与 `consumer_line.titles` 概念重叠
- B：让 `consumer_line.titles` 强制必填（不论 target_audience） — 概念混淆，"小红书短标题" 字段名与独立开发者场景不匹配
- C：智能 fallback（取 opportunity 第一完整句） — 只能改善 fallback，不能根治
- D：JSON 顶层加共用 `main_title` 字段 — 与受众线解耦，所有条目都有合规标题

### 决定
方案 D。在 SYSTEM_PROMPT 步骤 6 新增 `main_title` 字段（≤30 字、一句完整的话不能断尾、不论 target_audience 都必填）。`consumer_line.titles` 保留作为小红书 / 公众号短图文标题（≤20 字 × 3 个），两者互补。

代码 `_pick_main_title()` 按 4 级 fallback 选标题，全部避免在句子中段切：
1. LLM 顶层 `main_title`（新 schema 强制必填）
2. `consumer_line.titles[0]`
3. `builder.opportunity` 第一完整句（按中英文句号 / 换行切，最多 40 字，超长用省略号收尾）
4. 原文标题 → "（无标题）"

### 后果
- 所有 target_audience 类型的条目都有合规标题
- Notion 列表视图标题不再出现中段断尾
- `_first_complete_sentence()` 工具可在未来其他 fallback 场景复用
- LLM 偶发不守 ≤30 字硬约束（实测有 34-38 字的偏差），但因为是完整句子，列表视图依然可读

---

## 决策 9：流水线拆为「素材简报 + 深度解读」两步

**状态**：✅ 已采用
**日期**：2026-05

### 背景
原流水线是一步到位：30-50 条候选全部送进 LLM，一次性完成评分 + 筛选 top N + 双线解读 + 视频脚本。这个设计在两个使用场景下暴露了问题：

1. **自媒体创作**：输出的双线解读是 AI 选角度、AI 写稿，创作者全程没有参与决策。任何人用同一套系统产出的内容几乎一样，缺乏个人观点和品牌辨识度。
2. **个人情报源**：LLM 只挑 top 5 做深度解读，其余 25-45 条直接丢弃。创作者无法浏览全貌、发现自己感兴趣但 LLM 评分不高的条目。

核心矛盾：创作者需要在「选题」和「角度」两个环节注入自己的判断，但原流水线把这两步都交给了 AI。

### 选项
- A：在原有一步到位流程上加后处理 — 不解决选题权问题
- B：拆成两步，中间插入人工决策环节 — 创作者掌控选题和角度，AI 做深度展开
- C：全量做深度解读（30-50 条全写双线）— token 消耗大、信噪比低

### 决定
方案 B。流水线拆成两步：

**Step 1 — 素材简报** `brief_content()`
- 对全部候选做轻量研判（评分 + 一句话摘要 + 角度提示 + 关联检测）
- 全量写入 Notion，`内容阶段=素材`
- 不生成 consumer_line / builder_line / video_script

**Step 2 — 深度解读** `deep_process()`
- 创作者在 Notion 中浏览素材，选中感兴趣的条目（`内容阶段` 改为 `选中待解读`），可在「我的角度」字段写自己的想法
- LLM 围绕创作者的角度做完整双线解读
- 结果回写到已有 Notion 页面，`内容阶段` 变为 `解读完成`

**命令行**：
```
python main.py              # 两步都跑
python main.py --brief-only # 只跑素材简报
python main.py --deep-only  # 只跑深度解读
python main.py --legacy     # 兼容旧一步到位流程
```

### 后果
- 创作者掌控选题权（浏览全量素材、自主挑选）和角度权（「我的角度」字段注入个人思考）
- AI 的角色从「替你写稿」变成「帮你展开」：素材简报给提示，深度解读围绕你的角度展开
- MiniMax token 消耗更合理：素材简报轻量（全量但每条输出短），深度解读只在选中条目上做
- Notion 新增 5 个字段：一句话摘要 / 角度提示 / 我的角度 / 关联条目 / 内容阶段
- 旧流程通过 `--legacy` 保留，不影响既有用法
- `modules/ai_processor.py` 新增 `BRIEF_SYSTEM_PROMPT` / `DEEP_SYSTEM_PROMPT` 两套 prompt
