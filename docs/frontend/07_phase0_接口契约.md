# 07 Phase 0 后端接口契约盘点

> 状态：Phase 0 基础准备产物。分析链路全部复用已有接口（后端 0 改动）；
> 名单/抽样/任务接口为 Phase 2~5 待新增，本表仅登记契约，不实现。
> 日期：2026-09-09

## 1. 分析链路（已存在，Phase 1 直接使用）

### 1.1 文件上传与 Dify 识别（Step 0）

| 项 | 内容 |
|---|---|
| 上传 | `POST /api/v1/pipeline/uploads?source=uploaded_docs&clear_existing=true`（FormData `files`） |
| 管线 | `POST /api/v1/pipeline/run?source=uploaded_docs&end_stage=resolve`（Dify 抽取：crawl→parse→extract(Dify)→link→resolve） |
| 状态 | `GET /api/v1/pipeline/status`（轮询：`status: idle` 即完成；`current_run.stage` 为阶段进度） |
| 识别结果 | `GET /api/v1/pipeline/entities/{source}`（`data.stages.extract.stats._entities[]`：主体/事件实体） |

输出要点：识别结果含实体名称、类型、图谱节点 ID（链接后 `kgNodeId`），作为 Step 1~4 的 `seedNames/seedIds`。

### 1.2 证据子图（Step 1）

- 接口：`POST /api/v1/graph/event-subgraph`（前端封装 `api/knowledgeGraph.ts → eventSubgraph`）
- 输入：`{ event?: EventRef; entities: EventRef[]; relations: RelationRef[]; depth; expansionPolicy: 'evidence_first'; ... }`（EventSubgraphPayload，见 `src/types/knowledgeGraph.ts`）
- 输出：`EventSubgraphResponse`（`eventSubgraph.nodes/edges`、`nodes/edges`、`eventNode`、`centerIds`、`matchedNodes`、`summary`）→ 归一化后写入 `agentStore.currentSubgraph`。
- 兜底：无事件上下文（手动输入主体）时退化为 `searchAllGraph({ query })`。

### 1.3 群体发现（Step 2）

- 接口：`POST /api/v1/governance/community-discovery`（前端封装 `agent.ts → fetchCommunityDiscovery`）
- 输入：`{ seedNames: string[]; seedIds: string[]; maxHop: number; method?; communityMode?; responseMode: 'full'; includeRawSubgraph/CommunityGraph: true }`
- 输出：`CommunityDiscoveryStandaloneResponse`（communities、summary、seedCommunityId 等）
- 落地：已有 store action `fetchCommunityDiscovery(seedNames, seedIds, maxHop)` 直接写入 `communityDiscoveryData`。

### 1.4 风险传导（Step 3）

- 接口：`POST /api/v1/governance/risk-paths`（前端封装 `agent.ts → fetchRiskPaths`）
- 输入：`{ seedNames; seedIds; maxHop; includeNodePath: true; riskPathLimit: 20; minRiskScore: 50; responseMode: 'full' }`
- 输出：`RiskPathsResponse`（`riskPaths[]`、`subgraphNodes/Edges`、`summary`）
- 落地：已有 store action `fetchRiskPathsStandalone(seedNames, seedIds, maxHop)` 写入 `riskTransmission`。

### 1.5 治理报告（Step 4）

- 接口：`POST /api/v1/governance/compliance-report`（前端需新增封装，Phase 1 新增）
- 输入：`{ seedNames; seedIds; depth?; method?; communityDiscovery?: 预计算JSON; riskPaths?: 预计算JSON; responseMode? }`
  - 支持复用 Step 2/3 的预计算结果（后端注释明确："Precomputed community/risk JSON can still be supplied and will be reused"）
- 输出：报告结构（executiveSummary、riskLevel、communities、riskPaths、governancePlan 等）→ 写入 `agentStore.riskReport` 展示。
- 导出：`POST /api/v1/governance/analysis-report/export`（analysisId）+ `GET /compliance-report/files/{filename}`（docx）

## 2. 名单与抽样链路（Phase 2~5 待新增，后端）

| 域 | 接口 | 阶段 |
|---|---|---|
| 黑名单 | `/api/v1/governance/blacklist`：list/detail/create/update/delete/import/export | P2 |
| 白名单 | `/api/v1/governance/whitelist`：同上 | P2 |
| 抽样 | `/blacklist/sample`（分级比例）、`/whitelist/sample`（PPS 比例） | P4 |
| 样本库 | `/api/v1/governance/sampling/batches`、`/batches/{id}/results`、`/batches/{id}/export` | P3 |
| 监管任务 | `supervision_task` 表 + 任务接口 | P5 |

## 3. 数据模型分工（已确定）

- **Neo4j**：主体、事件、关系、风险路径、证据（分析过程数据）。
- **MySQL（P2 新增）**：`blacklist`、`whitelist`、`sampling_batch`、`sampling_result`；P5 新增 `supervision_task`。

## 4. 前端页面骨架（Phase 0 落地）

- 菜单：协同治理方法 = 合规性指标体系 / 协同监管 / 监管名单维护（已完成）。
- 目录：
  ```
  Governance/
  ├── Compliance/                    # 2.1（re-export ComplianceEvaluation）
  ├── CollaborativeSupervision/      # 2.2 协同监管（Phase 1 四步分步）
  ├── SupervisionList/               # 监管名单维护
  │   ├── BlackList.tsx              # 黑名单（P2 实现，当前结构预览）
  │   ├── WhiteList.tsx              # 白名单（P2/P4 实现，当前结构预览）
  │   └── SampleLibrary.tsx          # 样本库管理（P3 实现，当前占位）
  └── Watchlist/                     # 旧目录保留（路由已指向 SupervisionList）
  ```
