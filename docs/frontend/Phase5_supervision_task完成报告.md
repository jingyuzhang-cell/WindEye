# Phase 5 监管任务闭环完成报告

> 日期：2026-09-09　状态：✅ 已完成并接口/浏览器实测通过
> 范围：抽样名单 → 监管任务 → 检查结果录入 → 风险等级回流 → 审计闭环
> 约束：不新增业务模块、不重构权限（仅预留权限点）、复用 audit_service

---

## 1. 数据库变化

| 表 | 变化 |
|---|---|
| `blacklist` | 新增 `last_checked_at DATETIME`（最近检查时间）、`check_count INT DEFAULT 0`（累计检查次数）——已对存量表执行 ALTER 迁移 |
| `supervision_task` | **新增**：id / task_no(unique) / batch_id / subject_id / subject_name / task_type(black\|white) / risk_level / status(pending\|running\|completed\|cancelled) / handler / deadline / created_by / updated_by / created_at / updated_at；索引 status/batch_id/subject_name/risk_level |
| `supervision_result` | **新增**：id / task_id / subject_name / check_result(pass\|warning\|violation) / risk_change(increase\|stable\|decrease) / description / attachment / operator / created_at；索引 task_id/check_result |
| `whitelist` | 继续使用既有 `sampled_times` / `last_checked_at`（检查结果提交时刷新 last_checked_at） |

## 2. 后端新增代码

| 文件 | 内容 |
|---|---|
| `backend/modules/governance/task/schemas.py` | 请求模型 + 状态常量 + 权限码常量 `governance:task:view/create/update/submit` |
| `backend/modules/governance/task/service.py` | `generate_task_no`、`create_tasks_from_batch`（幂等：同批次不重复生成）、`list_tasks`、`get_task_detail`、`submit_task_result`（结果落库 → 任务 completed → 名单回流） |
| `backend/modules/governance/task/models.py` | 模型 re-export（统一由 `db/models.py` 定义） |
| `backend/api/governance_task_routes.py` | 四个接口 + dev store 兜底 + 表懒建 + 审计 helper |
| `backend/api/router.py` | 注册 `governance_task_router` |

### API 列表

| 方法 | 端点 | 说明 |
|---|---|---|
| POST | `/api/v1/governance/task/create-from-sampling` | `{batch_id}` → 读 sampling_result 生成任务；返回 `{created, task_ids, batch_no}`；同批次幂等跳过 |
| GET | `/api/v1/governance/tasks` | 筛选 `status`/`risk_level`/`keyword` + 分页 `page`/`pageSize`；返回 `{total, data}` |
| GET | `/api/v1/governance/tasks/{id}` | 任务详情（含检查结果列表 `results`） |
| POST | `/api/v1/governance/tasks/{id}/result` | `{check_result, risk_change?, description?, attachment?}` → 写结果、任务 completed、名单回流；返回 `{risk_updated, risk_before, risk_after}` |

### 回流规则

- `check_result=violation` → 黑名单 `risk_level +1`（上限 5）；`decrease` → -1（下限 1）；`stable` 保持
- 未显式传 `risk_change` 时：violation→increase、pass/warning→stable
- 黑名单任务：`check_count +1`、`last_checked_at=now`
- 白名单任务：`whitelist.last_checked_at=now`
- 已完成任务不可重复提交（400）

### 审计事件（复用 `write_operation_log`）

- `create_supervision_task`：生成监管任务（资源：批次号）
- `submit_supervision_result`：提交检查结果（资源：任务编号）
- `update_risk_level`：风险等级回流（资源：主体名；含 before/after）

### 权限

- 接口挂 `require_permissions(governance:task:*)` 依赖；`AUTH_MODE=off`（当前 dev 配置）时放行，权限码已预留，无需大规模迁移。

## 3. 前端新增代码

| 文件 | 内容 |
|---|---|
| `frontend/src/api/governanceTask.ts` | `taskApi`（createFromSampling/list/detail/submitResult）+ 类型 |
| `frontend/src/pages/Governance/SupervisionTask/index.tsx` | 统计卡（待处理/执行中/已完成）+ 列表/详情组装 |
| `frontend/src/pages/Governance/SupervisionTask/TaskList.tsx` | 筛选（状态/等级/关键词）+ 任务表格 + 查看详情 |
| `frontend/src/pages/Governance/SupervisionTask/TaskDetail.tsx` | 详情 Drawer：主体信息 / 风险来源 / 检查结果历史 / 提交表单（检查结果○正常○警告○违规、风险变化↑提高→保持↓降低、说明、附件路径） |
| `frontend/config/routes.ts` | 协同治理方法菜单新增「监管任务管理」`/governance/tasks` |
| `frontend/src/pages/Governance/SupervisionList/SampleLibrary.tsx` | 「每次抽样名单」批次行新增「生成监管任务」按钮（Popconfirm） |

## 4. 闭环流程

```
风险事件 → Dify 识别 → 证据子图 → 群体发现 → 风险传导 → 治理报告
  → 加入监管名单 → 样本库 → 抽样名单（批次）
  → [生成监管任务] supervision_task
  → [提交检查结果] supervision_result
  → blacklist.risk_level 回流 / check_count+1 / last_checked_at
  → 审计记录（create / submit / update_risk_level）
```

## 5. 测试结果

### 后端接口（Invoke-RestMethod + 数据库直查）

1. ✅ `POST task/create-from-sampling {batch_id:6}`（黑名单批次 2 条）→ `created=2, task_ids=[1,2]`；同批次重复调用 → `skipped=true`
2. ✅ `GET /tasks` → `total=2`（修复 count 查询丢 WHERE 子句的缺陷：`with_only_columns` 会丢弃过滤条件，改用 `subquery()` 写法）
3. ✅ `GET /tasks/1` → 详情含 results 空列表
4. ✅ `POST /tasks/1/result {violation, increase}` → `risk_updated=true, before=3, after=4`；DB 验证「手工新增测试企业」lv 3→4、check_count=1、last_checked_at 已写
5. ✅ `POST /tasks/3/result {pass, stable}`（白名单任务）→ completed；DB 验证 whitelist.last_checked_at 已刷新
6. ✅ 审计三事件落库（SysOperationLog 最新 5 条可见）
7. ✅ `python -m py_compile` 全部通过

### 浏览器（Playwright 实测）

1. ✅ `/governance/tasks` 页面加载；统计卡「待处理 1 / 执行中 0 / 已完成 1」；列表 2 条（任务编号/主体/等级/来源批次/状态/时间）
2. ✅ 查看详情 Drawer：主体信息、风险来源说明、检查结果空态、提交表单完整
3. ✅ 提交「违规 + 提高 + 说明」→ 提示「检查结果已提交，风险等级 3 → 4」；统计卡更新为「待处理 0 / 已完成 2」
4. ✅ 样本库「每次抽样名单」→ 白名单批次「生成监管任务」→ 提示「已生成 1 条监管任务」
5. ✅ 任务列表刷新后 3 条：新增白名单任务（XX?????，风险等级 -，待处理）
6. ✅ 菜单「协同治理方法 → 监管任务管理」正常

## 6. 遗留与说明

- 附件上传：表单提供「附件路径」文本录入（文件存储服务未在本系统范围内，预留字段）
- 任务 `risk_level` 为生成时快照，不随回流更新（回流只写 blacklist）
- 已存在批次「生成监管任务」为幂等操作，重复点击返回 `skipped`
- Phase 5 未开展：智能分析、新模型、新业务模块、大规模权限重构（按停止条件）

## 7. 停止边界确认

✅ 抽样名单生成任务 ✅ 监管任务列表 ✅ 任务详情 ✅ 检查结果录入 ✅ 风险等级回流 ✅ 审计记录 ✅ 浏览器测试 —— 全部完成，停止。
