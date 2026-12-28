# Phase 4 监管名单维护（前端）完成报告

> 日期：2026-09-09　状态：✅ 已完成并浏览器实测通过
> 范围：监管名单维护三 Tab 前端实现 + 协同监管工作台证据子图筛选框恢复
> 原则：不新增后端接口、不破坏已有黑/白名单 CRUD 与抽样后端能力；唯一后端改动为修复 PPS 抽样取整缺陷（见 §5）

---

## 1. 页面结构

`/governance/watchlist`（监管名单维护）三个 Tab：

| Tab | 组件 | 能力 |
|---|---|---|
| 黑名单 · 分级监管 | `SupervisionList/BlackList.tsx` | CRUD + 五级统计卡 + **分级比例抽样（真实接入）** |
| 白名单 · 动态随机抽样 | `SupervisionList/WhiteList.tsx` | CRUD + **PPS 动态随机抽样（真实接入）** |
| 样本库管理 | `SupervisionList/SampleLibrary.tsx` | 黑名单样本库 / 白名单样本库 / 每次抽样名单 三段式视图 |

样本库内部 Segmented：

- **黑名单样本库**：在库总数 + Ⅰ~Ⅴ级统计卡 + 全量列表（分页）+ 导出全部
- **白名单样本库**：在库总数 / 最高权重 / 平均权重 / 累计抽查次数 + 全量列表 + 导出全部
- **每次抽样名单**：批次列表（批次号/类型/算法/数量/状态/创建人/时间）+「查看明细」Modal（结果表格）+ 导出名单

---

## 2. 修改文件清单

### 前端（本次新增/修改）

| 文件 | 改动 |
|---|---|
| `frontend/src/api/governanceList.ts` | 新增 `samplingApi`（blacklistSample / whitelistSample / batches / batchResults）与 `BlacklistSamplingResponse`、`WhitelistSamplingResponse`、`SamplingBatchItem`、`SamplingResultItem` 类型 |
| `frontend/src/pages/Governance/SupervisionList/BlackList.tsx` | 抽样区真实化：比例表单（默认 5/10/20/30/35、seed=42）→ POST 抽样 → 批次号/配额 Alert + 结果表格 + 前端 CSV 导出 |
| `frontend/src/pages/Governance/SupervisionList/WhiteList.tsx` | PPS 区真实化：ratio/coverage/seed/weighted → POST 抽样 → 结果（主体/权重/入选概率/原因）+ 导出 |
| `frontend/src/pages/Governance/SupervisionList/SampleLibrary.tsx` | 从占位组件重写为三视图完整实现（黑样本库/白样本库/批次查询+明细 Modal） |
| `frontend/src/pages/Governance/SupervisionList/index.tsx` | 更新顶部 Alert 文案（Phase 4 能力已上线） |
| `frontend/src/pages/Governance/CollaborativeSupervision/StepPanels.tsx` | **恢复证据子图筛选框**：SubgraphPanel 增加 LegendPanel（类型统计 + chips）+ GraphFilterBar（跳数/节点类型/关系类型）+ 草稿→应用双状态 + filterSubgraph 三层筛选 + 重置 |

### 后端（1 处缺陷修复）

| 文件 | 改动 |
|---|---|
| `backend/modules/governance/sampling/services/whitelist_sampling.py` | 抽样数量计算 `round()` 银行家舍入缺陷修复：`total=1、ratio=0.5` 时旧逻辑得 k=0（抽 0 条）；改为 `int(total*ratio+0.5)` 且 ratio>0 时保底 1 条 |

---

## 3. API 调用一览

| 前端操作 | 方法 | 端点 |
|---|---|---|
| 黑名单分级抽样 | POST | `/api/v1/governance/sampling/blacklist` `{total, level_ratio{1..5}, seed}` |
| 白名单 PPS 抽样 | POST | `/api/v1/governance/sampling/whitelist` `{ratio, min_coverage_ratio, seed}` |
| 批次列表 | GET | `/api/v1/governance/sampling/batches?page&pageSize` |
| 批次明细 | GET | `/api/v1/governance/sampling/batches/{batch_id}/results` |
| 黑/白样本库数据 | GET | `/api/v1/governance/list/blacklist|whitelist?page=1&pageSize=100` |
| 导出 | GET | `/api/v1/governance/list/{blacklist|whitelist}/export`（CSV，\ufeff BOM） |

抽样结果前端导出为 Blob + `URL.createObjectURL` 下载（不依赖后端导出接口）。

---

## 4. 浏览器测试结果（Playwright 实测）

### 4.1 黑名单 Tab

- 输入 N=10、默认比例（5/10/20/30/35）、seed=42 → 点击「执行分级抽样」
- ✅ 返回批次 `BLK-20260909212307-622812`，共 2 条，配额 `{"1":0,"2":0,"3":2,"4":0,"5":0}`
- ✅ 结果表格：`手工新增测试企业`、`徐工集团工程机械股份有限公司`（Ⅲ级，原因「分级比例抽样：3级配额2」）
- 说明：库内生效主体仅 2 条（均为 Ⅲ级），配额按 `min(round(N·p_i), 组内人数)` 截断，为真实算法结果

### 4.2 白名单 Tab

- 输入 ratio=50%、seed=42、weighted=true → 点击「开始抽样」
- ✅ 返回批次 `WHT-20260909212858-924017`，共 1 条
- ✅ 结果：`XX?????`，综合权重 0.59，入选概率 1.000000，原因「PPS 比例抽样：综合权重 0.5900」
- ✅ 回流生效：白名单 sampled_times 由 2 → 3（样本库可见）

### 4.3 样本库管理

- ✅ 黑名单样本库：在库总数 3；五级统计 Ⅰ:0 Ⅱ:0 Ⅲ:2 Ⅳ:0 Ⅴ:1；列表 3 条（徐工/手工测试企业/XX????）
- ✅ 白名单样本库：在库总数 1；最高权重 0.7；平均权重 0.70；累计抽查次数 3
- ✅ 每次抽样名单：9 个批次（黑 5 + 白 4），状态全部「完成」；点击「查看明细」弹出 Modal 显示结果行（主体/等级/权重/概率/原因），「导出名单」可用

### 4.4 证据子图筛选框（协同监管工作台）

- ✅ 手动主体「徐工集团工程机械股份有限公司」→ 执行证据子图 → 1252 节点 / 1567 关系
- ✅ LegendPanel：实体（企业 824/人物 84/事件 266/时间 25/风险特征 23/风险因子 15/操作 15）+ 关系全类型统计
- ✅ GraphFilterBar：跳数/节点类型/关系类型/确认筛选/重置
- ✅ 筛选交互：点击「企业」chip + 确认筛选 → 可见关系 615 → 411，筛选标签显示「操作/事件/+4…」；重置后恢复 615、「全部」、重置按钮禁用
- 说明：类型 chips 与 KnowledgeQA 一致，点击单个类型 =「除该类型外全部」语义

---

## 5. 后端缺陷修复说明（唯一后端改动）

`whitelist_sampling.py` 原实现：

```python
k = int(round(total * ratio))
min_k = int(round(total * clamp(min_coverage_ratio, 0.0, 1.0)))
k = max(k, min_k, 1) if total > 0 and (k > 0 or min_k > 0) else k
```

Python `round(0.5)=0`（银行家舍入）导致「1 条白名单 × 50%」抽取 0 条。修复后：

```python
k = int(total * ratio + 0.5)
min_k = int(total * clamp(min_coverage_ratio, 0.0, 1.0) + 0.5)
k = max(k, min_k)
if total > 0 and (ratio > 0 or min_coverage_ratio > 0):
    k = max(k, 1)
k = min(k, total)
```

接口契约、抽样算法、批次/结果数据模型均未变化；Phase 3 的 N≥2 场景结果不受影响。

---

## 6. 遗留与说明

- 风险传导步骤对徐工 1252 节点返回 0 条路径（真实算法结果，Phase 1 已记录，非本阶段范围）
- 样本库列表拉取 pageSize=100（后端上限），统计基于前 100 条生效记录
- 黑名单抽样结果中「已移出」主体不参与抽样（后端 `status==1` 过滤）
- 未修改 `CollaborativeSupervision/index.tsx` 分步状态机与治理报告链路

## 7. 停止边界

已完成 ✅黑名单管理 ✅黑名单分级抽样UI ✅白名单管理 ✅PPS抽样UI ✅样本库管理 ✅批次查询 ✅抽样结果查看 ✅浏览器测试通过。
按计划**未开展**：❌ Phase 5 ❌ 监管任务 ❌ 检查结果回流。
