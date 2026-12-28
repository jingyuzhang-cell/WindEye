from __future__ import annotations

import logging
from typing import Any, AsyncGenerator

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.base import GovernanceModule

logger = logging.getLogger(__name__)


class CommunityModule(GovernanceModule):
    name = "community"
    depends_on = ["subgraph"]
    output_events = [
        "entity_stats",
        "community",
        "entity_community_map",
        "candidate_risk_paths",
        "expanded_community",
    ]

    async def run(
        self,
        ctx: GovernanceContext,
        services: Any,
        publisher: EventPublisher,
    ) -> AsyncGenerator[str, None]:
        if ctx.report:
            return

        yield publisher.emit(
            "graph_analytics",
            "stage",
            "running",
            {"stage_name": "图计算分析", "agent_action": "计算图谱统计指标与候选群体..."},
        )

        status = "success"
        try:
            ctx.analytics = await services._run_graph_analytics(ctx.subgraph)
            ctx.entity_stats = ctx.analytics.entity_stats
            ctx.communities = ctx.analytics.communities
            ctx.entity_community_map = ctx.analytics.entity_community_map
            ctx.candidate_risk_paths = ctx.analytics.candidate_risk_paths
        except Exception as exc:
            status = "warning"
            logger.exception("[Community] graph analytics failed")
            ctx.analytics = None
            ctx.entity_stats = {
                "total_entities": len(getattr(ctx.subgraph, "nodes", []) or []),
                "entity_type_counts": {},
                "top_entities": [],
            }
            ctx.communities = {
                "communities": [],
                "algorithm": "error",
                "reason": f"图计算分析失败：{exc}",
            }
            ctx.entity_community_map = {"entities": [], "unmapped_count": 0}
            ctx.candidate_risk_paths = []
            ctx.warnings.append(f"群体发现失败：{exc}")

        yield publisher.emit("graph_analytics", "entity_stats", status, ctx.entity_stats)
        yield publisher.emit("graph_analytics", "community", status, ctx.communities)
        yield publisher.emit(
            "graph_analytics",
            "entity_community_map",
            status,
            ctx.entity_community_map,
        )
        if ctx.candidate_risk_paths:
            yield publisher.emit(
                "graph_analytics",
                "candidate_risk_paths",
                "success",
                ctx.candidate_risk_paths,
            )

        if ctx.intent_type != "risk_analysis":
            return

        seed_ids = [
            str(entity.kg_node_id)
            for entity in (ctx.resolved_entities or [])
            if getattr(entity, "kg_node_id", None)
        ]
        try:
            expanded = _build_expanded_payload(ctx, seed_ids)
        except Exception as exc:
            logger.exception("[Community] expanded payload build failed")
            ctx.warnings.append(f"群体展示结果整理失败：{exc}")
            yield publisher.emit(
                "expanded_community",
                "expanded_community",
                "warning",
                {"communities": [], "reason": f"群体展示结果整理失败：{exc}"},
            )
            return

        ctx.expanded_community_result = expanded
        ctx.expanded_communities = expanded["communities"]
        ctx.expanded_entity_community_map = expanded["entity_community_map"]
        ctx.community_edges = expanded["community_edges"]
        ctx.community_graph = expanded["community_graph"]
        ctx.seed_community_id = expanded["seed_community_id"]
        yield publisher.emit(
            "expanded_community",
            "expanded_community",
            status,
            {
                "seedNodes": expanded["seed_nodes"],
                "communities": expanded["communities"],
                "seedCommunityId": expanded["seed_community_id"],
                "entityCommunityMap": expanded["entity_community_map"],
                "communityEdges": expanded["community_edges"],
                "communityGraph": expanded["community_graph"],
                "selectedMethod": expanded["selected_method"],
                "fallbackReason": expanded["fallback_reason"],
                "visualization": expanded["visualization"],
            },
        )


def _build_expanded_payload(
    ctx: GovernanceContext,
    seed_ids: list[str],
) -> dict[str, Any]:
    """Enrich the single Phase-A clustering result for the graph UI."""
    nodes = list(getattr(ctx.subgraph, "nodes", []) or [])
    edges = list(getattr(ctx.subgraph, "edges", []) or [])
    community_info = ctx.communities if isinstance(ctx.communities, dict) else {}
    raw_communities = community_info.get("communities", [])
    node_by_id = {
        str(node.get("id") or node.get("element_id") or ""): node
        for node in nodes
        if str(node.get("id") or node.get("element_id") or "")
    }
    community_by_node: dict[str, int] = {}
    for fallback_id, community in enumerate(raw_communities):
        cid = int(community.get("community_id", fallback_id))
        for member in community.get("members", []):
            member_id = str(member.get("id") or "")
            if member_id in node_by_id:
                community_by_node[member_id] = cid

    degree = {node_id: 0 for node_id in node_by_id}
    internal_degree = {node_id: 0 for node_id in node_by_id}
    external_degree = {node_id: 0 for node_id in node_by_id}
    community_edge_counts: dict[tuple[int, int], int] = {}
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source not in node_by_id or target not in node_by_id:
            continue
        degree[source] += 1
        degree[target] += 1
        source_cid = community_by_node.get(source)
        target_cid = community_by_node.get(target)
        if source_cid is not None and source_cid == target_cid:
            internal_degree[source] += 1
            internal_degree[target] += 1
        elif source_cid is not None and target_cid is not None:
            external_degree[source] += 1
            external_degree[target] += 1
            key = tuple(sorted((source_cid, target_cid)))
            community_edge_counts[key] = community_edge_counts.get(key, 0) + 1

    communities: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for fallback_id, raw in enumerate(raw_communities):
        cid = int(raw.get("community_id", fallback_id))
        member_ids = list(dict.fromkeys(
            str(member.get("id") or "")
            for member in raw.get("members", [])
            if str(member.get("id") or "") in node_by_id
        ))
        if not member_ids:
            continue
        ranked = sorted(member_ids, key=lambda node_id: degree[node_id], reverse=True)
        core_ids = set(ranked[: min(5, max(1, len(ranked) // 5))])
        members: list[dict[str, Any]] = []
        for node_id in ranked:
            node = node_by_id[node_id]
            props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
            role = "bridge" if external_degree[node_id] else (
                "core" if node_id in core_ids else "member"
            )
            labels = node.get("labels") or [node.get("type") or "Unknown"]
            member = {
                "id": node_id,
                "name": str(
                    node.get("name") or node.get("title") or props.get("name")
                    or props.get("COMPANY_NM") or node_id
                ),
                "type": str(labels[0]),
                "role": role,
                "degree": degree[node_id],
                "internal_degree": internal_degree[node_id],
                "external_degree": external_degree[node_id],
            }
            members.append(member)
            by_id[node_id] = {
                "id": node_id,
                "is_seed": node_id in seed_ids,
                "communities": [{
                    "community_id": cid,
                    "role": role,
                    "size": len(ranked),
                }],
            }
        internal_edges = sum(internal_degree[node_id] for node_id in ranked) // 2
        possible_edges = len(ranked) * (len(ranked) - 1) / 2
        communities.append({
            **raw,
            "community_id": cid,
            "size": len(ranked),
            "members": members,
            "member_ids": ranked,
            "internal_edges": internal_edges,
            "density": round(internal_edges / possible_edges, 4) if possible_edges else 0.0,
            "core_nodes": [item for item in members if item["role"] == "core"],
            "bridge_nodes": [item for item in members if item["role"] == "bridge"],
            "top_entities": members[:10],
        })

    community_edges = [
        {"source": source, "target": target, "weight": count}
        for (source, target), count in community_edge_counts.items()
    ]
    seed_community_id = next(
        (community_by_node[node_id] for node_id in seed_ids if node_id in community_by_node),
        None,
    )
    return {
        "communities": communities,
        "entity_community_map": {"by_id": by_id},
        "community_edges": community_edges,
        "community_graph": {
            "nodes": [
                {"id": community["community_id"], "size": community["size"]}
                for community in communities
            ],
            "edges": community_edges,
        },
        "seed_nodes": [node_by_id[node_id] for node_id in seed_ids if node_id in node_by_id],
        "seed_community_id": seed_community_id,
        "selected_method": community_info.get("selected_method")
            or community_info.get("algorithm"),
        "fallback_reason": community_info.get("fallback_reason"),
        "visualization": {"community_count": len(communities)},
    }
