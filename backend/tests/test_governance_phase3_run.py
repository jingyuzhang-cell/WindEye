"""Phase 3 验收测试：一键编排（单次子图 + 并行 + 幂等黑名单 + 事件流）。"""

from __future__ import annotations

import asyncio

import pytest


SUBGRAPH_NODES = [
    {"id": "n1", "labels": ["COMPANY"], "properties": {"name": "甲公司"}},
    {"id": "n2", "labels": ["COMPANY"], "properties": {"name": "乙公司"}},
    {"id": "n3", "labels": ["COMPANY"], "properties": {"name": "丙公司"}},
    {"id": "n5", "labels": ["EVENT"], "properties": {"name": "违规事件A"}},
]
SUBGRAPH_EDGES = [
    {"source": "n1", "target": "n2", "relation": "CONTROL"},
    {"source": "n2", "target": "n3", "relation": "INVEST"},
    {"source": "n5", "target": "n1", "relation": "PUNISH"},
]


class FakeSession:
    def __init__(self) -> None:
        self.statements: list = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt, params=None):
        self.statements.append((str(stmt), dict(params or {})))
        return None

    async def commit(self):
        return None


class FakeDB:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []

    def _session_factory(self):
        session = FakeSession()
        self.sessions.append(session)
        return session


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    import services.governance_cache_service as cache_mod
    import services.governance_run_service as run_mod
    import db as db_mod

    monkeypatch.setattr(cache_mod, "REDIS_ENABLED", False)
    with cache_mod._mem_lock:
        cache_mod._mem_cache.clear()
    run_mod._runs.clear()
    monkeypatch.setattr(db_mod, "get_db", lambda: FakeDB())
    yield


def _make_run(monkeypatch):
    import services.governance_run_service as run_mod

    subgraph_calls = {"n": 0}
    report_calls = {"n": 0, "community": None, "transmission": None}

    def fake_subgraph(**kwargs):
        subgraph_calls["n"] += 1
        return {"nodes": SUBGRAPH_NODES, "edges": SUBGRAPH_EDGES}

    def fake_report(req):
        report_calls["n"] += 1
        report_calls["community"] = req.communityDiscovery
        report_calls["transmission"] = req.riskPaths
        return {"reportId": "rep-test-1", "riskLevel": "high", "totalScore": 80}

    monkeypatch.setattr(run_mod, "SUBGRAPH_PROVIDER", fake_subgraph)
    monkeypatch.setattr(run_mod, "REPORT_PROVIDER", fake_report)

    async def fake_persist(*args, **kwargs):
        return None

    monkeypatch.setattr(run_mod, "_persist_final_state", fake_persist)

    # 绕过真实实体解析（依赖 Neo4j/EntityResolver）
    monkeypatch.setattr(
        "api.governance_routes._resolve_seed_entities",
        lambda names, ids, **kw: {
            "resolvedSeedNames": list(names),
            "resolvedSeedIds": [f"4:test:{i}" for i in range(len(names))],
            "resolvedEntities": [],
        },
    )
    return subgraph_calls, report_calls


def test_auto_run_reuses_single_subgraph(monkeypatch):
    import services.governance_run_service as run_mod
    from services.governance_event_bus import event_bus

    subgraph_calls, report_calls = _make_run(monkeypatch)
    events: list[dict] = []

    async def fake_publish(run_id, event):
        events.append(event)

    monkeypatch.setattr(event_bus, "publish", fake_publish)

    asyncio.run(run_mod.execute_run(
        "run-test-1", "gov_test_1",
        workspace="default", username="tester",
        seed_names=["甲公司"], seed_ids=[],
        force=False,
    ))

    # ① 同一分析只调用一次子图构建
    assert subgraph_calls["n"] == 1
    # 报告消费了并行结果（不重算）
    assert report_calls["n"] == 1
    assert report_calls["community"] is not None
    assert report_calls["transmission"] is not None
    # 事件流完整
    event_names = [e["event"] for e in events]
    assert "analysis.started" in event_names
    assert "subgraph.completed" in event_names
    assert "community.completed" in event_names
    assert "transmission.completed" in event_names
    assert "analysis.completed" in event_names
    # 并行阶段无固定顺序，但 blacklist 必须在两者 completed 之后
    blacklist_idx = event_names.index("blacklist.started")
    assert blacklist_idx > event_names.index("community.completed")
    assert blacklist_idx > event_names.index("transmission.completed")
    # 两个阶段使用同一 subgraphHash
    hashes = {e.get("subgraphHash") for e in events if e.get("subgraphHash")}
    assert len(hashes) == 1


def test_auto_blacklist_upsert_is_idempotent(monkeypatch):
    import db as db_mod
    import services.governance_run_service as run_mod

    _make_run(monkeypatch)
    fake_db = FakeDB()
    monkeypatch.setattr(db_mod, "get_db", lambda: fake_db)
    # 固定 high-risk 清单，保证两次 run 的 blacklist 输入一致
    monkeypatch.setattr(
        run_mod,
        "_risk_fusion",
        lambda community, transmission: [
            {"subject_name": "乙公司", "risk_level": 5, "risk_score": 0.85,
             "community_score": 0.4, "transmission_score": 0.85, "evidence_summary": "e1"},
            {"subject_name": "丙公司", "risk_level": 4, "risk_score": 0.6,
             "community_score": None, "transmission_score": 0.6, "evidence_summary": "e2"},
        ],
    )

    asyncio.run(run_mod.execute_run(
        "run-test-2", "gov_test_2",
        workspace="default", username="tester",
        seed_names=["甲公司"], seed_ids=[],
        force=False,
    ))
    asyncio.run(run_mod.execute_run(
        "run-test-3", "gov_test_2",
        workspace="default", username="tester",
        seed_names=["甲公司"], seed_ids=[],
        force=False,
    ))

    identity_keys_by_run: list[set[str]] = []
    for session in fake_db.sessions:
        keys: set[str] = set()
        for stmt, params in session.statements:
            if "INSERT INTO blacklist" in stmt:
                assert "ON DUPLICATE KEY UPDATE" in stmt
                keys.add(params.get("identity_key", ""))
        identity_keys_by_run.append(keys)

    # 两次 run 写入相同 identity_key 集合（数据库级行数不翻倍）
    assert len(identity_keys_by_run) == 2
    assert identity_keys_by_run[0] == identity_keys_by_run[1]
    assert any(k.startswith("NAME:") for k in identity_keys_by_run[0])
    assert len(identity_keys_by_run[0]) == 2


def test_auto_run_failure_no_blacklist(monkeypatch):
    import services.governance_run_service as run_mod
    from services.governance_event_bus import event_bus

    def failing_subgraph(**kwargs):
        raise RuntimeError("Neo4j down")

    monkeypatch.setattr(run_mod, "SUBGRAPH_PROVIDER", failing_subgraph)
    events: list[dict] = []

    async def fake_publish(run_id, event):
        events.append(event)

    monkeypatch.setattr(event_bus, "publish", fake_publish)

    asyncio.run(run_mod.execute_run(
        "run-test-4", "gov_test_4",
        workspace="default", username="tester",
        seed_names=["甲公司"], seed_ids=[],
        force=False,
    ))

    event_names = [e["event"] for e in events]
    assert "analysis.failed" in event_names
    assert "blacklist.started" not in event_names
    assert "report.started" not in event_names
    run_state = run_mod.get_run("run-test-4")
    assert run_state["status"] == "failed"
    assert run_state["error"]


def test_risk_fusion_high_entities():
    from services.governance_run_service import _risk_fusion

    community = {
        "communities": [
            {"community_id": "c1", "size": 3, "risk_score": 0.4,
             "members": [{"id": "n2", "name": "乙公司"}]},
        ],
    }
    transmission = {
        "paths": [
            {"path_id": "p1", "risk_level": "high", "score": 85,
             "affected_entities": [{"name": "乙公司"}],
             "path_description": "甲公司控制乙公司"},
            {"path_id": "p2", "risk_level": "low", "score": 30,
             "affected_entities": [{"name": "丙公司"}],
             "path_description": "弱关联"},
        ],
    }
    high = _risk_fusion(community, transmission)
    assert len(high) == 1
    assert high[0]["subject_name"] == "乙公司"
    assert high[0]["transmission_score"] == 0.85
    assert high[0]["community_score"] == 0.4
    assert high[0]["risk_score"] == round(0.6 * 0.85 + 0.4 * 0.4, 4)
    # final = 0.67 → 0.55~0.75 档 → 4 级
    assert high[0]["risk_level"] == 4
