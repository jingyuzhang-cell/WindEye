from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from .online_community_report_engine import OnlineCommunityReportEngine
from .online_perspective_builder import OnlinePerspectiveBuilder
from .online_report_context_builder import OnlineReportContextBuilder


def generate_governance_report(
    ctx: Any,
    evidence_chains: dict[str, Any],
    resolved_entities: list[dict[str, Any]],
) -> dict[str, Any]:
    """Render one report from completed governance-stage outputs.

    This adapter performs no graph queries, clustering, path enumeration,
    compliance matching, scoring, or governance planning.
    """
    nodes = list(getattr(ctx.subgraph, "nodes", []) or [])
    edges = list(getattr(ctx.subgraph, "edges", []) or [])
    interpreted_paths = (ctx.risk_paths or {}).get("interpreted_paths", [])
    communities = ctx.expanded_communities or (
        (ctx.communities or {}).get("communities", [])
        if isinstance(ctx.communities, dict) else []
    )
    seed_ids = {
        str(getattr(entity, "kg_node_id", "") or "")
        for entity in (ctx.resolved_entities or [])
    }
    seed_nodes = [
        node for node in nodes
        if str(node.get("id") or node.get("element_id") or "") in seed_ids
    ]
    if not seed_nodes and nodes:
        seed_nodes = nodes[:1]

    community_payload = {
        "subgraph": {"nodes": nodes, "edges": edges},
        "communities": communities,
        "seedCommunityId": ctx.seed_community_id,
        "entityCommunityMap": ctx.expanded_entity_community_map
            or ctx.entity_community_map or {},
        "communityGraph": ctx.community_graph or {},
        "summary": {
            "communityCount": len(communities),
            "nodeCount": len(nodes),
            "edgeCount": len(edges),
            "seedCommunityId": ctx.seed_community_id,
        },
    }
    risk_payload = {
        "riskPaths": interpreted_paths,
        "summary": {
            "riskPathCount": len(interpreted_paths),
            "highRiskCount": sum(
                1 for path in interpreted_paths
                if str(path.get("risk_level") or "").lower() == "high"
            ),
        },
    }
    request_view = SimpleNamespace(
        query=ctx.query,
        focusEntities=[
            item.get("canonical_name") or item.get("raw")
            for item in resolved_entities
            if item.get("canonical_name") or item.get("raw")
        ],
        seedNames=[],
        seedNodes=seed_nodes,
        subgraph=community_payload["subgraph"],
        communities=communities,
        riskPaths=interpreted_paths,
        anomalyFindings=ctx.anomalies,
    )
    context = OnlineReportContextBuilder().build(
        seed_nodes=seed_nodes,
        community_payload=community_payload,
        risk_payload=risk_payload,
        report_req=request_view,
    )
    bundle = OnlinePerspectiveBuilder().build(context)
    result = OnlineCommunityReportEngine().generate(
        context,
        bundle,
        request_view,
        authoritative={
            "analysis_id": ctx.analysis_id,
            "scoring": ctx.scoring or {},
            "governance_plan": ctx.governance or {},
            "evidence_chains": evidence_chains,
        },
    )

    level = str((ctx.scoring or {}).get("level") or "insufficient_evidence")
    if level == "insufficient_evidence":
        reason = str(
            (ctx.scoring or {}).get("reason")
            or "现有图谱关系和来源证据不足，无法形成稳定风险结论。"
        )
        result["executive_summary"] = reason
        result["markdown_report"] = (
            f"# 协同治理分析报告\n\n## 当前结论\n\n{reason}\n\n"
            "## 后续建议\n\n- 补充主体关系、风险事件和来源证据后重新分析。"
        )
        result["integrated_report"] = result["markdown_report"]
        if isinstance(result.get("report"), dict):
            result["report"]["executiveSummary"] = reason
            result["report"]["markdownReport"] = result["markdown_report"]

    authoritative_actions = list((ctx.governance or {}).get("actions", []))
    recommendations = [
        {
            "action": item.get("measure") or item.get("action") or "持续监测",
            "department": item.get("department") or "协同治理专班",
            "urgency": item.get("priority") or "normal",
            "reasoning": item.get("risk_issue") or "基于当前治理决策",
        }
        for item in authoritative_actions
        if isinstance(item, dict)
    ]
    result.update({
        "analysis_id": ctx.analysis_id,
        "report_id": ctx.analysis_id,
        "query_summary": ctx.query,
        "entity_stats": ctx.entity_stats,
        "community_info": ctx.communities,
        "entity_community_map": ctx.entity_community_map,
        "risk_paths": interpreted_paths,
        "anomaly_findings": ctx.anomalies,
        "compliance_matches": ctx.compliance,
        "risk_scores": ctx.scoring,
        "governance_plan": ctx.governance,
        "overall_risk_level": level,
        "recommendations": recommendations,
        "subtasks_completed": 6,
        "subgraph_summary": {"node_count": len(nodes), "edge_count": len(edges)},
        "resolved_entities": resolved_entities,
        "evidence_chains": evidence_chains,
    })
    return result
