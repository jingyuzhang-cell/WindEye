from __future__ import annotations

from typing import Any, AsyncGenerator

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.base import GovernanceModule


class ComplianceModule(GovernanceModule):
    name = "compliance"
    # Compliance consumes transmission paths and community/graph evidence.
    depends_on = ["risk_path", "community"]
    output_events = ["compliance", "compliance_scores"]

    async def run(
        self,
        ctx: GovernanceContext,
        services: Any,
        publisher: EventPublisher,
    ) -> AsyncGenerator[str, None]:
        if ctx.report or ctx.intent_type != "risk_analysis":
            return

        interpreted_paths = (ctx.risk_paths or {}).get("interpreted_paths", [])
        ctx.compliance = await services.compliance.match(
            interpreted_paths,
            ctx.anomalies,
            ctx.subgraph.nodes,
        )

        from dra_ma.tools.compliance_scorer import ComplianceScorer

        ctx.compliance_scores = ComplianceScorer.score_nodes(ctx.subgraph.nodes, ctx.compliance)

        yield publisher.emit(
            "compliance",
            "compliance",
            "success",
            ctx.compliance,
        )
        yield publisher.emit(
            "compliance",
            "compliance_scores",
            "success",
            ctx.compliance_scores,
        )
