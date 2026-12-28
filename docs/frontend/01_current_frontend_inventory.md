# 01 现有前端页面资产表

> 扫描基准：Phase F1 启动时（2026-09-09）
> 扫描范围：`frontend/config/routes.ts`、`frontend/src/pages/`、`frontend/src/components/`、
> `frontend/src/services/`、`frontend/src/api/`、`frontend/src/locales/`、`frontend/src/access.ts`

## 1. 页面资产

| 页面/模块 | 当前路由 | 当前功能 | 后端 API | 新菜单归属 | 状态 | 处理方式 |
|---|---|---|---|---|---|---|
| `GeneralPage.tsx` | `/knowledge-graph` | 四层图谱总览：统计、检索、G6 可视化、详情抽屉 | `/api/v1/graph/*` | 1.2 图谱总览 | ACTIVE | WRAPPER |
| `SubjectPage.tsx` | `/knowledge-graph/subject` | 主体层图谱 | `/api/v1/graph/*` | 1.3 构建（主体层 Tab） | ACTIVE | INTEGRATE |
| `EventPage.tsx` | `/knowledge-graph/event` | 事件层图谱 | `/api/v1/graph/*` | 1.3（业务归并入风险特征层，路由保留） | ACTIVE | LEGACY_KEEP |
| `FeaturePage.tsx` | `/knowledge-graph/feature` | 特征层图谱检索 | `/api/v1/graph/*` | 1.4 特征知识库 | ACTIVE | WRAPPER |
| `RegulationPage.tsx` | `/knowledge-graph/regulation` | 法规层图谱 | `/api/v1/graph/*` | 1.3 构建（法规层 Tab） | ACTIVE | INTEGRATE |
| `KnowledgeBuild/RiskEventPage.tsx` | `/knowledge-build/risk-event` | 风险事件构建：爬虫抽取/数据导入 + 特征提取 | 数据采集/构建 API | 1.3 构建（风险特征层 Tab） | ACTIVE | INTEGRATE |
| `KnowledgeBuild/PolicyRegulationPage.tsx` | `/knowledge-build/policy-regulation` | 政策法规构建 | 数据采集/构建 API | 1.3 构建（法规层 Tab） | ACTIVE | INTEGRATE |
| `KnowledgeQA/` | `/knowledge-qa` | 智能问答、风险报告、风险传导分析（SSE） | `/api/v1/governance/*` | 2.2 协同监管（风险传导分析 Tab） | ACTIVE | INTEGRATE |
| `CommunityDiscovery/` | `/community-discovery` | 社区发现 / 异常群体分析 | 治理/社区 API | 2.2 协同监管（异常群体分析 Tab） | ACTIVE | INTEGRATE |
| `ComplianceEvaluation/` | `/compliance-evaluation` | 合规评价（含指标体系与执行评估） | 治理 API | 2.1 合规性指标体系 | ACTIVE | WRAPPER |
| `DataCollection/` | 无独立路由（被 KnowledgeBuild 引用） | 数据采集 UI、`useCrawlSSE` SSE 进度 | 爬虫/采集 API | 3.2 多领域数据采集（参考资产） | PARTIAL | PLACEHOLDER（SSE hook 保留复用） |
| `RiskEventCrawl/` | 无独立路由 | 爬虫任务配置组件 | 爬虫 API | 3.2 参考资产 | LEGACY | LEGACY_KEEP |
| `System/Admin` | `/system/admin` | 系统概览台 | system API | 无（隐藏） | ACTIVE | LEGACY_KEEP |
| `System/Users` | `/system/users` | 用户管理 | system API | 无（隐藏） | ACTIVE | LEGACY_KEEP |
| `System/Roles` | `/system/roles` | 角色管理 | system API | 无（隐藏） | ACTIVE | LEGACY_KEEP |
| `System/Permissions` | `/system/permissions` | 权限清单 | system API | 无（隐藏） | ACTIVE | LEGACY_KEEP |
| `System/AuditLogs` | `/system/audit-logs` | 审计日志 | system API | 5.1 审计日志 | ACTIVE | WRAPPER |
| `System/ApiLogs` | `/system/api-logs` | 开放 API 监控 | system API | 5.2 API日志 | ACTIVE | WRAPPER |
| `Welcome.tsx` | `/welcome` | 风险仪表盘 | 多接口 | 无（隐藏） | ACTIVE | LEGACY_KEEP |
| `table-list/`、`user/`、`Admin.tsx`、`404.tsx` | — | 脚手架/遗留页面 | — | 无 | UNUSED | LEGACY_KEEP |

## 2. 组件与基础设施资产

| 资产 | 说明 | 复用方式 |
|---|---|---|
| `pages/KnowledgeGraph/components/` | FourLayerGraph、GraphDetailDrawer、GraphLegend、LayerGraphPage、LayoutSwitcher、ResultStatsBar | 不复制，原位置继续使用 |
| `pages/KnowledgeQA/components/` | RiskReportPanel、ComplianceAnalysisPanel、RiskTransmissionPanel、EnhancedGraphPanel 等 | 原位置继续使用 |
| `pages/CommunityDiscovery/components/` | CommunityDetail、ComparisonView、DiscoveryConfig、RiskAssessment 等 | 原位置继续使用 |
| `pages/DataCollection/hooks/useCrawlSSE.ts` | SSE 采集进度 hook | 后续多领域采集接入时复用 |
| `api/knowledgeGraph.ts` | 图谱 API 封装 | 原样复用 |
| `services/system.ts`、`services/data-collection/`、`services/ant-design-pro/` | 现有 API 封装 | 原样复用 |
| `components/FeaturePlaceholder/`（本次新增） | 统一待开发占位组件 | 所有 PLACEHOLDER 页面使用 |
| `access.ts` | 权限点：canViewSystem、canManageUsers、canManageRoles、canViewAuditLogs、canViewApiLogs | 新系统管理页面沿用 canViewAuditLogs / canViewApiLogs |

## 3. 不存在但需求中出现的页面（本次全部以 PLACEHOLDER 建立）

| 新菜单页面 | 状态 |
|---|---|
| 1.1 演化机理指标体系 | PLACEHOLDER |
| 1.5 图谱质量评价 | PLACEHOLDER |
| 2.2 协同监管（Tab：协同监管、风险监管名单） | PLACEHOLDER |
| 2.3 分级动态监管 | PLACEHOLDER |
| 2.4 动态随机抽样 | PLACEHOLDER |
| 3.1 分层分类分级体系 | PLACEHOLDER |
| 3.2 多领域数据采集 | PARTIAL（页面占位，SSE hook 已存在） |
| 3.3 多领域微调指令集构建 | PLACEHOLDER |
| 3.4 数据集管理 | PLACEHOLDER |
| 3.5 数据集质量评价 | PLACEHOLDER |
| 4.1 评测任务 | PLACEHOLDER |
| 4.2 Agent任务调度 | PLACEHOLDER |
| 4.3 Skill工具评测执行 | PLACEHOLDER |
| 4.4 评测任务、评测结果存取 | PLACEHOLDER |

## 4. 状态说明

- **ACTIVE**：真实后端 + 真实页面已存在，正常展示。
- **PARTIAL**：已有部分真实能力（如 SSE hook），业务页面待开发。
- **PLACEHOLDER**：无真实业务实现，仅展示功能名称、说明、状态、计划能力。
- **LEGACY / UNUSED**：旧页面/脚手架，保留不删除。
