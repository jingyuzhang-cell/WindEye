# 05 页面开发交接表

> 供不同开发人员独立认领页面。当前状态为本阶段（Phase F1）完成时的状态。
> 状态：ACTIVE / PARTIAL / PLACEHOLDER

## 模块 1：事理知识图谱

| 页面 | 当前状态 | 前端目录 | 已有组件 | 后端依赖 | 下一步开发 |
|---|---|---|---|---|---|
| 1.1 演化机理指标体系 | PLACEHOLDER | `pages/KnowledgeGraph/IndicatorSystem/` | FeaturePlaceholder | 缺失 | 后端指标 CRUD + 版本 API；前端指标树 + 配置表单 |
| 1.2 图谱总览 | ACTIVE | `pages/KnowledgeGraph/Overview/` | GeneralPage、FourLayerGraph、GraphDetailDrawer | `/api/v1/graph/*` | 可选：统计仪表盘增强 |
| 1.3 事理知识图谱构建 | ACTIVE | `pages/KnowledgeGraph/Build/` | SubjectPage、RiskEventPage、PolicyRegulationPage | 构建 API | 可选：三阶段 Steps 展示统一 |
| 1.4 特征知识库 | ACTIVE | `pages/KnowledgeGraph/FeatureKB/` | FeaturePage | `/api/v1/graph/*` | 可选：特征审核/管理能力 |
| 1.5 图谱质量评价 | PLACEHOLDER | `pages/KnowledgeGraph/Quality/` | FeaturePlaceholder | 缺失 | 后端质量评价 API；前端评分 + 报告 |

## 模块 2：协同治理方法

| 页面 | 当前状态 | 前端目录 | 已有组件 | 后端依赖 | 下一步开发 |
|---|---|---|---|---|---|
| 2.1 合规性指标体系 | ACTIVE | `pages/Governance/Compliance/` | ComplianceEvaluation | 治理 API | 可选：拆出指标总览/指标配置/版本记录 Tabs |
| 2.2 协同监管 | ACTIVE | `pages/Governance/CollaborativeSupervision/` | governanceStepStore（五步状态机）、StepPanels（四面板直驱）、FeaturePlaceholder | 分析链路 API 已有 | 待验证 Step0 上传真实文件（Dify）；「监管名单」视图待 Phase 2；风险传导算法 0 路径需后端排查 |
| 2.3 监管名单维护 | ACTIVE | `pages/Governance/SupervisionList/` | governanceListApi、黑/白名单真实 CRUD 页面 | `/api/v1/governance/list/*`（已有） | Phase 3 样本库 Tab；Phase 4 抽样接入；导入接口（501）待实现 |

## 模块 3：数据集构建

| 页面 | 当前状态 | 前端目录 | 已有组件 | 后端依赖 | 下一步开发 |
|---|---|---|---|---|---|
| 3.1 分层分类分级体系 | PLACEHOLDER | `pages/Dataset/ClassificationSystem/` | FeaturePlaceholder | 缺失 | 后端分类体系 API；前端树形管理 |
| 3.2 多领域数据采集 | PARTIAL | `pages/Dataset/DataCollection/` | `DataCollection/hooks/useCrawlSSE` | 缺失（多领域） | 后端多领域采集 API；前端复用 SSE hook |
| 3.3 多领域微调指令集构建 | PLACEHOLDER | `pages/Dataset/InstructionPipeline/` | FeaturePlaceholder | 缺失 | 后端流水线 API（可参考构建管线）；前端流水线 UI |
| 3.4 数据集管理 | PLACEHOLDER | `pages/Dataset/Management/` | FeaturePlaceholder | 缺失 | 后端数据集 CRUD + 版本 + 下载 |
| 3.5 数据集质量评价 | PLACEHOLDER | `pages/Dataset/Quality/` | FeaturePlaceholder | 缺失 | 后端质量统计 API；前端图表 + 报告 |

## 模块 4：安全可信评测

| 页面 | 当前状态 | 前端目录 | 已有组件 | 后端依赖 | 下一步开发 |
|---|---|---|---|---|---|
| 4.1 评测任务 | PLACEHOLDER | `pages/TrustedEvaluation/Tasks/` | FeaturePlaceholder | 缺失 | 后端任务 API / 接入评测系统 |
| 4.2 Agent任务调度 | PLACEHOLDER | `pages/TrustedEvaluation/AgentScheduler/` | FeaturePlaceholder | 缺失 | 后端调度状态 API（轮询/SSE） |
| 4.3 Skill工具评测执行 | PLACEHOLDER | `pages/TrustedEvaluation/SkillEvaluation/` | FeaturePlaceholder | 缺失 | 后端 Skill 列表 + 执行 API |
| 4.4 评测任务、评测结果存取 | PLACEHOLDER | `pages/TrustedEvaluation/Results/` | FeaturePlaceholder | 缺失 | 后端结果查询 + 对比 + 导出 |

## 模块 5：系统管理

| 页面 | 当前状态 | 前端目录 | 已有组件 | 后端依赖 | 下一步开发 |
|---|---|---|---|---|---|
| 5.1 审计日志 | ACTIVE | `pages/SystemAdmin/AuditLogs/` | System/AuditLogs | system API | 无 |
| 5.2 API日志 | ACTIVE | `pages/SystemAdmin/ApiLogs/` | System/ApiLogs | system API | 无 |

## 通用约定

1. 新页面统一 `PageContainer` 包裹，待开发区域使用 `components/FeaturePlaceholder`。
2. 禁止调用不存在（虚构）的 API；后端缺失时保持 PLACEHOLDER。
3. 复用旧页面优先 re-export / 组件挂载，禁止复制业务代码形成双实现。
4. 旧 URL 全部保留兼容（`hideInMenu`），开发新功能期间不要删除。
5. 公共组件抽取原则：至少两个真实页面存在相同实现后再抽。
