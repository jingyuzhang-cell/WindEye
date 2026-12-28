"""Tests for RiskTransmissionService — algorithm correctness.

These tests bypass Neo4j by directly populating the service's internal
adjacency list, keeping the focus on the deterministic propagation
algorithm (BFS → DAG → risk combination → path ranking).
"""

from __future__ import annotations

from collections import defaultdict

import pytest

from risk_transmission.service import RelationEdge, RiskTransmissionService


# ── Helpers ──────────────────────────────────────────────────────────────


def _build_service(edges: list[RelationEdge]) -> RiskTransmissionService:
    """Create a pre-loaded service with the given adjacency without touching Neo4j."""
    service = RiskTransmissionService()
    outgoing: dict[str, list[RelationEdge]] = defaultdict(list)
    entities: set[str] = set()
    for edge in edges:
        outgoing[edge.source].append(edge)
        entities.add(edge.source)
        entities.add(edge.target)
    service._outgoing = dict(outgoing)
    service._entities = entities
    service._loaded = True
    return service


# ── Test data ────────────────────────────────────────────────────────────

# Original JSON-based weights mapped to Neo4j types:
#   gllxid 3 (0.80) → GUARANTEE
#   gllxid 5 (0.90) → WARNING
#   gllxid 6 (0.50) → CUSTOMER
#   gllxid 8 (0.90, reverse) → reversed CONTROL edge


@pytest.fixture()
def basic_service():
    """Two-hop chain: 风险公司 → 企业甲 → 企业乙, plus a branch."""
    return _build_service([
        RelationEdge("风险公司", "企业甲", "GUARANTEE", 0.80),
        RelationEdge("风险公司", "企业甲", "CUSTOMER", 0.50),
        RelationEdge("企业甲", "企业乙", "WARNING", 0.90),
        # Reversed-direction edge: 企业丁 → 企业乙 (was gllxid 8 reverse)
        RelationEdge("企业丁", "企业乙", "CONTROL", 0.90),
    ])


@pytest.fixture()
def variant_service():
    """Legal-form variant: 徐工集团工程机械股份有限公司 ↔ 有限公司."""
    return _build_service([
        RelationEdge(
            "徐工集团工程机械股份有限公司", "关联企业", "GUARANTEE", 0.80,
        ),
        RelationEdge(
            "其他企业", "徐工集团工程机械有限公司", "GUARANTEE", 0.80,
        ),
    ])


# ── Tests ────────────────────────────────────────────────────────────────


def test_combines_predecessor_risk_and_generates_multi_hop_paths(basic_service):
    """Multiple incoming edges combine via 1 - ∏(1 - risk·weight)."""
    result = basic_service.analyze(["风险公司"], max_depth=4, max_rounds=4)

    assert result["algorithm"] == "DyCreditTransmission"
    assert result["dataSource"] == "neo4j_graph"
    assert result["summary"]["roundCount"] >= 2

    # Path to 企业甲: two edges (GUARANTEE 0.80 + CUSTOMER 0.50)
    # combined = 1 - (1-0.8)*(1-0.5) = 1 - 0.2*0.5 = 0.9
    path_to_a = next(
        path for path in result["paths"]
        if path["affected_entities"][-1] == "企业甲"
    )
    assert path_to_a["confidence"] == pytest.approx(0.9)
    assert path_to_a["activated"] is True

    # Path to 企业乙: 风险公司 → 企业甲 → 企业乙
    path_to_b = next(
        path for path in result["paths"]
        if path["affected_entities"][-1] == "企业乙"
    )
    assert path_to_b["affected_entities"] == ["风险公司", "企业甲", "企业乙"]
    assert "GUARANTEE" in path_to_b["relations"] or "CUSTOMER" in path_to_b["relations"]
    assert "WARNING" in path_to_b["relations"]
    assert all(path["algorithm"] == "DyCreditTransmission" for path in result["paths"])


def test_reverse_direction_edge(basic_service):
    """Edge 企业丁 → 企业乙 was originally type 8 (reverse); now direction is explicit."""
    result = basic_service.analyze(["企业丁"], max_depth=2, max_rounds=1)

    # 企业丁 → 企业乙 should be found
    assert any(
        path["affected_entities"] == ["企业丁", "企业乙"]
        for path in result["paths"]
    )


def test_reports_ambiguous_or_missing_seed(basic_service):
    """Non-existent seed raises ValueError."""
    with pytest.raises(ValueError, match="没有找到有效"):
        basic_service.analyze(["不存在的企业"])


def test_resolves_company_legal_form_variants(variant_service):
    """Normalised legal-form matching finds the propagating variant."""
    result = variant_service.analyze(["徐工集团工程机械有限公司"], max_rounds=1)

    assert result["seedEntities"] == ["徐工集团工程机械股份有限公司"]
    assert result["paths"][0]["affected_entities"] == [
        "徐工集团工程机械股份有限公司",
        "关联企业",
    ]


def test_short_name_requires_confirmation():
    """Ambiguous short name without exact match fails; full name succeeds."""
    edges = [
        RelationEdge(
            "一心堂药业集团股份有限公司", f"总部关联企业{i}", "GUARANTEE", 0.80,
        )
        for i in range(6)
    ]
    edges.extend([
        RelationEdge(
            "一心堂药业集团股份有限公司昆明连锁店", "门店关联企业", "GUARANTEE", 0.80,
        ),
        RelationEdge(
            "一心堂健康管理有限公司", "健康业务关联企业", "GUARANTEE", 0.80,
        ),
    ])
    service = _build_service(edges)

    # Short name is ambiguous — raises ValueError
    with pytest.raises(ValueError, match="没有找到有效"):
        service.analyze(["一心堂"], max_rounds=1)

    # Full name succeeds
    result = service.analyze(["一心堂药业集团股份有限公司"], max_rounds=1)
    assert result["seedEntities"] == ["一心堂药业集团股份有限公司"]
    assert result["summary"]["pathCount"] == 6


def test_relation_type_is_string(basic_service):
    """Migrated service uses Neo4j string types, not integer gllxid."""
    result = basic_service.analyze(["风险公司"], max_rounds=1)

    for path in result["paths"]:
        for rel in path["relations"]:
            assert isinstance(rel, str)
            assert rel in ("GUARANTEE", "CUSTOMER", "WARNING", "CONTROL")

    for edge in result["edges"]:
        assert isinstance(edge["relation"], str)


def test_node_ids_reuse_known_ids(basic_service):
    """When known_node_ids is provided, output reuses those IDs."""
    known = {"风险公司": "kg-node-001", "企业甲": "kg-node-002"}
    result = basic_service.analyze(
        ["风险公司"], max_rounds=1, known_node_ids=known,
    )

    path = result["paths"][0]
    assert path["node_ids"][0] == "kg-node-001"  # reused
    assert path["node_ids"][1] == "kg-node-002"  # reused


def test_edges_output_has_relation_field(basic_service):
    """Output edges carry 'relation' (string) and 'confidence' (float)."""
    result = basic_service.analyze(["风险公司"], max_rounds=4)

    assert len(result["edges"]) > 0
    for edge in result["edges"]:
        assert isinstance(edge["id"], str)
        assert isinstance(edge["source"], str)
        assert isinstance(edge["target"], str)
        assert isinstance(edge["relation"], str)
        assert isinstance(edge["confidence"], float)
        assert 0.0 < edge["confidence"] <= 1.0


def test_singleton_returns_same_instance():
    """get_risk_transmission_service returns a shared singleton."""
    from risk_transmission import get_risk_transmission_service

    s1 = get_risk_transmission_service()
    s2 = get_risk_transmission_service()
    assert s1 is s2


def test_subgraph_mode_preserves_direct_company_relation_and_evidence():
    service = RiskTransmissionService()
    nodes = [
        {"id": "company-a", "labels": ["COMPANY"], "properties": {"COMPANY_NM": "企业甲"}},
        {"id": "company-b", "labels": ["COMPANY"], "properties": {"COMPANY_NM": "企业乙"}},
    ]
    edges = [
        {"id": "kg-edge-1", "source": "company-a", "target": "company-b", "relation": "GUARANTEE"},
    ]

    result = service.analyze_on_subgraph(nodes, edges, ["企业甲"], max_rounds=1)

    assert result["paths"][0]["affected_entities"] == ["企业甲", "企业乙"]
    assert result["paths"][0]["source_evidence"] == ["kg-edge-1"]
    assert result["paths"][0]["steps"][0]["source_evidence"] == ["kg-edge-1"]
