# 10 分步分析缓存与 Redis 应用设计方案

> 项目：资本市场风险协同监管与可信安全评测工具
> 日期：2026-09-10
> 范围：协同监管分步分析（风险事件识别 → 证据子图 → 群体发现 → 风险传导 → 治理报告）结果缓存；Redis 在全系统的应用规划

## 一、问题现状

1. 协同监管分步流程的中间结果此前只存在 **前端内存（zustand）与后端进程内存**：
   - 前端刷新页面（F5）或浏览器会话丢失后，步骤状态（识别结果、子图、报告）全部清空，需要重新上传文件、重跑 Dify 识别与各步骤；
   - 后端 `_pipeline_runs` 是进程内 list，**重启即丢**；证据子图 / 群体发现 / 风险传导 / 治理报告每次调用都重新查询 Neo4j 与重算；
   - 用户切换菜单再返回，虽然 zustand 模块级单例数据还在，但 `currentStep` 等 UI 状态重置，观感上「又要重新跑一遍」。
2. 系统已有 Redis 客户端基建（`core/redis_client.py`：字符串/JSON/hash 缓存、优雅降级），但 `REDIS_ENABLED` 默认 false，且当前服务器未部署 Redis 服务。

## 二、目标

- **换页不重跑、刷新不丢**：步骤状态与结果多级缓存，恢复时直接展示。
- **后端不重复计算**：同一输入的步骤结果命中缓存（Redis 优先，进程内存降级），仅参数变化或显式重跑时才重算。
- **输入变化自动失效**：重新上传文件 / 重跑管线 → 级联清理该流程的缓存。
- **全系统可维护**：统一键规范、TTL、失效策略与监控出口，便于后续接入其他模块。

## 三、分层缓存架构

```mermaid
graph LR
  A[前端页面] --> B[zustand localStorage 持久化<br/>步骤状态 + 上下文]
  B --> C[后端 API]
  C --> D[治理缓存服务<br/>governance_cache_service]
  D --> E{Redis 可用?}
  E -->|REDIS_ENABLED=true| F[Redis<br/>windeye:gov:*]
  E -->|不可用| G[进程内 dict<br/>带 TTL 降级]
  C --> H[Neo4j / MySQL / Dify]
```

| 层 | 内容 | 失效 | 作用 |
| --- | --- | --- | --- |
| 前端 localStorage | steps 状态、识别主体/事件、事件知识、选中主体 | 重置按钮 / 新识别覆盖 | 刷新、切菜单不丢 |
| 后端进程内存 | 识别结果（`_pipeline_runs`） | 重跑覆盖 | 后端重启前快速读 |
| 后端治理缓存（Redis/内存） | 识别结果、证据子图等步骤结果 | 按前缀失效 / TTL | 跨请求、跨 worker 复用 |
| 源数据 | Neo4j 图谱 / MySQL 名单 | 业务写入时失效 | 事实来源 |

## 四、本次已落地内容

### 4.1 前端：步骤状态持久化
- `governanceStepStore.ts` 接入 zustand `persist` 中间件，键 `windeye.governanceStepStore.v1`：
  持久化 `steps / identifiedSubjects / identifiedEvents / eventKnowledge / selectedSubjectNames / selectedSubjectIds`；
  `uploading` 不持久化（避免刷新后卡 loading）。
- 刷新页面或切换菜单返回后，各步骤状态与「分析主体」直接恢复，无需重跑。

### 4.2 后端：治理缓存服务
- 新增 `backend/services/governance_cache_service.py`：
  - `gov_fingerprint(payload)`：请求指纹（md5，参数相同即命中）；
  - `gov_cache_get / gov_cache_set / gov_cache_delete`：Redis → 进程内 dict 两级降级；
  - `gov_cache_invalidate_prefix(prefix)`：SCAN 匹配批量失效（Redis）+ 内存遍历删除。
  - 键统一前缀 `windeye:gov:`，默认 TTL 3600s。
- 接入点：
  1. `GET /api/v1/pipeline/entities/{source}`（Step0 识别结果）：键 `identify:{source}`；`force=true` 绕过缓存。
  2. `POST /api/v1/graph/event-subgraph`（Step1 证据子图）：键 `subgraph:{请求指纹}`；`force=true` 重算。
  3. `POST /api/v1/pipeline/run`：管线重跑成功前自动失效 `identify:{source}` 与全部 `subgraph:` 缓存。

## 五、键规范与 TTL（全系统统一）

| 命名空间 | 键 | TTL | 失效时机 |
| --- | --- | --- | --- |
| 识别结果 | `windeye:gov:identify:{source}` | 1h | 管线重跑 / 重新上传 |
| 证据子图 | `windeye:gov:subgraph:{fp16}` | 1h | 管线重跑 / force |
| 群体发现 | `windeye:gov:community:{fp16}` | 1h | 上一步重跑 |
| 风险传导 | `windeye:gov:transmission:{fp16}` | 1h | 上一步重跑 |
| 治理报告 | `windeye:gov:report:{fp16}` | 6h | 上一步重跑 / 名单变化 |
| 名单统计 | `windeye:gov:stats:blacklist` 等 | 5min | 名单 CRUD/导入 |
| 抽样结果 | `windeye:gov:sampling:{fp16}` | 1h | 重新抽样 |

已有 Redis 用途（不动）：JWT Token 黑名单（TTL=剩余有效期）、权限缓存、聊天会话（`chat_session_cache`）、图全局统计与节点度数（`graph_cache_service`）、证据子图快照（graph_routes 3598 行）。

## 六、Redis 部署方案

1. **Windows 开发/演示机**：
   - 使用 `redis-windows`（tporadowski/redis 或 Memurai）；建议直接 Docker：`docker run -d --name windeye-redis -p 6379:6379 --restart unless-stopped redis:7 redis-server --appendonly yes`
2. **配置开启**（`backend/.env`）：
   ```
   REDIS_ENABLED=true
   REDIS_HOST=localhost
   REDIS_PORT=6379
   REDIS_DB=0
   REDIS_PASSWORD=
   ```
3. **未开启时的行为**：所有治理缓存自动降级为进程内 dict（功能可用，仅不跨进程、不跨重启），无需改动调用方。
4. **生产建议**：独立 Redis 实例 + AOF 持久化 + `maxmemory-policy allkeys-lru` 上限保护；关键业务结果（如治理报告）同时落 MySQL（报告表已存在），Redis 只做加速层。

## 七、失效策略总原则

- **前置失效**：写操作（上传、重跑、名单变更、抽样）在事务提交前/后调用 `gov_cache_invalidate_prefix`，避免读到旧数据；
- **级联失效**：步骤 i 重跑 → 失效步骤 i+1…n（前端 `invalidateFrom` 已有此逻辑，后端前缀失效与之对应）；
- **TTL 兜底**：所有键必须带 TTL，防止失效遗漏导致长期脏读；
- **force 通道**：接口保留 `force=true` 供用户「重新执行本步」显式重算。

## 八、监控与维护

- 管理后台「系统状态」页已有 Redis 状态卡（`admin_routes` /health）：展示 enabled、延迟、可用性；
- 维护清单：定期查看 Redis 内存（`INFO memory`）、键数量（`DBSIZE`）、命中率（`INFO stats`）；
- 排障顺序：`REDIS_ENABLED` 配置 → `redis-cli PING` → 键是否存在（`KEYS windeye:gov:*`）→ 应用日志 `services.governance_cache` DEBUG 日志；
- 数据恢复：Redis 故障不影响正确性（降级路径保证可用），仅性能回退。

## 九、遗留事项

1. 群体发现 / 风险传导 / 治理报告步骤结果尚未接入后端治理缓存（其接口在 KnowledgeQA agent 链路中），后续按第五章键规范接入即可；
2. 服务器尚未部署 Redis（当前走进程内降级缓存，单进程内有效）；部署后改 `REDIS_ENABLED=true` 即升级为跨进程共享；
3. 前端 `agentStore` 已有 `windeye.agentStore.lastWorkspace` 持久化（子图/报告/传导），与本方案 localStorage 层互补，建议后续统一为一个持久化键族（`windeye.workspace.*`）。
