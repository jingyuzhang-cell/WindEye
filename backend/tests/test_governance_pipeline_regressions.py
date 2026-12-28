from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.community import CommunityModule
from dra_ma.governance.modules.evidence import EvidenceModule, _EvidenceSubgraph
from dra_ma.governance.modules.risk_path import _require_path_evidence
from dra_ma.governance.modules.reporter import ReporterModule
from new_report.code.governance_report_adapter import generate_governance_report


@pytest.mark.asyncio
async def test_zero_edge_subgraph_finishes_with_insufficient_evidence(monkeypatch):
    ctx = GovernanceContext(query="分析企业甲", intent_hint="risk_analysis")
    ctx.intent_type = "risk_analysis"
    ctx.resolved_entities = [
        SimpleNamespace(canonical_name="企业甲", kg_node_id="company-a")
    ]
    module = EvidenceModule()
    monkeypatch.setattr("dra_ma.governance.analysis_store.put_analysis", lambda *_args: None)
    monkeypatch.setattr(
        module,
        "_retrieve_via_search_all",
        AsyncMock(return_value=_EvidenceSubgraph(
            nodes=[{"id": "company-a", "labels": ["COMPANY"]}],
            edges=[],
            insufficient_entities=True,
            insufficient_reason="未检索到有效关系",
        )),
    )
    services = SimpleNamespace(
        _build_file_context_report=lambda **kwargs: {},
        _serialize_resolved=lambda item: {
            "canonical_name": item.canonical_name,
            "kg_node_id": item.kg_node_id,
        },
    )

    events = [
        json.loads(line)
        async for line in module.run(ctx, services, EventPublisher(ctx))
    ]

    assert ctx.report["overall_risk_level"] == "insufficient_evidence"
    assert ctx.report["risk_paths"] == []
    assert any(event["type"] == "report" and event["status"] == "warning" for event in events)


@pytest.mark.asyncio
async def test_community_failure_is_emitted_as_warning():
    ctx = GovernanceContext(query="分析企业甲")
    ctx.intent_type = "risk_analysis"
    ctx.subgraph = SimpleNamespace(nodes=[], edges=[])
    services = SimpleNamespace(_run_graph_analytics=AsyncMock(side_effect=RuntimeError("boom")))

    events = [
        json.loads(line)
        async for line in CommunityModule().run(ctx, services, EventPublisher(ctx))
    ]

    community_event = next(event for event in events if event["type"] == "community")
    assert community_event["status"] == "warning"
    assert community_event["data"]["algorithm"] == "error"


def test_paths_without_source_evidence_are_rejected():
    paths, rejected = _require_path_evidence(
        [{"path_id": "p1", "edge_ids": ["invented-edge"]}],
        [{"id": "real-edge", "source": "a", "target": "b"}],
    )

    assert paths == []
    assert rejected == 1


def test_new_report_adapter_uses_authoritative_scoring_and_governance():
    ctx = SimpleNamespace(
        query="分析企业甲",
        analysis_id="ana-template-test",
        subgraph=SimpleNamespace(
            nodes=[
                {"id": "a", "labels": ["COMPANY"], "properties": {"COMPANY_NM": "企业甲"}},
                {"id": "b", "labels": ["EVENT"], "properties": {"name": "处罚事件"}},
            ],
            edges=[{"id": "e1", "source": "a", "target": "b", "relation": "PUNISH"}],
        ),
        resolved_entities=[SimpleNamespace(kg_node_id="a")],
        expanded_communities=[],
        communities={"communities": [{
            "community_id": 0,
            "members": [{"id": "a", "name": "企业甲"}, {"id": "b", "name": "处罚事件"}],
        }]},
        seed_community_id=0,
        expanded_entity_community_map={},
        entity_community_map={},
        community_graph={},
        risk_paths={"interpreted_paths": []},
        anomalies=[],
        scoring={"level": "high", "final_overall": 91},
        governance={"actions": [{
            "target": "企业甲",
            "risk_issue": "处罚风险",
            "measure": "启动专项核查",
            "priority": "urgent",
            "department": "风控部",
        }]},
        compliance=[],
        entity_stats={"total_entities": 2},
    )

    result = generate_governance_report(
        ctx,
        {"chains": [{"claim": "企业甲与处罚事件存在图谱关系"}], "overall_confidence": 0.9},
        [{"canonical_name": "企业甲", "kg_node_id": "a"}],
    )

    assert result["analysis_id"] == "ana-template-test"
    assert result["overall_risk_level"] == "high"
    assert result["risk_scores"]["final_overall"] == 91
    assert result["governance_plan"]["actions"][0]["measure"] == "启动专项核查"
    assert "启动专项核查" in result["markdown_report"]


def test_analysis_export_does_not_recompute_graph(monkeypatch, tmp_path):
    from api import governance_routes

    snapshot = {
        "query": "分析企业甲",
        "report": {
            "analysis_id": "ana-test-1",
            "report_id": "ana-test-1",
            "executive_summary": "证据充分。",
            "risk_paths": [],
        },
    }
    monkeypatch.setattr(
        "dra_ma.governance.analysis_store.get_analysis",
        lambda analysis_id: snapshot if analysis_id == "ana-test-1" else None,
    )
    monkeypatch.setattr(governance_routes, "REPORT_OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(
        "dra_ma.reporting.DocxExporter.export",
        lambda self, report, metadata=None: b"docx-bytes",
    )
    monkeypatch.setattr(
        governance_routes,
        "community_discovery",
        lambda *_args, **_kwargs: pytest.fail("community discovery must not rerun"),
    )
    monkeypatch.setattr(
        governance_routes,
        "risk_paths",
        lambda *_args, **_kwargs: pytest.fail("risk paths must not rerun"),
    )

    response = governance_routes.export_analysis_report(
        governance_routes.AnalysisReportExportRequest(analysisId="ana-test-1")
    )

    assert response["analysis_id"] == "ana-test-1"
    assert response["pipeline_trace"]["recomputed"] is False
    assert (tmp_path / "ana-test-1.docx").read_bytes() == b"docx-bytes"


@pytest.mark.asyncio
async def test_reporter_module_uses_fixed_template_if_new_engine_fails(monkeypatch):
    ctx = GovernanceContext(query="分析企业甲")
    ctx.intent_type = "risk_analysis"
    ctx.subgraph = SimpleNamespace(
        nodes=[{"id": "a"}, {"id": "b"}],
        edges=[{"id": "e1", "source": "a", "target": "b"}],
        evidence_paths=[],
        cypher_records=[],
        verified_claims=[],
        confidence=0.8,
    )
    ctx.analytics = None
    ctx.risk_paths = {"interpreted_paths": []}
    ctx.compliance = []
    ctx.scoring = {"level": "low", "final_overall": 20}
    ctx.governance = {"actions": []}
    ctx.resolved_entities = []
    monkeypatch.setattr(
        "new_report.code.governance_report_adapter.generate_governance_report",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("renderer failed")),
    )
    monkeypatch.setattr("dra_ma.governance.analysis_store.put_analysis", lambda *_args: None)
    evidence_result = SimpleNamespace(chains=[], overall_confidence=0.0)
    services = SimpleNamespace(
        evidence_builder=SimpleNamespace(build=lambda *_args: evidence_result),
        compliance_indicator_engine=SimpleNamespace(compute=lambda *_args, **_kwargs: {}),
        _serialize_resolved=lambda item: item,
    )

    events = [
        json.loads(line)
        async for line in ReporterModule().run(ctx, services, EventPublisher(ctx))
    ]

    assert ctx.report["report_engine"] == "fixed_template_fallback"
    assert ctx.report["overall_risk_level"] == "low"
    assert any(event["type"] == "report" for event in events)
