# Phase 3 抽样算法 API 完成报告

> 日期：2026-09-09。范围：后端抽样能力（分级比例 + PPS），不含 Phase 4/5。
> 前端暂不开发（`SupervisionList` 未改动）。

## 1. 修改文件

| 层 | 文件 | 说明 |
|---|---|---|
| 后端 | `backend/db/models.py` | 新增 `SamplingBatch`、`SamplingResult` ORM 模型 |
| 后端 | `backend/modules/governance/sampling/schemas.py` | 抽样请求模型 |
| 后端 | `backend/modules/governance/sampling/services/sampler_utils.py` | 批次号生成、带权不放回抽样（Efraimidis-Spirakis）、比例归一化、配额取整 |
| 后端 | `backend/modules/governance/sampling/services/blacklist_sampling.py` | 黑名单分级比例抽样算法 |
| 后端 | `backend/modules/governance/sampling/services/whitelist_sampling.py` | 白名单 PPS 比例抽样算法 |
| 后端 | `backend/modules/governance/sampling/services/__init__.py` | 包初始化 |
| 后端 | `backend/api/governance_sampling_routes.py` | 抽样 API（执行 + 批次/结果查询 + 审计） |
| 后端 | `backend/api/router.py` | 注册 `/api/v1/governance/sampling` 路由 |

## 2. 数据库新增表

- **`sampling_batch`**：batch_no（唯一）、sample_type（black/white）、sample_method（level_ratio/pps）、params（JSON 快照）、sample_count、status、created_by、created_at。
- **`sampling_result`**：batch_id、subject_id/name/type、risk_level、weight、probability、selected_reason、created_at。
- 首请求懒建表（create_all 幂等）。

## 3. API 列表（prefix `/api/v1/governance/sampling`）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/blacklist` | 分级比例抽样：`{total, level_ratio{1..5}, seed}` → `{batch_id, batch_no, count, quotas, results}` |
| POST | `/whitelist` | PPS 比例抽样：`{ratio, min_coverage_ratio, seed}` → 同结构；同时回流更新 `sampled_times`/`last_checked_at` |
| GET | `/batches?sample_type=&page=&pageSize=` | 批次列表（倒序分页） |
| GET | `/batches/{id}/results` | 批次抽样结果明细 |

审计：`blacklist_sampling_execute` / `whitelist_sampling_execute`（操作人、批次号、样本数、参数），复用 `write_operation_log`。

## 4. 算法说明

### 黑名单分级比例抽样（level_ratio）

1. 查询 `blacklist where status=1`；
2. 按 `risk_level`（1~5）分组；
3. 配额 `quota_i = min(round(N × p_i), 组内人数)`（默认比例 5/10/20/30/35%）；
4. 组内随机抽取，种子派生 `seed + level×7919`，固定种子结果可复现。

### 白名单 PPS 比例抽样（pps）

1. 查询 `whitelist where status=1`；
2. 最终权重 `final_weight = 0.7×weight + 0.3×(1/(sampled_times+1))`（权重越高、长期未被抽查者入选概率越高）；
3. 抽样数 `k = max(round(N×ratio), round(N×min_coverage_ratio))`（保底覆盖率）；
4. 带权不放回抽样（Efraimidis-Spirakis），固定种子可复现，记录 `probability = w_i / Σw`。

## 5. 测试结果

| # | 测试项 | 结果 |
|---|---|---|
| 1 | 黑名单分级抽样（五级各 40 条，N=100） | ✅ count=100，配额 Ⅰ5 / Ⅱ10 / Ⅲ20 / Ⅳ30 / Ⅴ35（配额不足时按组内人数截断已验证） |
| 2 | 随机复现（seed=42 两次） | ✅ 两次选中名单完全一致 |
| 3 | 白名单 PPS（10 主体 weight 0.1~1.0 + 1 存量，ratio=0.5） | ✅ 抽 6 条，入选者均为高权重主体（W4~W10），入选概率随权重递增（0.076→0.131） |
| 4 | 批次查询 | ✅ `GET /batches` total=5，倒序 |
| 5 | 结果查询 | ✅ `GET /batches/{id}/results` 返回明细 |
| 6 | 抽样回流 | ✅ 被抽中白名单主体 `sampled_times+1`、`last_checked_at` 更新 |

测试数据已清理（黑 140 条、白 10 条），批次/结果作为历史保留。

## 6. 已知问题

1. 白名单 PPS 中 `min_coverage_ratio=0` 且 `ratio=0` 时抽样数为 0（符合语义）。
2. 黑名单配额取整使用四舍五入，极端比例下各级配额之和可能与 N 有 ±1 偏差。
3. 中文参数经 PowerShell/curl 测试时存在终端编码问题（后端存储与 API 本身 UTF-8 正常）。

## 7. 停止边界

- ✅ sampling_batch / sampling_result 表
- ✅ 黑名单分级比例抽样、白名单 PPS 抽样
- ✅ 批次/结果查询、审计记录
- ❌ 未开始 Phase 4（样本库页面/抽样配置 UI）、Phase 5（监管任务闭环）
