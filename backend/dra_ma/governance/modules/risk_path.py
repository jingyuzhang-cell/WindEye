from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, AsyncGenerator

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.base import GovernanceModule
from risk_transmission import get_risk_transmission_service

logger = logging.getLogger(__name__)


class RiskPathModule(GovernanceModule):
    name = "risk_path"
    # Must run after subgraph + community so ctx.subgraph.nodes and
    # ctx.entity_community_map are populated for name→nodeId lookup and
    # community_path linkage.
    depends_on = ["entity_resolution", "subgraph", "community"]
    output_events = ["risk_paths", "anomaly_findings"]

    async def run(
        self,
        ctx: GovernanceContext,
        services: Any,
        publisher: EventPublisher,
    ) -> AsyncGenerator[str, None]:
        if ctx.report or ctx.intent_type != "risk_analysis":
            return

        yield publisher.emit(
            "risk_analysis",
            "stage",
            "running",
            {"stage_name": "风险分析", "agent_action": "解释风险路径与异常..."},
        )

        seed_names = _resolve_seed_names(ctx)
        subgraph_nodes = ctx.subgraph.nodes if ctx.subgraph is not None else []
        known_node_ids = _build_name_to_node_id(subgraph_nodes)
        for entity in ctx.resolved_entities:
            name = str(getattr(entity, "canonical_name", None) or getattr(entity, "raw", "")).strip()
            node_id = str(getattr(entity, "kg_node_id", "") or "").strip()
            if name and node_id:
                known_node_ids.setdefault(name, node_id)
        transmission: dict[str, Any]
        # Build subgraph edge list for the transmission algorithm.
        subgraph_edges = ctx.subgraph.edges if ctx.subgraph is not None else []
        try:
            transmission = await asyncio.to_thread(
                get_risk_transmission_service().analyze_on_subgraph,
                subgraph_nodes,
                subgraph_edges,
                seed_names,
                max_depth=_env_int("RISK_TRANSMISSION_MAX_DEPTH", 4),
                max_rounds=_env_int("RISK_TRANSMISSION_MAX_ROUNDS", 8),
                max_nodes=_env_int("RISK_TRANSMISSION_MAX_NODES", 1000),
                max_paths=_env_int("RISK_TRANSMISSION_MAX_PATHS", 100),
                known_node_ids=known_node_ids,
            )
            interpreted_paths = transmission["paths"]
            ctx.warnings.extend(transmission.get("warnings", []))
        except Exception as exc:
            # Keep the governance pipeline available if deployment data is
            # temporarily missing, while making the fallback explicit.
            logger.exception("[RiskTransmission] deterministic algorithm failed")
            warning = f"风险传导算法不可用，已回退到知识图谱候选路径：{exc}"
            ctx.warnings.append(warning)
            interpreted_paths = list(ctx.candidate_risk_paths)
            transmission = {
                "algorithm": "legacy_candidate_fallback",
                "nodes": [],
                "edges": [],
                "rounds": [],
                "warnings": [warning],
                "summary": {"roundCount": 0, "pathCount": len(interpreted_paths)},
            }

        interpreted_paths, rejected_count = _require_path_evidence(
            interpreted_paths,
            subgraph_edges,
        )
        if rejected_count:
            warning = f"已排除 {rejected_count} 条缺少来源证据的候选风险路径"
            ctx.warnings.append(warning)
            transmission.setdefault("warnings", []).append(warning)
        merged_paths = list(interpreted_paths)
        ctx.anomalies = _derive_anomalies(interpreted_paths)

        # ── Community path linkage ──────────────────────────────────────
        # Build community_path for each merged path using the expanded or
        # Phase-A entity_community_map.
        entity_map = _resolve_entity_community_map(ctx)

        for path in merged_paths:
            node_ids = path.get("node_ids", [])
            community_path: list[int] = []
            for node_id in node_ids:
                entry = entity_map.get(str(node_id), {})
                community_id = entry.get("community_id") or entry.get("communityId")
                if community_id is not None and community_id not in community_path:
                    community_path.append(int(community_id))

            path["community_path"] = community_path

            if node_ids and not community_path:
                logger.warning(
                    "[RiskPathCommunityMap] path_id=%s node_ids=%d community_path_empty",
                    path.get("path_id"), len(node_ids),
                )
            else:
                logger.info(
                    "[RiskPathCommunityMap] path_id=%s node_ids=%d community_path=%s",
                    path.get("path_id"), len(node_ids), community_path,
                )

        ctx.risk_paths = {
            "candidate_paths": ctx.candidate_risk_paths,
            "interpreted_paths": interpreted_paths,
            "merged_paths": merged_paths,
            "algorithm": transmission.get("algorithm"),
            "transmission_nodes": transmission.get("nodes", []),
            "transmission_edges": transmission.get("edges", []),
            "transmission_rounds": [
                {
                    "round": item.get("round"),
                    "seedEntityCount": len(item.get("seedEntities", [])),
                    "newRiskEntityCount": len(item.get("newRiskEntities", [])),
                    "tripleCount": len(item.get("triples", [])),
                }
                for item in transmission.get("rounds", [])
            ],
            "transmission_summary": transmission.get("summary", {}),
            "warnings": transmission.get("warnings", []),
        }

        yield publisher.emit("risk_analysis", "risk_paths", "success", ctx.risk_paths)
        yield publisher.emit("risk_analysis", "anomaly_findings", "success", ctx.anomalies)


def _resolve_entity_community_map(ctx: GovernanceContext) -> dict[str, dict]:
    """Extract a flat {node_id: {community_id, role, isSeed, ...}} map from ctx.

    Prefers the expanded Phase-B map, falls back to the Phase-A map format.
    """
    # Phase B expanded format: {by_id: {node_id: {communities: [...]}}}
    expanded = ctx.expanded_entity_community_map
    if expanded:
        by_id = expanded.get("by_id", {})
        if by_id:
            result: dict[str, dict] = {}
            for node_id, entry in by_id.items():
                communities = entry.get("communities", [])
                if not communities:
                    continue
                primary = communities[0]
                result[str(node_id)] = {
                    "community_id": primary.get("community_id", 0),
                    "role": primary.get("role", "member"),
                    "isSeed": getattr(entry, "is_seed", False) or False,
                }
            return result

    # Phase A format: {entities: [{id, name, communities: [{community_id}]}]}
    phase_a = ctx.entity_community_map
    if phase_a:
        entities = phase_a.get("entities", [])
        result = {}
        for entity in entities:
            entity_id = str(entity.get("id", ""))
            if not entity_id:
                continue
            communities = entity.get("communities", [])
            if not communities:
                continue
            primary = communities[0]
            result[entity_id] = {
                "community_id": primary.get("community_id", 0),
                "role": primary.get("role", "member"),
                "isSeed": False,
            }
        return result

    return {}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _resolve_seed_names(ctx: GovernanceContext) -> list[str]:
    names: list[str] = []
    for entity in ctx.resolved_entities:
        value = str(
            getattr(entity, "canonical_name", None)
            or getattr(entity, "raw", "")
        ).strip()
        if value and value not in names:
            names.append(value)
    for value in ctx.raw_entities:
        name = str(value).strip()
        if name and name not in names:
            names.append(name)
    return names


def _build_name_to_node_id(nodes: list[dict[str, Any]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for node in nodes:
        node_id = str(node.get("id") or node.get("element_id") or "").strip()
        props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
        for raw_name in (
            node.get("name"),
            node.get("label"),
            node.get("title"),
            props.get("name"),
            props.get("COMPANY_NM"),
            props.get("zh_name"),
        ):
            name = str(raw_name or "").strip()
            if node_id and name:
                result[name] = node_id
    return result


def _require_path_evidence(
    paths: list[dict[str, Any]],
    subgraph_edges: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Attach graph-edge provenance and reject unsupported path claims."""
    available_edge_ids = {
        str(edge.get("id") or "").strip()
        for edge in subgraph_edges
        if str(edge.get("id") or "").strip()
    }
    accepted: list[dict[str, Any]] = []
    rejected = 0
    for raw_path in paths:
        path = dict(raw_path)
        evidence_ids = [
            str(item).strip()
            for item in (path.get("source_evidence") or [])
            if str(item).strip() in available_edge_ids
        ]
        if not evidence_ids:
            evidence_ids = [
                str(item).strip()
                for item in (path.get("edge_ids") or [])
                if str(item).strip() in available_edge_ids
            ]
        evidence_ids = list(dict.fromkeys(evidence_ids))
        if not evidence_ids:
            rejected += 1
            continue
        path["source_evidence"] = evidence_ids
        path["evidence_status"] = "verified_from_subgraph"
        accepted.append(path)
    return accepted, rejected


def _derive_anomalies(paths: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Derive anomaly findings from high-risk paths, with frontend-compatible keys.

    Produces dicts matching the frontend ``AnomalyFinding`` interface:
        anomaly_type, affected_entities, evidence, confidence
    """
    anomalies: list[dict[str, Any]] = []
    for path in paths:
        if path.get("risk_level") != "high":
            continue
        path_confidence = float(path.get("confidence", 0))
        anomalies.append(
            {
                # ── Frontend AnomalyFinding interface ──
                "anomaly_type": "risk_transmission_threshold_exceeded",
                "affected_entities": path.get("affected_entities", []),
                "evidence": (
                    f"传播路径综合影响值 {path_confidence:.3f} "
                    "超过算法风险阈值 0.795"
                ),
                "confidence": path_confidence,
                # ── Internal fields (preserved for downstream modules) ──
                "type": "risk_transmission_threshold_exceeded",
                "severity": "high",
                "path_id": path.get("path_id"),
                "entities": path.get("affected_entities", []),
                "description": (
                    f"传播路径综合影响值 {path_confidence:.3f} "
                    "超过算法风险阈值 0.795"
                ),
                "source": "DyCreditTransmission",
            }
        )
    return anomalies
