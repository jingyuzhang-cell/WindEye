"""Phase 3 一键编排服务。

流程固定为：
    subgraph（一次）
    → asyncio.gather(community, transmission)  [to_thread 并行]
    → risk fusion（社区得分 + 传导得分 → high-risk 主体）
    → blacklist UPSERT（identity_key 幂等）
    → report（只消费已有结果，缺前置结果直接报错，不静默重算）

事件经 GovernanceEventBus 发布（SSE 数据源）；runId 状态机与 GovernanceAnalysis
业务状态分离：runId 保存一次执行状态（内存），GovernanceAnalysis 保存最终业务状态（MySQL）。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Callable

from services.governance_cache_service import (
    TTL,
    get_data_version,
    gov_fingerprint,
    gov_get,
    gov_key,
    gov_set,
)
from services.governance_compute_service import (
    subgraph_hash_of,
)
from services.governance_event_bus import event_bus

logger = logging.getLogger("services.governance_run")

RUN_STAGES = ("pending", "subgraph", "community_transmission", "blacklist", "report", "completed", "failed")

# 报告生成（LLM）超时保护：超时视为运行失败，避免 run 永久停留在 running
REPORT_TIMEOUT_SECONDS = 180

# ── 依赖注入点（测试 monkeypatch 用）───────────────────────────────────
SUBGRAPH_PROVIDER: Callable[..., dict] | None = None  # 默认 expand_subgraph
REPORT_PROVIDER: Callable[..., dict] | None = None    # 默认确定性报告引擎

# ── 运行状态机（内存）──────────────────────────────────────────────────

_runs: dict[str, dict[str, Any]] = {}
_runs_lock = asyncio.Lock()


async def _set_run(run_id: str, **patch: Any) -> None:
    async with _runs_lock:
        _runs.setdefault(run_id, {}).update(patch)


def get_run(run_id: str) -> dict[str, Any] | None:
    return dict(_runs.get(run_id) or {}) if _runs.get(run_id) else None


async def _publish(run_id: str, analysis_id: str, event: str, stage: str,
                    status: str, **extra: Any) -> None:
    await event_bus.publish(run_id, {
        "event": event,
        "analysisId": analysis_id,
        "stage": stage,
        "status": status,
        **extra,
    })


async def _build_subgraph(
    *,
    seed_names: list[str],
    seed_ids: list[str],
    workspace: str,
    force: bool,
) -> tuple[list[dict], list[dict], bool, list[str]]:
    """构建证据子图（一次）；带编排级缓存（seed 指纹 + kg dataVersion）。

    :return: (nodes, edges, from_cache, resolved_seed_names)
    种子解析（同步 Neo4j 查询）与展开全部在 to_thread 中执行，不阻塞事件循环。
    """
    cache_key = gov_key(
        "subgraph", workspace, entity="orchestrated",
        data_version=get_data_version("kg"),
        request_hash=gov_fingerprint({
            "seed_names": sorted(seed_names), "seed_ids": sorted(seed_ids), "depth": 3,
        }),
    )
    if not force:
        cached = gov_get(cache_key)
        if isinstance(cached, dict) and cached.get("nodes") is not None:
            return cached["nodes"], cached["edges"], True, list(seed_names)

    provider = SUBGRAPH_PROVIDER
    if provider is None:
        from api.graph_routes import expand_subgraph

        provider = expand_subgraph

    def _resolve_and_expand() -> tuple[list[dict], list[dict], list[str]]:
        from api.governance_routes import _resolve_seed_entities
        from api.graph_routes import LAYER_LABEL_MAP
        from core.database import Neo4jClient

        entity_resolution = _resolve_seed_entities(seed_names, seed_ids, preferred_type="COMPANY")
        resolved_seed_names = entity_resolution["resolvedSeedNames"]
        resolved_seed_ids = entity_resolution["resolvedSeedIds"]
        center_ids: list[str] = list(resolved_seed_ids)
        for item in entity_resolution.get("resolvedEntities", []):
            kg_id = str(item.get("kgNodeId", "") or item.get("kg_node_id", "")).strip()
            if kg_id:
                center_ids.append(kg_id)
        center_ids = list(dict.fromkeys([c for c in center_ids if c]))
        if not center_ids:
            raise ValueError("无法解析任何种子主体（seedNames/seedIds 均无有效图谱节点）")
        result = provider(
            db=Neo4jClient.from_env(),
            center_ids=center_ids,
            depth=2,
            node_limit=1000,
            edge_limit=4000,
            relation_whitelist=None,
            layer_whitelist=list(LAYER_LABEL_MAP.keys()),
            expansion_policy="evidence_first",
        )
        nodes = result.get("nodes", []) if isinstance(result, dict) else []
        edges = result.get("edges", []) if isinstance(result, dict) else []
        return nodes, edges, resolved_seed_names

    nodes, edges, resolved_seed_names = await asyncio.to_thread(_resolve_and_expand)
    gov_set(cache_key, {"nodes": nodes, "edges": edges}, ttl=TTL["subgraph"])
    return nodes, edges, False, resolved_seed_names


async def _community_cached(
    nodes: list[dict], edges: list[dict], *, method: str, min_size: int,
    workspace: str, force: bool,
) -> tuple[dict[str, Any], bool]:
    from services.governance_compute_service import (
        COMMUNITY_ALGORITHM_VERSION,
        compute_community_on_subgraph,
    )

    subgraph_hash = subgraph_hash_of(nodes, edges)
    cache_key = gov_key(
        "community", workspace, entity=subgraph_hash,
        data_version=get_data_version("kg"),
        request_hash=gov_fingerprint({
            "algorithm_version": COMMUNITY_ALGORITHM_VERSION,
            "method": method,
            "min_community_size": min_size,
        }),
    )
    if not force:
        cached = gov_get(cache_key)
        if isinstance(cached, dict):
            return cached, True
    payload = await compute_community_on_subgraph(nodes, edges, method=method, min_community_size=min_size)
    gov_set(cache_key, payload, ttl=TTL["community"])
    return payload, False


async def _transmission_cached(
    nodes: list[dict], edges: list[dict], seed_names: list[str], *,
    max_depth: int, workspace: str, force: bool,
) -> tuple[dict[str, Any], bool]:
    from services.governance_compute_service import (
        TRANSMISSION_ALGORITHM_VERSION,
        compute_transmission_on_subgraph,
    )

    subgraph_hash = subgraph_hash_of(nodes, edges)
    cache_key = gov_key(
        "transmission", workspace, entity=subgraph_hash,
        data_version=get_data_version("kg"),
        request_hash=gov_fingerprint({
            "algorithm_version": TRANSMISSION_ALGORITHM_VERSION,
            "seed_names": sorted(seed_names),
            "max_depth": max_depth,
        }),
    )
    if not force:
        cached = gov_get(cache_key)
        if isinstance(cached, dict):
            return cached, True
    payload = await compute_transmission_on_subgraph(
        nodes, edges, seed_names, max_depth=max_depth, max_paths=50,
    )
    gov_set(cache_key, payload, ttl=TTL["transmission"])
    return payload, False


_ATTR_VALUE_MAX = 500
_ATTR_KEY_MAX = 40


def _build_node_attr_map(nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """主体名 → {subject_id, source_attributes}：图谱节点全属性快照。

    用于把协同监管分析出的风险主体「所有属性」随黑名单一起落到 MySQL，
    供黑名单详情页展示（无需再回查 Neo4j）。
    """
    from risk_transmission.service import _node_name

    out: dict[str, dict[str, Any]] = {}
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        name = _node_name(node)
        if not name:
            continue
        props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
        attrs: dict[str, Any] = {}
        labels = node.get("labels")
        if labels:
            attrs["labels"] = [str(x) for x in labels][:10]
        entity_type = node.get("entity_type") or node.get("type")
        if entity_type:
            attrs["entity_type"] = str(entity_type)
        count = 0
        for key, value in props.items():
            if count >= _ATTR_KEY_MAX:
                break
            if value is None or value == "":
                continue
            text = str(value)
            attrs[str(key)] = text if len(text) <= _ATTR_VALUE_MAX else f"{text[:_ATTR_VALUE_MAX]}…"
            count += 1
        if not attrs:
            continue
        node_id = str(node.get("id") or "")[:64] or None
        out[name] = {"subject_id": node_id, "source_attributes": attrs}
    return out


def _risk_fusion(
    community: dict[str, Any],
    transmission: dict[str, Any],
) -> list[dict[str, Any]]:
    """融合群体与传导结果，产出 high-risk 主体清单。

    传导侧：risk_level == high 的路径 affected_entities 累加 transmission_score；
    群体侧：主体所在群体规模/风险补充 community_score；
    final_score = 0.6*transmission + 0.4*community（缺省时按传导分）。
    """
    scores: dict[str, dict[str, Any]] = {}
    for path in transmission.get("paths", []):
        if str(path.get("risk_level", "")).lower() != "high":
            continue
        score = float(path.get("score", 0) or 0) / 100.0
        evidence = path.get("path_description", "")
        for affected in path.get("affected_entities", []):
            if not isinstance(affected, dict):
                continue
            name = str(affected.get("name") or affected.get("entity_name") or "").strip()
            if not name:
                continue
            entry = scores.setdefault(name, {"transmission_score": 0.0, "community_score": 0.0})
            entry["transmission_score"] = max(entry["transmission_score"], score)
            entry["evidence_summary"] = (entry.get("evidence_summary", "") or evidence)[:500]

    # 群体侧补充：主体所在群体存在时给一个社区风险分
    for comm in community.get("communities", []):
        members = comm.get("members", [])
        risk = float(comm.get("risk_score", 0) or 0)
        for member in members:
            if not isinstance(member, dict):
                continue
            name = str(member.get("name") or "").strip()
            if name in scores:
                scores[name]["community_score"] = max(scores[name]["community_score"], risk or 0.3)

    high_entities: list[dict[str, Any]] = []
    for name, entry in scores.items():
        transmission_score = round(entry["transmission_score"], 4)
        community_score = round(entry.get("community_score") or 0.0, 4)
        final_score = round(0.6 * transmission_score + 0.4 * community_score, 4)
        if final_score >= 0.75:
            risk_level = 5
        elif final_score >= 0.55:
            risk_level = 4
        elif final_score >= 0.35:
            risk_level = 3
        else:
            risk_level = 2
        high_entities.append({
            "subject_name": name,
            "risk_level": risk_level,
            "risk_score": final_score,
            "community_score": community_score or None,
            "transmission_score": transmission_score,
            "evidence_summary": entry.get("evidence_summary", ""),
        })
    high_entities.sort(key=lambda x: x["risk_score"], reverse=True)
    return high_entities


async def execute_run(
    run_id: str,
    analysis_id: str,
    *,
    workspace: str,
    username: str | None,
    seed_names: list[str],
    seed_ids: list[str],
    force: bool = False,
) -> None:
    """执行一次自动编排（后台任务入口）。"""
    await _set_run(run_id, status="running", current_stage="subgraph")
    await _publish(run_id, analysis_id, "analysis.started", "analysis", "started")
    # 运行开始即把 running 状态落库：GET analysis 是前端刷新/轮询的权威来源，
    # 避免运行中读到上一轮的旧状态而误判已结束。
    await _persist_run_status(analysis_id, status="running", current_stage="subgraph")

    # 服务端步骤计时（epoch ms，与前端 Date.now() 同口径）：
    # SSE 断线 / 页面刷新 / 服务重启后，由 GET analysis 回填「耗时/缓存/降级」标记。
    step_timings: dict[str, dict[str, Any]] = {}

    def _step_start(step: str) -> None:
        step_timings[step] = {"startedAt": int(time.time() * 1000)}

    def _step_end(step: str) -> int:
        timing = step_timings.setdefault(step, {"startedAt": int(time.time() * 1000)})
        timing["finishedAt"] = int(time.time() * 1000)
        timing["durationMs"] = int(max(0, timing["finishedAt"] - timing["startedAt"]))
        return int(timing["durationMs"])

    try:
        # ── 1. subgraph（一次） ──
        _step_start("subgraph")
        await _set_run(run_id, current_stage="subgraph")
        await _publish(run_id, analysis_id, "subgraph.started", "subgraph", "started")
        original_seed_names = list(seed_names)
        nodes, edges, from_cache, resolved_seed_names = await _build_subgraph(
            seed_names=seed_names, seed_ids=seed_ids, workspace=workspace, force=force,
        )
        # 种子名以子图节点为准（resolver 规范化结果可能不在子图中）
        from risk_transmission.service import _node_name

        node_name_set = set()
        for node in nodes:
            name = _node_name(node) if isinstance(node, dict) else ""
            if name:
                node_name_set.add(name)
        effective_seeds = [s for s in resolved_seed_names if s in node_name_set]
        if not effective_seeds:
            effective_seeds = [s for s in original_seed_names if s in node_name_set]
        if not effective_seeds:
            effective_seeds = list(node_name_set)[:5]
        seed_names = effective_seeds
        subgraph_hash = subgraph_hash_of(nodes, edges)
        subgraph_duration_ms = _step_end("subgraph")
        if from_cache:
            await _publish(run_id, analysis_id, "subgraph.cache_hit", "subgraph", "cache_hit",
                           subgraphHash=subgraph_hash)
        await _publish(run_id, analysis_id, "subgraph.completed", "subgraph", "completed",
                       nodeCount=len(nodes), edgeCount=len(edges),
                       subgraphHash=subgraph_hash, fromCache=from_cache,
                       durationMs=subgraph_duration_ms)
        if not nodes:
            raise ValueError("证据子图为空，无法继续分析")

        # ── 2. community ∥ transmission ──
        await _set_run(run_id, current_stage="community_transmission")
        await _publish(run_id, analysis_id, "community.started", "community", "started")
        await _publish(run_id, analysis_id, "transmission.started", "transmission", "started")

        async def _timed(step: str, coro: Any) -> Any:
            """执行一步并记录服务端计时；异常也记录结束时间（供失败恢复）。"""
            _step_start(step)
            try:
                result = await coro
            except BaseException:  # noqa: BLE001 - 记录后原样抛出
                step_timings[step]["failed"] = True
                step_timings[step]["finishedAt"] = int(time.time() * 1000)
                raise
            _step_end(step)
            return result

        parallel_t0 = time.perf_counter()
        community_task = asyncio.create_task(
            _timed("community", _community_cached(nodes, edges, method="auto", min_size=2, workspace=workspace, force=force)),
        )
        transmission_task = asyncio.create_task(
            _timed("transmission", _transmission_cached(nodes, edges, seed_names, max_depth=2, workspace=workspace, force=force)),
        )
        community_result, transmission_result = await asyncio.gather(
            community_task, transmission_task, return_exceptions=True,
        )
        if isinstance(community_result, BaseException):
            raise community_result
        community, community_from_cache = community_result
        transmission_warning = ""
        if isinstance(transmission_result, BaseException):
            # 风险传导失败（如识别主体中没有企业、无有效起始企业）：
            # 降级为空结果并标记 degraded，不中断整体编排（报告/名单仍可生成）。
            transmission_warning = str(transmission_result)[:300] or type(transmission_result).__name__
            logger.warning("[orchestrator] transmission degraded: %s", transmission_warning)
            transmission = {
                "algorithm": "risk_path_enumeration",
                "paths": [],
                "nodes": [],
                "edges": [],
                "rounds": [],
                "warnings": [transmission_warning],
                "degraded": True,
            }
            transmission_from_cache = False
        else:
            transmission, transmission_from_cache = transmission_result
        parallel_wall_ms = int((time.perf_counter() - parallel_t0) * 1000)
        logger.info(
            "[orchestrator] parallel wall=%dms community_from_cache=%s transmission_from_cache=%s",
            parallel_wall_ms, community_from_cache, transmission_from_cache,
        )
        if community_from_cache:
            await _publish(run_id, analysis_id, "community.cache_hit", "community", "cache_hit")
        if transmission_from_cache:
            await _publish(run_id, analysis_id, "transmission.cache_hit", "transmission", "cache_hit")
        await _publish(run_id, analysis_id, "community.completed", "community", "completed",
                       fromCache=community_from_cache,
                       communityCount=len(community.get("communities", [])),
                       durationMs=step_timings.get("community", {}).get("durationMs"))
        transmission_event: dict[str, Any] = {
            "fromCache": transmission_from_cache,
            "pathCount": len(transmission.get("paths", [])),
            "degraded": bool(transmission.get("degraded")),
            "durationMs": step_timings.get("transmission", {}).get("durationMs"),
        }
        if transmission_event["degraded"]:
            transmission_event["summary"] = f"风险传导降级：{transmission_warning}"
        await _publish(run_id, analysis_id, "transmission.completed", "transmission", "completed",
                       **transmission_event)

        # ── 3. risk fusion ──
        high_entities = _risk_fusion(community, transmission)

        # ── 4. blacklist UPSERT（幂等） ──
        await _set_run(run_id, current_stage="blacklist")
        await _publish(run_id, analysis_id, "blacklist.started", "blacklist", "started",
                       candidateCount=len(high_entities))
        blacklist_result: dict[str, Any] = {"inserted": 0, "updated": 0, "skipped": 0, "total": 0}
        if high_entities:
            from services.governance_blacklist_service import upsert_blacklist_batch
            from db import get_db

            node_attr_map = _build_node_attr_map(nodes)
            entries = [
                {
                    **entity,
                    "analysis_id": analysis_id,
                    "event_id": "",
                    "algorithm_version": "2026-09-11-v1",
                    "threshold_version": "v1",
                    "reason": f"自动分析判定高风险（评分 {entity['risk_score']:.2f}）",
                    **node_attr_map.get(entity["subject_name"], {}),
                }
                for entity in high_entities
            ]
            db = get_db()
            async with db._session_factory() as session:
                blacklist_result = await upsert_blacklist_batch(session, entries, username=username)
        await _publish(run_id, analysis_id, "blacklist.completed", "blacklist", "completed",
                       **blacklist_result)

        # ── 5. report（只消费已有结果；缺前置结果报错） ──
        await _set_run(run_id, current_stage="report")
        await _publish(run_id, analysis_id, "report.started", "report", "started")
        _step_start("report")
        report = await asyncio.wait_for(
            _generate_report(
                analysis_id=analysis_id, seed_names=seed_names, seed_ids=seed_ids,
                nodes=nodes, edges=edges, community=community, transmission=transmission,
                blacklist_count=len(high_entities),
            ),
            timeout=REPORT_TIMEOUT_SECONDS,
        )
        report_duration_ms = _step_end("report")
        await _publish(run_id, analysis_id, "report.completed", "report", "completed",
                       reportId=report.get("reportId") or analysis_id,
                       durationMs=report_duration_ms)

        # ── 6. GovernanceAnalysis 状态落库（含各步骤服务端计时） ──
        await _persist_final_state(
            analysis_id, workspace, report,
            step_timings=step_timings,
            subgraph_from_cache=from_cache,
            community_from_cache=community_from_cache,
            transmission_from_cache=transmission_from_cache,
            transmission_degraded=bool(transmission.get("degraded")),
        )

        # ── 6.5 运行产物落缓存：供前端面板回填（子图/群体/传导/报告） ──
        _store_run_results(analysis_id, workspace, {
            "subgraph": {"nodes": nodes, "edges": edges},
            "community": community,
            "transmission": transmission,
            "report": report,
            "seedNames": seed_names,
        })

        await _set_run(run_id, status="completed", current_stage="completed",
                       finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        await _publish(run_id, analysis_id, "analysis.completed", "analysis", "completed",
                       blacklistCount=len(high_entities),
                       parallelWallMs=parallel_wall_ms)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[orchestrator] run %s failed", run_id)
        if isinstance(exc, asyncio.TimeoutError):
            error_text = f"报告生成超时（>{REPORT_TIMEOUT_SECONDS}s），自动编排终止"
        else:
            error_text = str(exc)[:500] or type(exc).__name__
        await _set_run(run_id, status="failed", current_stage="failed",
                       error=error_text, finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        await _publish(run_id, analysis_id, "analysis.failed", "analysis", "failed",
                       error=error_text)
        # 失败也要持久化步骤状态与计时（刷新/断线恢复时保留已产生的耗时与失败标记）
        await _persist_failed_state(analysis_id, step_timings)


async def _generate_report(
    *,
    analysis_id: str,
    seed_names: list[str],
    seed_ids: list[str],
    nodes: list[dict],
    edges: list[dict],
    community: dict[str, Any],
    transmission: dict[str, Any],
    blacklist_count: int,
) -> dict[str, Any]:
    """确定性报告：只消费已算好的 community/transmission，缺前置结果即报错。"""
    if not isinstance(community, dict) or not isinstance(transmission, dict):
        raise ValueError("report 前置结果缺失（community/transmission），自动编排终止，不静默重算")

    from api.governance_routes import ComplianceReportRequest, _build_compliance_report

    subject_name = seed_names[0] if seed_names else (seed_ids[0] if seed_ids else "目标主体")
    enriched_paths = [{
        "pathId": p.get("path_id", ""),
        "riskLevel": p.get("risk_level", "medium"),
        "score": float(p.get("score", 0)),
        "confidence": float(p.get("confidence", 0)),
        "pathType": p.get("path_type", "credit_risk_transmission"),
        "nodeIds": p.get("node_ids", []),
        "edgeIds": p.get("edge_ids", []),
        "affectedEntities": p.get("affected_entities", []),
        "pathDescription": p.get("path_description", ""),
    } for p in transmission.get("paths", [])]
    community_payload = {
        "seedNodes": [
            {"id": "", "name": name, "type": "COMPANY"} for name in seed_names
        ],
        "communities": community.get("communities", []),
        "connectedSubgraph": {"nodes": nodes, "edges": edges},
        "subgraph": {"nodes": nodes, "edges": edges},
    }
    risk_payload = {
        "riskPaths": enriched_paths,
        "summary": {
            "riskPathCount": len(enriched_paths),
            "highRiskCount": sum(1 for p in enriched_paths if p.get("riskLevel") == "high"),
            "activatedEntityCount": len(nodes),
        },
    }
    req = ComplianceReportRequest(
        query=f"请分析{subject_name}的协同治理社区报告（自动编排，黑名单命中 {blacklist_count}）",
        seedNames=seed_names,
        seedIds=seed_ids,
        communityDiscovery=community_payload,
        riskPaths=risk_payload,
        responseMode="summary",
        exportFormats=[],
        exportWord=False,
    )
    provider = REPORT_PROVIDER or _build_compliance_report
    return await asyncio.to_thread(provider, req)


async def _persist_final_state(
    analysis_id: str,
    workspace: str,
    report: dict[str, Any],
    *,
    step_timings: dict[str, dict[str, Any]] | None = None,
    subgraph_from_cache: bool = False,
    community_from_cache: bool = False,
    transmission_from_cache: bool = False,
    transmission_degraded: bool = False,
) -> None:
    """将最终业务状态写入 GovernanceAnalysis（MySQL，含各步骤服务端计时）。"""
    try:
        from db import get_db
        from services.governance_analysis_service import update_analysis

        timings = step_timings or {}
        steps_patch: dict[str, dict[str, Any]] = {}
        flag_map: dict[str, dict[str, Any]] = {
            "subgraph": {"cached": subgraph_from_cache},
            "community": {"cached": community_from_cache},
            "transmission": {
                "cached": transmission_from_cache,
                "degraded": transmission_degraded,
            },
        }
        for step, timing in timings.items():
            patch: dict[str, Any] = {"status": "success"}
            patch.update(flag_map.get(step, {}))
            patch.update(timing)
            steps_patch[step] = patch
        # report 步骤保留原有完成摘要
        report_patch = dict(steps_patch.get("report") or {})
        report_patch.update({"status": "success", "summary": "自动编排完成", "cached": False})
        steps_patch["report"] = report_patch

        db = get_db()
        async with db._session_factory() as session:
            await update_analysis(
                session, analysis_id,
                current_stage="report",
                status="completed",
                steps_patch=steps_patch,
                result_ref=str(report.get("reportId") or analysis_id),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[orchestrator] persist final state failed: %s", exc)


async def _persist_failed_state(
    analysis_id: str,
    step_timings: dict[str, dict[str, Any]],
) -> None:
    """运行失败时持久化步骤状态与计时（正常结束的步骤记 success，未结束或报错的记 failed）。"""
    try:
        from db import get_db
        from services.governance_analysis_service import update_analysis

        steps_patch: dict[str, dict[str, Any]] = {}
        for step in ("subgraph", "community", "transmission", "report"):
            timing = step_timings.get(step)
            if not timing:
                continue
            done = bool(timing.get("finishedAt")) and not timing.get("failed")
            patch: dict[str, Any] = {"status": "success" if done else "failed"}
            patch.update(timing)
            steps_patch[step] = patch
        if not steps_patch:
            return
        db = get_db()
        async with db._session_factory() as session:
            await update_analysis(
                session, analysis_id,
                current_stage="failed",
                status="failed",
                steps_patch=steps_patch,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[orchestrator] persist failed state failed: %s", exc)


async def _persist_run_status(analysis_id: str, *, status: str, current_stage: str) -> None:
    """运行级状态落库（running 等；供前端刷新后恢复权威状态）。"""
    try:
        from db import get_db
        from services.governance_analysis_service import update_analysis

        db = get_db()
        async with db._session_factory() as session:
            await update_analysis(
                session, analysis_id,
                current_stage=current_stage,
                status=status,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[orchestrator] persist run status failed: %s", exc)


def _store_run_results(analysis_id: str, workspace: str, results: dict[str, Any]) -> None:
    """一键分析产物落缓存（前端面板回填用；内存降级，进程重启后失效）。

    子图全量可达数 MB，使用单独放大的缓存上限（32MB）。
    """
    try:
        gov_set(
            gov_key("analysis_results", workspace, entity=analysis_id),
            results,
            ttl=TTL["report"],
            max_bytes=32 * 1024 * 1024,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[orchestrator] store run results failed: %s", exc)


def get_analysis_results(analysis_id: str, workspace: str = "default") -> dict[str, Any] | None:
    """读取一键分析产物（GET /analyses/{id}/results）。"""
    payload = gov_get(gov_key("analysis_results", workspace, entity=analysis_id))
    return payload if isinstance(payload, dict) else None


def start_run(
    analysis_id: str,
    *,
    workspace: str = "default",
    username: str | None = None,
    seed_names: list[str] | None = None,
    seed_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """创建一次执行（立即返回 runId，后台执行）。"""
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    _runs[run_id] = {
        "runId": run_id,
        "analysisId": analysis_id,
        "status": "running",
        "currentStage": "pending",
        "startedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "finishedAt": None,
        "error": None,
    }
    asyncio.create_task(execute_run(
        run_id, analysis_id,
        workspace=workspace, username=username,
        seed_names=list(seed_names or []),
        seed_ids=list(seed_ids or []),
        force=force,
    ))
    return _runs[run_id]
