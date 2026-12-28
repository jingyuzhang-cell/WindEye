from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.open_routes import _external_id, router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_graph_search_uses_server_defaults_and_returns_business_graph(monkeypatch):
    def fake_search(req):
        assert req.query == "徐工集团"
        assert req.depth == 1
        assert req.limit == 500
        assert req.nodeLimit == 500
        assert req.edgeLimit == 2000
        assert req.layer == "all"
        assert req.type == "all"
        assert req.includeProperties is False
        assert req.outputFormat == "both"
        assert req.traversalMode == "bfs"
        return {
            "success": True,
            "traceId": "trc-001",
            "matchedNodes": [{
                "id": "neo4j-company-1",
                "labels": ["COMPANY", "Subject"],
                "properties": {"name": "徐工集团工程机械股份有限公司", "secret": "hidden"},
            }],
            "nodes": [
                {"id": "neo4j-company-1", "labels": ["COMPANY"], "properties": {"name": "徐工集团工程机械股份有限公司"}},
                {"id": "neo4j-company-2", "labels": ["COMPANY"], "properties": {"name": "某关联企业"}},
            ],
            "edges": [{"id": "e1", "source": "neo4j-company-1", "target": "neo4j-company-2", "type": "INVEST"}],
            "summary": {"matchedCount": 1},
        }

    monkeypatch.setattr("api.open_routes.search_all_layers_post", fake_search)
    response = _client().post("/api/open/v1/graph/search-all", json={"query": "徐工集团"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["summary"] == {"matchedCount": 1, "nodeCount": 2, "relationCount": 1}
    assert payload["data"]["matchedNodes"][0]["id"].startswith("ent-")
    assert payload["data"]["relations"][0]["relation"] == "投资"
    raw = json.dumps(payload, ensure_ascii=False)
    assert "properties" not in raw
    assert "labels" not in raw
    assert "neo4j-company-1" not in raw


def test_graph_search_depth_zero_returns_matches_without_relations(monkeypatch):
    monkeypatch.setattr(
        "api.open_routes.search_all_layers_post",
        lambda req: {
            "success": True,
            "matchedNodes": [{"id": "n1", "labels": ["COMPANY"], "properties": {"name": "徐工集团"}}],
            "nodes": [{"id": "n2", "labels": ["COMPANY"], "properties": {"name": "不应返回"}}],
            "edges": [{"source": "n1", "target": "n2", "type": "INVEST"}],
            "summary": {},
        },
    )
    payload = _client().post(
        "/api/open/v1/graph/search-all",
        json={"query": "徐工集团", "depth": 0, "limit": 500},
    ).json()
    assert len(payload["data"]["nodes"]) == 1
    assert payload["data"]["relations"] == []


def test_graph_expand_accepts_search_external_id(monkeypatch):
    external_id = _external_id("neo4j-company-1")

    def fake_expand(node_id, req):
        assert node_id == "neo4j-company-1"
        assert req.depth == 2
        assert req.nodeLimit == 500
        assert req.edgeLimit == 2000
        assert req.includeProperties is False
        assert req.traversalMode == "bfs"
        return {
            "success": True,
            "traceId": "trc-002",
            "nodes": [
                {"id": "neo4j-company-1", "labels": ["COMPANY"], "properties": {"name": "徐工集团工程机械股份有限公司"}},
                {"id": "neo4j-company-2", "labels": ["COMPANY"], "properties": {"name": "某关联企业"}},
            ],
            "edges": [
                {"id": "e1", "source": "neo4j-company-1", "target": "neo4j-company-2", "type": "INVEST"},
                {"id": "e1", "source": "neo4j-company-1", "target": "neo4j-company-2", "type": "INVEST"},
            ],
            "summary": {},
        }

    monkeypatch.setattr("api.open_routes.expand_node_post", fake_expand)
    payload = _client().post(f"/api/open/v1/graph/expand/{external_id}", json={}).json()
    assert payload["success"] is True
    assert payload["data"]["centerNode"]["name"] == "徐工集团工程机械股份有限公司"
    assert len(payload["data"]["nodes"]) == 1
    assert len(payload["data"]["relations"]) == 1
    assert payload["data"]["summary"] == {
        "depth": 2,
        "nodeCount": 2,
        "relationCount": 1,
        "truncated": False,
    }


def test_graph_expand_rejects_invalid_external_id():
    payload = _client().post("/api/open/v1/graph/expand/neo4j-company-1", json={}).json()
    assert payload["success"] is False
    assert payload["code"] == "INVALID_NODE_ID"


def test_community_returns_subject_all_communities_and_top_members(monkeypatch):
    def fake_community(req):
        assert req.maxNodes == 500
        assert req.keyMemberLimit == 50
        assert req.responseMode == "full"
        return {
            "success": True,
            "traceId": "trc-003",
            "data": {
                "subject": {"id": "n1", "name": req.subjectName, "type": "COMPANY"},
                "targetCommunity": {"communityId": 2, "name": "徐工集团关联群体", "size": 88, "riskLevel": "medium"},
                "communities": [
                    {"communityId": 2, "name": "徐工集团关联群体", "memberCount": 88, "riskLevel": "medium"},
                    {"communityId": 3, "name": "供应链群体", "memberCount": 20, "riskLevel": "low"},
                ],
                "keyMembers": [
                    {"id": "n1", "name": req.subjectName, "role": "core", "type": "COMPANY"},
                    {"id": "n2", "name": "某关联公司", "role": "bridge", "type": "COMPANY"},
                ],
                "communityGraph": {"nodes": ["must-not-leak"]},
            },
            "summary": {"memberCount": 500},
        }

    monkeypatch.setattr("api.open_routes.public_community_discovery", fake_community)
    payload = _client().post(
        "/api/open/v1/community",
        json={"entity": "徐工集团工程机械股份有限公司", "topK": 50},
    ).json()
    assert payload["data"]["subject"]["type"] == "company"
    assert payload["data"]["communityCount"] == 2
    assert payload["data"]["summary"] == {
        "communityCount": 2,
        "memberCount": 500,
        "targetCommunitySize": 88,
    }
    assert payload["data"]["keyMembers"][0]["type"] == "company"
    raw = json.dumps(payload, ensure_ascii=False)
    assert "communityGraph" not in raw
    assert "entityCommunityMap" not in raw


def test_risk_paths_returns_subject_object_and_five_simple_paths(monkeypatch):
    def fake_risk(req):
        assert req.maxPaths == 5
        return {
            "success": True,
            "traceId": "trc-004",
            "data": {
                "subject": {"id": "n1", "name": req.subjectName, "type": "COMPANY"},
                "paths": [{
                    "pathId": "path-001",
                    "riskLevel": "high",
                    "riskScore": 86,
                    "description": "担保风险路径",
                    "nodes": [
                        {"id": "n1", "name": req.subjectName, "type": "COMPANY"},
                        {"id": "n2", "name": "某关联企业", "type": "COMPANY"},
                    ],
                    "relations": ["GUARANTEE"],
                    "evidence": [{"source": "court"}],
                }],
                "viewModel": {"must": "not leak"},
            },
        }

    monkeypatch.setattr("api.open_routes.public_risk_paths", fake_risk)
    payload = _client().post(
        "/api/open/v1/risk-paths",
        json={"entity": "徐工集团工程机械股份有限公司", "topK": 5},
    ).json()
    assert payload["data"]["subject"]["name"] == "徐工集团工程机械股份有限公司"
    assert payload["data"]["pathCount"] == 1
    assert payload["data"]["paths"][0]["steps"][0]["relation"] == "担保"
    assert "viewModel" not in json.dumps(payload, ensure_ascii=False)


def test_governance_report_succeeds_only_with_download_url(monkeypatch):
    def fake_report(req):
        assert req.includeDocx is True
        return {
            "success": True,
            "traceId": "trc-005",
            "data": {
                "subject": {"id": "n1", "name": req.subjectName, "type": "COMPANY"},
                "riskAssessment": {"riskLevel": "high", "summary": "发现两条高风险路径。"},
                "governanceActions": [{"description": "优先复核高风险担保关系"}],
                "report": {
                    "reportId": "WIND-GOV-001",
                    "download": {"downloadUrl": "/files/WIND-GOV-001.docx"},
                },
            },
        }

    monkeypatch.setattr("api.open_routes.public_compliance_report", fake_report)
    payload = _client().post(
        "/api/open/v1/governance-report",
        json={"entity": "徐工集团工程机械股份有限公司"},
    ).json()
    assert payload["success"] is True
    assert payload["data"]["downloadUrl"] == "/files/WIND-GOV-001.docx"


def test_governance_report_export_failure_is_not_success(monkeypatch):
    monkeypatch.setattr(
        "api.open_routes.public_compliance_report",
        lambda req: {
            "success": True,
            "traceId": "trc-006",
            "data": {
                "subject": {"name": req.subjectName},
                "riskAssessment": {"riskLevel": "high", "summary": "摘要"},
                "report": {"reportId": "WIND-GOV-002", "download": {}},
            },
        },
    )
    payload = _client().post(
        "/api/open/v1/governance-report",
        json={"entity": "徐工集团工程机械股份有限公司"},
    ).json()
    assert payload == {
        "success": False,
        "code": "REPORT_EXPORT_FAILED",
        "message": "报告文件生成失败",
        "traceId": "trc-006",
        "data": None,
    }


def test_exactly_five_anonymous_open_paths_are_registered():
    paths = {route.path for route in router.routes}
    assert paths == {
        "/api/open/v1/graph/search-all",
        "/api/open/v1/graph/expand/{node_id}",
        "/api/open/v1/community",
        "/api/open/v1/risk-paths",
        "/api/open/v1/governance-report",
    }
    assert "/api/open/v1/search" not in paths
    assert "/api/open/v1/relations" not in paths
