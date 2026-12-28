# 02 前端功能状态注册表

> 覆盖 5 个一级菜单下共 20 个正式二级功能入口。
> 状态取值：`ACTIVE`（真实全链路可用）/ `PARTIAL`（部分真实能力）/ `PLACEHOLDER`（待开发占位）。

## 1 事理知识图谱

| # | 功能 | 页面 | 路由 | 状态 | 复用来源 | API | 备注 |
|---|---|---|---|---|---|---|---|
| 1.1 | 演化机理指标体系 | `KnowledgeGraph/IndicatorSystem` | `/knowledge-graph/indicator-system` | PLACEHOLDER | — | 缺失 | 指标体系展示/配置/计算规则/版本管理 |
| 1.2 | 图谱总览 | `KnowledgeGraph/Overview` | `/knowledge-graph/overview` | ACTIVE | `pages/GeneralPage.tsx`（re-export） | `/api/v1/graph/*` | 统计、检索、G6、详情抽屉 |
| 1.3 | 事理知识图谱构建 | `KnowledgeGraph/Build` | `/knowledge-graph/build` | ACTIVE | Tabs 壳：SubjectPage + RiskEventPage + PolicyRegulationPage | 构建 API | 主体层 / 风险特征层 / 法规层 |
| 1.4 | 特征知识库 | `KnowledgeGraph/FeatureKB` | `/knowledge-graph/feature-kb` | ACTIVE | `pages/FeaturePage.tsx`（re-export） | `/api/v1/graph/*` | 特征检索与图谱 |
| 1.5 | 图谱质量评价 | `KnowledgeGraph/Quality` | `/knowledge-graph/quality` | PLACEHOLDER | — | 缺失 | 质量指标/评分/报告 |

## 2 协同治理方法

| # | 功能 | 页面 | 路由 | 状态 | 复用来源 | API | 备注 |
|---|---|---|---|---|---|---|---|
| 2.1 | 合规性指标体系 | `Governance/Compliance` | `/governance/compliance` | ACTIVE | `pages/ComplianceEvaluation`（re-export） | 治理 API | 仅指标体系与执行评估，不含名单/抽样 |
| 2.2 | 协同监管 | `Governance/CollaborativeSupervision` | `/governance/collaborative-supervision` | ACTIVE | 工作台：风险分析（四流程 Steps+Tabs）/监管名单 双视图 | 治理 API | 证据子图/群体发现/风险传导/治理报告四流程均复用 KnowledgeQA 工作台对应面板（真实）；监管名单待后端 |
| 2.3 | 监管名单维护 | `Governance/Watchlist` | `/governance/watchlist` | PLACEHOLDER | — | 缺失 | 黑名单=分级动态监管抽样、白名单=动态随机抽样；旧路由 `/governance/tiered-supervision`、`/governance/sampling` 重定向至此 |

## 3 数据集构建

| # | 功能 | 页面 | 路由 | 状态 | 复用来源 | API | 备注 |
|---|---|---|---|---|---|---|---|
| 3.1 | 分层分类分级体系 | `Dataset/ClassificationSystem` | `/dataset/classification` | PLACEHOLDER | — | 缺失 | |
| 3.2 | 多领域数据采集 | `Dataset/DataCollection` | `/dataset/collection` | PARTIAL | `pages/DataCollection/hooks/useCrawlSSE.ts` 可复用 | 缺失（多领域） | 现有 SSE 仅服务于风险事件采集 |
| 3.3 | 多领域微调指令集构建 | `Dataset/InstructionPipeline` | `/dataset/instruction-pipeline` | PLACEHOLDER | — | 缺失 | |
| 3.4 | 数据集管理 | `Dataset/Management` | `/dataset/management` | PLACEHOLDER | — | 缺失 | |
| 3.5 | 数据集质量评价 | `Dataset/Quality` | `/dataset/quality` | PLACEHOLDER | — | 缺失 | |

## 4 安全可信评测

| # | 功能 | 页面 | 路由 | 状态 | 复用来源 | API | 备注 |
|---|---|---|---|---|---|---|---|
| 4.1 | 评测任务 | `TrustedEvaluation/Tasks` | `/trusted-evaluation/tasks` | PLACEHOLDER | — | 缺失 | 可后续接入评测系统 |
| 4.2 | Agent任务调度 | `TrustedEvaluation/AgentScheduler` | `/trusted-evaluation/agent-scheduler` | PLACEHOLDER | — | 缺失 | |
| 4.3 | Skill工具评测执行 | `TrustedEvaluation/SkillEvaluation` | `/trusted-evaluation/skill-evaluation` | PLACEHOLDER | — | 缺失 | |
| 4.4 | 评测任务、评测结果存取 | `TrustedEvaluation/Results` | `/trusted-evaluation/results` | PLACEHOLDER | — | 缺失 | |

## 5 系统管理

| # | 功能 | 页面 | 路由 | 状态 | 复用来源 | API | 备注 |
|---|---|---|---|---|---|---|---|
| 5.1 | 审计日志 | `SystemAdmin/AuditLogs` | `/system-admin/audit-logs` | ACTIVE | `pages/System/AuditLogs`（re-export） | system API | |
| 5.2 | API日志 | `SystemAdmin/ApiLogs` | `/system-admin/api-logs` | ACTIVE | `pages/System/ApiLogs`（re-export） | system API | |

## 统计

- ACTIVE：8（1.2、1.3、1.4、2.1、2.2、5.1、5.2 中除占位 Tab 外的真实入口）
- PARTIAL：2（2.2 协同监管、3.2 多领域数据采集）
- PLACEHOLDER：10
