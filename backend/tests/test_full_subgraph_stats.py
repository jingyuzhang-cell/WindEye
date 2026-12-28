# -*- coding: utf-8 -*-
"""Full Evidence Subgraph 改造的单元测试。

覆盖：
  Test 1/2 — stats 与 nodes/edges 数量一致
  Test 3   — nodeTypes 求和等于 nodeCount（primary type 语义）
  Test 4   — layers 求和等于 nodeCount
  Test 5   — expand_subgraph Phase 3：末跳加入的主体也能补齐证据邻居（monkeypatch 模拟）
  Test 6   — 安全护栏触发时显式 truncated=True + safetyLimit
"""
import pytest

from api import graph_routes as gr


def _node(node_id: str, labels: list[str]) -> dict:
    return {"id": node_id, "element_id": node_id, "labels": labels, "properties": {"name": node_id}}


def _edge(edge_id: str, src: str, tgt: str, rel_type: str = "RELATED") -> dict:
    return {"id": edge_id, "source": src, "target": tgt, "type": rel_type, "relation": rel_type}


def test_stats_node_edge_counts_match():
    nodes = [
        _node("a", ["Entity", "NODE", "COMPANY"]),
        _node("b", ["Entity", "NODE", "PERSON"]),
        _node("c", ["Entity", "NODE", "EVENT"]),
        _node("d", ["Entity", "NODE", "RiskFeature"]),
        _node("e", ["Entity", "NODE", "Law"]),
    ]
    edges = [
        _edge("r1", "a", "c", "TRIGGERS"),
        _edge("r2", "b", "a", "WORK"),
        _edge("r3", "c", "d", "REFLECTS"),
    ]
    stats = gr._build_full_subgraph_stats(nodes, edges)
    assert stats["nodeCount"] == len(nodes) == 5
    assert stats["edgeCount"] == len(edges) == 3


def test_stats_node_types_sum_equals_node_count():
    nodes = [
        _node("a", ["Entity", "NODE", "COMPANY"]),
        _node("b", ["Entity", "NODE", "COMPANY"]),
        _node("c", ["Entity", "NODE", "EVENT"]),
        _node("d", ["Entity", "NODE", "RiskFactor"]),
        _node("e", ["Entity", "NODE", "Regulation"]),
    ]
    stats = gr._build_full_subgraph_stats(nodes, [])
    assert sum(stats["nodeTypes"].values()) == stats["nodeCount"] == 5
    assert stats["nodeTypes"].get("COMPANY") == 2


def test_stats_layers_sum_equals_node_count():
    nodes = [
        _node("a", ["Entity", "NODE", "COMPANY"]),   # Subject
        _node("b", ["Entity", "NODE", "PERSON"]),    # Subject
        _node("c", ["Entity", "NODE", "EVENT"]),     # Event
        _node("d", ["Entity", "NODE", "RiskFeature"]),  # Feature
        _node("e", ["Entity", "NODE", "Law"]),       # Regulation
    ]
    stats = gr._build_full_subgraph_stats(nodes, [])
    layers = stats["layers"]
    assert layers["Subject"] == 2
    assert layers["Event"] == 1
    assert layers["Feature"] == 1
    assert layers["Regulation"] == 1
    assert sum(layers.values()) == stats["nodeCount"] == 5


def test_stats_relation_types_aggregated():
    edges = [
        _edge("r1", "a", "b", "INVEST"),
        _edge("r2", "a", "c", "INVEST"),
        _edge("r3", "b", "c", "SUE"),
    ]
    stats = gr._build_full_subgraph_stats([], edges)
    assert stats["relationTypes"] == {"INVEST": 2, "SUE": 1}


class _FakeDb:
    """极简 fake：只提供 execute_read_with_summary，由 monkeypatch 决定返回内容。"""


@pytest.fixture()
def fake_db(monkeypatch):
    """monkeypatch expand_subgraph 依赖的 DB 查询函数，模拟末跳主体证据闭包。"""
    db = _FakeDb()

    def fake_fetch_nodes_slim(database, node_ids):
        out = {}
        for nid in node_ids:
            if nid == "subject_b":
                out[nid] = _node(nid, ["Entity", "NODE", "COMPANY"])
            elif nid == "evidence_1":
                out[nid] = _node(nid, ["Entity", "NODE", "EVENT"])
            else:
                out[nid] = _node(nid, ["Entity", "NODE", "COMPANY"])
        return out

    def fake_neighbors_batch(database, node_ids, neighbor_labels, extra_filter, rel_whitelist):
        is_subject_query = "COMPANY" in neighbor_labels
        out = {}
        for src in node_ids:
            if is_subject_query:
                if src == "subject_a":
                    # 末跳引入主体 subject_b（Subject→Subject）
                    out[src] = [{"m": type("M", (), {"element_id": "subject_b", "labels": ["COMPANY"]})(), "r": None}]
            else:
                if src == "subject_b":
                    # 证据邻居只挂在 subject_b 上 → 只能由 Phase 3 闭包补齐
                    out[src] = [{"m": type("M", (), {"element_id": "evidence_1", "labels": ["EVENT"]})(), "r": None}]
        return out

    monkeypatch.setattr(gr, "_fetch_nodes_slim", fake_fetch_nodes_slim)
    monkeypatch.setattr(gr, "_query_neighbors_by_labels_batch", fake_neighbors_batch)

    def fake_degrees(database, node_ids):
        return {nid: 1 for nid in node_ids}

    monkeypatch.setattr(gr, "get_node_degrees_for_client", fake_degrees)

    def fake_execute_read_with_summary(query, params=None, timeout_seconds=30.0):
        return [], {}

    db.execute_read_with_summary = fake_execute_read_with_summary
    return db


def test_phase3_closure_adds_evidence_for_final_hop_subject(fake_db):
    """末跳加入的主体（subject_b）也必须补齐其证据邻居（evidence_1）。"""
    result = gr.expand_subgraph(
        db=fake_db,
        center_ids=["subject_a"],
        depth=1,
        subject_node_limit=1000,
        node_limit=1000,
        expansion_policy="evidence_first",
        pruning_config={"policy": "none", "maxExpandDegree": 200, "highDegreeLabels": set(),
                        "keepHighDegreeNode": True, "includePruningSummary": False},
    )
    node_ids = {n["id"] for n in result["nodes"]}
    assert "evidence_1" in node_ids, "Phase 3 应把末跳主体的证据邻居并入 Full Evidence Subgraph"
    stats = result["stats"]
    assert stats["nodeCount"] == len(result["nodes"])
    assert stats["edgeCount"] == len(result["edges"])
    assert stats["layers"]["Event"] >= 1


def test_safety_guard_reports_truncated(fake_db):
    """安全护栏触发时返回显式 truncated + safetyLimit。"""
    result = gr.expand_subgraph(
        db=fake_db,
        center_ids=["subject_a"],
        depth=1,
        node_limit=1000,
        subject_node_limit=1000,
        safety_max_nodes=2,   # 极小护栏：证据闭包把节点推到 3，触发显式截断
        expansion_policy="evidence_first",
        pruning_config={"policy": "none", "maxExpandDegree": 200, "highDegreeLabels": set(),
                        "keepHighDegreeNode": True, "includePruningSummary": False},
    )
    summary = result["summary"]
    assert summary["truncated"] is True
    assert summary.get("safetyLimit") == {"nodes": 2, "edges": gr.FULL_SUBGRAPH_SAFETY_MAX_EDGES}
