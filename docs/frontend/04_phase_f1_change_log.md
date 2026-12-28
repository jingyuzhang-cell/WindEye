# 04 Phase F1 变更记录

> 阶段：Frontend Phase F1 — 五大模块前端页面框架正式落地
> 日期：2026-09-09

## 新增页面

| 页面 | 类型 | 说明 |
|---|---|---|
| `src/components/FeaturePlaceholder/` | 通用组件 | 统一待开发占位组件（title/description/plannedCapabilities/status） |
| `pages/KnowledgeGraph/IndicatorSystem` | PLACEHOLDER | 1.1 演化机理指标体系 |
| `pages/KnowledgeGraph/Overview` | Wrapper | 1.2 图谱总览 → GeneralPage |
| `pages/KnowledgeGraph/Build` | 整合壳 | 1.3 三阶段构建（主体层/风险特征层/法规层 Tabs） |
| `pages/KnowledgeGraph/FeatureKB` | Wrapper | 1.4 特征知识库 → FeaturePage |
| `pages/KnowledgeGraph/Quality` | PLACEHOLDER | 1.5 图谱质量评价 |
| `pages/Governance/Compliance` | Wrapper | 2.1 合规性指标体系 → ComplianceEvaluation |
| `pages/Governance/CollaborativeSupervision` | 整合壳 | 2.2 协同监管（异常群体分析/风险传导分析/协同监管/风险监管名单 Tabs） |
| `pages/Governance/TieredSupervision` | PLACEHOLDER | 2.3 分级动态监管 |
| `pages/Governance/Sampling` | PLACEHOLDER | 2.4 动态随机抽样 |
| `pages/Dataset/ClassificationSystem` | PLACEHOLDER | 3.1 分层分类分级体系 |
| `pages/Dataset/DataCollection` | PARTIAL | 3.2 多领域数据采集（页面占位，SSE hook 备注） |
| `pages/Dataset/InstructionPipeline` | PLACEHOLDER | 3.3 多领域微调指令集构建 |
| `pages/Dataset/Management` | PLACEHOLDER | 3.4 数据集管理 |
| `pages/Dataset/Quality` | PLACEHOLDER | 3.5 数据集质量评价 |
| `pages/TrustedEvaluation/Tasks` | PLACEHOLDER | 4.1 评测任务 |
| `pages/TrustedEvaluation/AgentScheduler` | PLACEHOLDER | 4.2 Agent任务调度 |
| `pages/TrustedEvaluation/SkillEvaluation` | PLACEHOLDER | 4.3 Skill工具评测执行 |
| `pages/TrustedEvaluation/Results` | PLACEHOLDER | 4.4 评测任务、评测结果存取 |
| `pages/SystemAdmin/AuditLogs` | Wrapper | 5.1 审计日志 → System/AuditLogs |
| `pages/SystemAdmin/ApiLogs` | Wrapper | 5.2 API日志 → System/ApiLogs |

## Wrapper（re-export，真实实现只有一套）

| 新页面 | 旧页面 |
|---|---|
| `KnowledgeGraph/Overview` | `pages/GeneralPage.tsx` |
| `KnowledgeGraph/FeatureKB` | `pages/FeaturePage.tsx` |
| `Governance/Compliance` | `pages/ComplianceEvaluation` |
| `SystemAdmin/AuditLogs` | `pages/System/AuditLogs` |
| `SystemAdmin/ApiLogs` | `pages/System/ApiLogs` |

## 修改路由（`frontend/config/routes.ts`）

- 新增 5 个一级菜单：`/knowledge-graph`（重构为子菜单）、`/governance`、`/dataset`、`/trusted-evaluation`、`/system-admin`。
- 新增 20 个正式二级路由。
- 首页 `/` 重定向：`/knowledge-build/risk-event` → `/knowledge-graph/overview`。

## 旧路由（全部保留，隐藏菜单）

| 旧路由 | 处理 |
|---|---|
| `/knowledge-build` 及其子路由 | `hideInMenu: true` |
| `/knowledge-graph/subject`、`/event`、`/feature`、`/regulation` | 保持原样 `hideInMenu: true` |
| `/community-discovery` | 保持原样 `hideInMenu: true` |
| `/knowledge-qa` | 新增 `hideInMenu: true` |
| `/compliance-evaluation` | 新增 `hideInMenu: true` |
| `/system/admin` | 新增 `hideInMenu: true` |
| `/system/users`、`/system/roles`、`/system/permissions` | 保持原样 `hideInMenu: true` |
| `/system/audit-logs`、`/system/api-logs` | 保持原样 `hideInMenu: true` |
| `/welcome` | 保持原样 `hideInMenu: true` |

## 修改 API

```
修改 API 数量：0
新增虚构 API 数量：0
```

## 后端修改

```
修改文件数：0
```

## 菜单国际化

- `src/locales/zh-CN/menu.ts`：更新 `menu.knowledge-graph` 为「事理知识图谱」，新增 25 个新菜单键。

## 其他

- 未删除任何旧页面、旧路由、旧组件。
- 未修改 `access.ts` 权限逻辑（沿用现有权限点）。
- 未新增后端接口封装文件（无真实接口时不建空封装）。

---

# Phase F1.1 模块二（协同治理方法）页面设计优化

> 日期：2026-09-09。菜单仍为 4 个二级菜单，复杂能力收进页面内部（Steps/Tabs）。

## 2.1 合规性指标体系

- 保持不变：继续 re-export `ComplianceEvaluation`（真实能力全保留）。
- 该页面只负责指标体系本身，不含风险名单/抽样内容。

## 2.2 协同监管（工作台重构）

- 顶部 `Segmented` 双视图：`风险分析` / `监管名单`。
- 风险分析视图：
  - 分析对象表单（主体/事件、时间范围、风险类型、「开始分析」）；参数联动待接入，当前各步骤可独立使用（页面内 Alert 说明）。
  - 四阶段 `Steps`（证据子图 → 群体发现 → 风险传导 → 治理报告），点击步骤联动切换 Tab。
  - `Tabs`：四阶段均复用 `KnowledgeQA` 工作台对应右侧面板（graph / community_discovery / transmission / risk），通过 `agentStore.setState({ activeRightPanel })` 切换，共享同一真实分析链路（不复制业务代码）。
- 监管名单视图：
  - 筛选 `Segmented`：全部 / 重点监管 / 一般监管 / 观察（不再使用“黑名单/白名单”作为菜单概念）。
  - 表格列结构 + 空数据说明（后端未接入，结构预览）。

## 2.3 分级动态监管（结构预览）

- 顶部四级状态卡（Ⅰ低风险/Ⅱ一般风险/Ⅲ较高风险/Ⅳ高风险，数值显示“—”）。
- `Tabs`：监管状态总览 / 主体分级 / 等级变更记录，数据区均为空态说明，不展示模拟数据。

## 2.4 动态随机抽样（结构预览）

- `Tabs`：抽样配置 / 候选样本库 / 抽样结果。
- 抽样配置表单可填写，「开始抽样」禁用（后端未接入）。
- 候选样本库、抽样结果表格列结构 + 空态说明；操作按钮（重新抽样/导出名单/生成监管任务）禁用。

## 变更文件

- `src/pages/Governance/CollaborativeSupervision/index.tsx`（重构）
- `src/pages/Governance/TieredSupervision/index.tsx`（重构）
- `src/pages/Governance/Sampling/index.tsx`（重构）
- `docs/frontend/02/04/05`（同步更新）

修改 API 数量：0；新增虚构 API：0；后端修改：0。

---

# Phase F1.5 分级动态监管与动态随机抽样合并为「监管名单维护」

> 日期：2026-09-09。

- 新增 `Governance/Watchlist` 页面（路由 `/governance/watchlist`，菜单名「监管名单维护」），两个子 Tab：
  - 黑名单 · 分级动态监管抽样：四级状态卡 + 分级规则配置（阈值）+ 黑名单列表
  - 白名单 · 动态随机抽样：PPS 抽样配置 + 候选样本库 + 抽样结果
- 旧路由 `/governance/tiered-supervision`、`/governance/sampling` 重定向到 `/governance/watchlist` 并隐藏菜单。
- 旧页面目录 `Governance/TieredSupervision`、`Governance/Sampling` 保留不删除。
- 无真实后端：全部为结构预览，不展示模拟数据，执行按钮禁用。
- 修改文件：`src/pages/Governance/Watchlist/index.tsx`（新增）、`config/routes.ts`、`src/locales/zh-CN/menu.ts`；API 修改 0；后端修改 0。

## TypeScript baseline（存量错误记录）

- `src/pages/RiskEventCrawl/index.tsx:1` — `Module '"antd"' has no exported member 'PageHeader'`（antd v5 已移除 PageHeader）。
- 该文件为遗留页面，无路由挂载，非本阶段改动引入；按“只修复本次改动引入的错误”原则记录 baseline，不修改。

---

# Phase 2 风险监管名单管理（已完成）

> 日期：2026-09-09。

## 数据库

- `db/models.py` 新增 `Blacklist`（五级 risk_level 1-5、risk_score、source、status 软删除）与 `Whitelist`（weight、sampled_times、last_checked_at）ORM 模型，首次请求时懒建表（create_all，幂等）。

## 后端 API（`backend/api/governance_list_routes.py`，prefix `/api/v1/governance/list`）

- 黑名单：GET `/blacklist`（keyword/risk_level/source/status/page/pageSize）、POST `/blacklist`（同名生效去重合并）、PUT/DELETE `/blacklist/{id}`（软删除 status=0）、GET `/blacklist/export`（CSV）、POST `/blacklist/import`（501 待后续）。
- 白名单：同构。
- 无 MySQL 时内存 dev store 兜底；操作写入 `sys_operation_log`（blacklist_create/update/delete、whitelist_* 等，复用 audit_service）。
- `api/router.py` 注册新路由。

## 前端

- `src/api/governanceList.ts`：名单 API 封装（request）。
- `SupervisionList/BlackList.tsx`：真实 CRUD（筛选/五级统计卡/表格/新增编辑抽屉/移出/导出）。
- `SupervisionList/WhiteList.tsx`：真实 CRUD（筛选/表格/抽屉/移出/导出）。
- `StepPanels.tsx` 治理报告面板新增「加入监管名单」按钮：读取报告主体/评分/摘要 → POST 黑名单（source=auto_analysis）。
- 样本库管理 Tab 与抽样区保持 Coming Soon（Phase 3/4）。

## 实测

- 后端：CREATE→QUERY→DELETE（软删后 status=1 不可见）全链路通过；白名单同。
- 浏览器：监管名单维护黑/白名单真实列表、手工新增保存成功、治理报告→加入监管名单→名单页出现“徐工集团工程机械股份有限公司 · 自动分析 · 生效”。

## 停止边界

- 未开始 Phase 3（样本库）、Phase 4（抽样）、Phase 5（任务闭环）。导入接口（501）留待后续迭代。

---

# Phase 3 两级抽样算法 API（已完成）

> 日期：2026-09-09。详见 `docs/Phase3_sampling完成报告.md`。

- `db/models.py` 新增 `SamplingBatch`、`SamplingResult`。
- `modules/governance/sampling/`：schemas + 算法服务（分级比例 / PPS，固定种子可复现）。
- `api/governance_sampling_routes.py`：POST `/blacklist`（分级比例）、POST `/whitelist`（PPS + 回流）、GET `/batches`、GET `/batches/{id}/results`，接入审计。
- 实测：配额 5/10/20/30/35 ✓、seed=42 两次结果一致 ✓、高权重主体入选 ✓、批次/结果查询 ✓、抽样回流 ✓。
- 前端未改动（Phase 4 开发）；测试数据已清理。

---

# Phase 0 基础准备（已完成）

> 日期：2026-09-09。

- 接口盘点：`docs/frontend/07_phase0_接口契约.md`（分析链路 6 接口输入输出 + 名单/抽样/任务待新增契约）。
- 页面骨架：新增 `Governance/SupervisionList/{index,BlackList,WhiteList,SampleLibrary}.tsx`（黑名单五级、白名单、样本库管理三个 Tab），路由 `/governance/watchlist` 指向新组件；旧 `Governance/Watchlist` 目录保留。
- 后端修改 0；API 修改 0。

# Phase 1 协同监管四步分析闭环（已完成）

> 日期：2026-09-09。

- 新增 `governanceStepStore.ts`：五步状态机（Step0 风险事件识别 + 证据子图/群体发现/风险传导/治理报告），状态 pending/running/success/failed，支持级联失效与单步重跑。
  - Step0：上传（`pipeline/uploads`）→ Dify 管线（`pipeline/run`，end_stage=resolve）→ 轮询 `pipeline/status` → `pipeline/entities` 解析主体/事件（复用风险特征层 Dify 工作流链路）。
  - Step1：`graph/search-all` → `currentSubgraph`（归一化）。
  - Step2：`governance/community-discovery`（复用 store action）→ `communityDiscoveryData`。
  - Step3：`governance/risk-paths`（原生 fetch 无超时）→ `riskTransmission`。
  - Step4：`governance/compliance-report`（携带预计算 community/risk）→ `riskReport`。
- 新增 `StepPanels.tsx`：四面板由分步结果直接驱动（不经过问答会话机制，避免 session 恢复覆盖）：
  - 证据子图 → `EnhancedGraphPanel`；群体发现 → `CommunityDiscoveryPanel`；风险传导 → `RiskTransmissionPanel`；治理报告 → 轻量报告视图（executiveSummary/keyFindings/recommendations/governanceActions）。
- 页面：五步 Steps + 当前步执行卡（上传/开始识别、执行本步/重新执行本步）+ 手动主体输入（跳过 Step0）+ 识别主体勾选。
- 实测（主体：徐工集团工程机械股份有限公司，手动模式）：证据子图 1252 节点/1567 关系、群体发现 7 个群体、治理报告生成（评分 88、低风险）；风险传导本次返回 0 条路径（真实算法结果）。
- 待验证：Step0 上传真实风险事件文件（需 Dify 服务 + 分钟级管线耗时）。
- 后端修改 0；API 修改 0。

---

# Phase F1.2 协同监管四流程对齐智能问答

> 日期：2026-09-09。

- 协同监管「风险分析」视图的流程改为智能问答四大流程：
  ① 证据子图 → ② 群体发现 → ③ 风险传导 → ④ 治理报告。
- 四个 Tab 均复用 `KnowledgeQA` 工作台对应右侧面板（`graph` / `community_discovery` / `transmission` / `risk`），
  通过 `useAgentStore.setState({ activeRightPanel })` 在挂载时切换面板，agentStore 全局共享同一分析链路。
- `CommunityDiscovery` 独立页面不再挂载于协同监管（旧路由保留兼容）。
- 修改文件：`src/pages/Governance/CollaborativeSupervision/index.tsx`；API 修改 0；后端修改 0。

---

# Phase F1.3 协同监管四面板独立复用（隐藏问答框）

> 日期：2026-09-09。

- `KnowledgeQA` 新增可选 prop `hideChat`（默认 `false`）：`true` 时隐藏会话侧栏（ChatSidebar）
  与问答输入区（WorkspaceContainer），仅保留右侧分析面板，用于独立面板复用场景。
- 协同监管四个 Tab（证据子图/群体发现/风险传导/治理报告）以 `<KnowledgeQA hideChat />` 独立面板模式挂载，
  面板切换仍通过 `activeRightPanel` 联动，数据由 agentStore 共享。
- 旧路由 `/knowledge-qa` 不传 `hideChat`，问答框完整保留。
- 修改文件：
  - `src/pages/KnowledgeQA/index.tsx`（新增 hideChat 模式，不改业务逻辑）
  - `src/pages/Governance/CollaborativeSupervision/index.tsx`
- API 修改 0；后端修改 0。

---

# Phase F1.4 协同监管接入真实四步分析

> 日期：2026-09-09。

- 协同监管「开始分析」按钮接入智能问答统一分析链路：
  读取「风险主体/事件」输入 → `useAgentStore.getState().sendUnifiedMessage(target)`（SSE），
  自动执行 ① 证据子图 → ② 群体发现 → ③ 风险传导 → ④ 治理报告，四面板随 agentStore 实时更新。
- 点击后自动切回「证据子图」第一步；按钮带 `loading`（`isAnalyzing`）。
- 隐藏问答框场景下面板顶部 Segmented 同步移除（外部 Steps/Tabs 承担切换）。
- 实测（徐工集团工程机械股份有限公司）：证据子图、15 个群体、100 条风险路径、协同处置报告全部生成。
- 修改文件：`src/pages/Governance/CollaborativeSupervision/index.tsx`；API 修改 0；后端修改 0。
