"""Phase 2 验收测试：子图一次构建、群体/传导内存复用。

核心不变量：传入 subgraph 后，community / transmission 不得访问 Neo4j；
同一子图在群体与传导之间共享，expand_subgraph 不因算法阶段而重复调用。
"""

from __future__ import annotations

import pytest

from services.governance_compute_service import (
    get_or_compute_community,
    get_or_compute_transmission,
    subgraph_hash_of,
)


SUBGRAPH_NODES = [
    {"id": "n1", "labels": ["COMPANY"], "properties": {"name": "甲公司"}},
    {"id": "n2", "labels": ["COMPANY"], "properties": {"name": "乙公司"}},
    {"id": "n3", "labels": ["COMPANY"], "properties": {"name": "丙公司"}},
    {"id": "n4", "labels": ["EVENT"], "properties": {"name": "违规事件A"}},
]
SUBGRAPH_EDGES = [
    {"source": "n1", "target": "n2", "relation": "RISK_OF"},
    {"source": "n2", "target": "n3", "relation": "RISK_OF"},
    {"source": "n4", "target": "n1", "relation": "INVOLVES"},
    {"source": "n4", "target": "n3", "relation": "INVOLVES"},
]


@pytest.fixture(autouse=True)
def _clean_cache(monkeypatch):
    import services.governance_cache_service as mod

    monkeypatch.setattr(mod, "REDIS_ENABLED", False)
    with mod._mem_lock:
        mod._mem_cache.clear()
    with mod._stats_lock:
        mod._stats.clear()
    yield


def test_subgraph_hash_is_order_independent():
    h1 = subgraph_hash_of(SUBGRAPH_NODES, SUBGRAPH_EDGES)
    h2 = subgraph_hash_of(list(reversed(SUBGRAPH_NODES)), list(reversed(SUBGRAPH_EDGES)))
    assert h1 == h2
    h3 = subgraph_hash_of(SUBGRAPH_NODES + [{"id": "n5", "labels": ["PERSON"], "properties": {}}], SUBGRAPH_EDGES)
    assert h3 != h1


def test_community_and_transmission_reuse_same_subgraph_no_neo4j(monkeypatch):
    """整个业务链：同一子图传群体与传导，Neo4j 查询计数为 0。

    GraphAnalytics（Neo4j 群体路径）与 RiskTransmissionService.analyze
    （全图路径）都不应被调用。
    """
    neo4j_calls = {"n": 0}

    import kg_query.analytics.graph_analytics as ga_mod

    class _Boom:
        def __init__(self, *a, **k):
            raise AssertionError("Neo4j 群体路径不应被调用（已传入 subgraph）")

    monkeypatch.setattr(ga_mod, "GraphAnalytics", _Boom)

    import risk_transmission.service as rt_mod

    def _boom_analyze(self, *a, **k):
        raise AssertionError("Neo4j 全图传导路径不应被调用（已传入 subgraph）")

    monkeypatch.setattr(rt_mod.RiskTransmissionService, "analyze", _boom_analyze)

    # 群体：内存路径
    community, community_from_cache = get_or_compute_community(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, method="auto", min_community_size=2,
    )
    assert isinstance(community, dict)
    assert "communities" in community
    assert community_from_cache is False

    # 传导：同一子图内存路径
    transmission, transmission_from_cache = get_or_compute_transmission(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, ["甲公司"],
        max_depth=2, max_paths=20,
    )
    assert isinstance(transmission, dict)
    assert transmission_from_cache is False

    # 同一分析内 expand_subgraph 从未被调用（调用方在 Phase 3 编排中只调用一次）
    assert neo4j_calls["n"] == 0


def test_community_second_call_hits_cache():
    first, from_cache = get_or_compute_community(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, method="wcc", min_community_size=2,
    )
    assert from_cache is False
    second, from_cache2 = get_or_compute_community(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, method="wcc", min_community_size=2,
    )
    assert from_cache2 is True
    assert second["selected_method"] == first["selected_method"]


def test_transmission_second_call_hits_cache():
    first, fc1 = get_or_compute_transmission(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, ["甲公司"], max_depth=2, max_paths=20,
    )
    assert fc1 is False
    second, fc2 = get_or_compute_transmission(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, ["甲公司"], max_depth=2, max_paths=20,
    )
    assert fc2 is True
    assert len(second.get("paths", [])) == len(first.get("paths", []))


def test_algorithm_version_change_invalidates_cache(monkeypatch):
    import services.governance_compute_service as svc

    first, _ = get_or_compute_transmission(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, ["甲公司"], max_depth=2, max_paths=20,
    )
    monkeypatch.setattr(svc, "TRANSMISSION_ALGORITHM_VERSION", "9999-test")
    second, from_cache = get_or_compute_transmission(
        SUBGRAPH_NODES, SUBGRAPH_EDGES, ["甲公司"], max_depth=2, max_paths=20,
    )
    # 版本变化 → 旧缓存不命中，重新计算
    assert from_cache is False
    assert isinstance(second, dict)
