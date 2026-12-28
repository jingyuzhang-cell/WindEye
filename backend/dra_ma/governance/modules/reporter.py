from __future__ import annotations

import logging
from typing import Any, AsyncGenerator

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.base import GovernanceModule

logger = logging.getLogger(__name__)


class ReporterModule(GovernanceModule):
    name = "reporter"
    depends_on = ["governance"]
    output_events = ["compliance_indicators", "report", "done"]

    async def run(
        self,
        ctx: GovernanceContext,
        services: Any,
        publisher: EventPublisher,
    ) -> AsyncGenerator[str, None]:
        if ctx.report or ctx.terminal or ctx.intent_type != "risk_analysis":
            return

        nodes = ctx.subgraph.nodes
        edges = ctx.subgraph.edges
        interpreted_paths = (ctx.risk_paths or {}).get("interpreted_paths", [])

        # ── Consistency validation: all risk-path node_ids must exist in the subgraph ──
        subgraph_node_ids = {str(n.get("id") or n.get("element_id", "")) for n in nodes}
        orphan_path_nodes: list[str] = []
        for path in interpreted_paths:
            for nid in path.get("node_ids") or []:
                if str(nid) not in subgraph_node_ids:
                    orphan_path_nodes.append(str(nid))
        if orphan_path_nodes:
            logger.warning(
                "[ReporterConsistency] %d risk-path node(s) not found in subgraph: %s",
                len(orphan_path_nodes), orphan_path_nodes[:10],
            )
            ctx.warnings.append(
                f"数据一致性警告：{len(orphan_path_nodes)} 个风险路径节点不在证据子图中，"
                "报告可能引用图谱外节点。"
            )

        ctx.evidence_chains = services.evidence_builder.build(
            {
                "nodes": nodes,
                "edges": edges,
                "evidence_paths": ctx.subgraph.evidence_paths,
                "cypher_records": ctx.subgraph.cypher_records,
                "verified_claims": ctx.subgraph.verified_claims,
                "confidence": ctx.subgraph.confidence,
            },
            ctx.analytics,
        )

        ctx.compliance_indicators = services.compliance_indicator_engine.compute(
            nodes,
            edges,
            interpreted_paths,
            ctx.compliance,
            evidence_chains={
                "chains": [
                    {
                        "claim_id": chain.claim_id,
                        "claim": chain.claim,
                        "confidence": chain.confidence,
                        "verifier_score": chain.verifier_score,
                    }
                    for chain in ctx.evidence_chains.chains
                ],
                "overall_confidence": ctx.evidence_chains.overall_confidence,
            },
            risk_scores=ctx.scoring,
        )
        yield publisher.emit(
            "reporting",
            "stage",
            "running",
            {"stage_name": "报告生成", "agent_action": "生成结构化风险报告..."},
        )

        evidence_payload = {
            "chains": [
                {
                    "claim_id": chain.claim_id,
                    "claim": chain.claim,
                    "confidence": chain.confidence,
                    "supporting_nodes": chain.supporting_nodes,
                    "supporting_edges": chain.supporting_edges,
                }
                for chain in ctx.evidence_chains.chains
            ],
            "overall_confidence": ctx.evidence_chains.overall_confidence,
        }
        resolved_payload = [
            services._serialize_resolved(entity)
            for entity in ctx.resolved_entities
        ]
        from new_report.code.governance_report_adapter import generate_governance_report

        try:
            ctx.report = generate_governance_report(
                ctx,
                evidence_payload,
                resolved_payload,
            )
        except Exception as exc:
            logger.exception("[Reporter] deterministic report engine failed")
            ctx.warnings.append(f"新版报告引擎执行失败，已使用固定模板：{exc}")
            ctx.report = _fallback_report(
                ctx,
                evidence_payload,
                resolved_payload,
                str(exc),
            )

        from dra_ma.governance.analysis_store import put_analysis

        try:
            put_analysis(ctx.analysis_id, {
                "query": ctx.query,
                "report": ctx.report,
                "subgraph": {"nodes": nodes, "edges": edges},
                "communities": ctx.expanded_communities
                    or (ctx.communities or {}).get("communities", []),
                "risk_paths": interpreted_paths,
            })
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("[Reporter] analysis snapshot persistence failed: %s", exc)
            ctx.warnings.append(f"报告快照保存失败：{exc}")

        yield publisher.emit("reporting", "report", "success", ctx.report)
        yield publisher.emit(
            "done",
            "done",
            "success",
            {
                "intent_type": "risk_analysis",
                "risk_level": ctx.scoring.get("level"),
                "node_count": len(nodes),
                "edge_count": len(edges),
                "analysis_id": ctx.analysis_id,
            },
        )


def _fallback_report(
    ctx: GovernanceContext,
    evidence_chains: dict[str, Any],
    resolved_entities: list[dict[str, Any]],
    error: str,
) -> dict[str, Any]:
    """Evidence-safe fixed template used only if the new renderer fails."""
    level = str((ctx.scoring or {}).get("level") or "insufficient_evidence")
    summary = (
        "报告模板渲染失败，以下内容仅保留已完成的结构化分析结果；"
        "系统未新增任何未经证据支持的事实性结论。"
    )
    markdown = (
        f"# 协同治理分析报告\n\n## 当前状态\n\n{summary}\n\n"
        f"- 风险等级：{level}\n"
        f"- 风险路径：{len((ctx.risk_paths or {}).get('interpreted_paths', []))} 条\n"
        f"- 报告引擎错误：{error}\n"
    )
    return {
        "analysis_id": ctx.analysis_id,
        "report_id": ctx.analysis_id,
        "query_summary": ctx.query,
        "executive_summary": summary,
        "entity_stats": ctx.entity_stats,
        "community_info": ctx.communities,
        "entity_community_map": ctx.entity_community_map,
        "risk_paths": (ctx.risk_paths or {}).get("interpreted_paths", []),
        "anomaly_findings": ctx.anomalies,
        "compliance_matches": ctx.compliance,
        "risk_scores": ctx.scoring,
        "governance_plan": ctx.governance,
        "overall_risk_level": level,
        "recommendations": [],
        "markdown_report": markdown,
        "integrated_report": markdown,
        "subtasks_completed": 6,
        "subgraph_summary": {
            "node_count": len(getattr(ctx.subgraph, "nodes", []) or []),
            "edge_count": len(getattr(ctx.subgraph, "edges", []) or []),
        },
        "resolved_entities": resolved_entities,
        "evidence_chains": evidence_chains,
        "report_engine": "fixed_template_fallback",
    }
