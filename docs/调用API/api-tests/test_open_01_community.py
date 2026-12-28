"""开放 API 群体发现 — POST /api/open/v1/community

验证：公司名 → 子图 → 群体
"""
from __future__ import annotations

from api_test_common import (
    OUTPUT_DIR,
    call_json,
    parse_args,
    print_row,
    save_result,
)

DEFAULT_BASE_URL = "http://10.0.226.101:8002"
DEFAULT_COMPANY = "徐工集团工程机械股份有限公司"

DEFAULT_REQUEST: dict = {
    "topK": 50,
}


def validate_response(payload: dict) -> dict:
    """Validate open API community response structure."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["code"] = payload.get("code") == "OK"
    checks["traceId"] = isinstance(payload.get("traceId"), str)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

    # Subject
    subject = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    checks["data.subject"] = isinstance(subject, dict)
    checks["data.subject.id"] = isinstance(subject.get("id"), str) and len(subject.get("id", "")) > 0
    checks["data.subject.name"] = isinstance(subject.get("name"), str) and len(subject.get("name", "")) > 0

    # Target community
    community = data.get("community") if isinstance(data.get("community"), dict) else {}
    checks["data.community"] = isinstance(community, dict)
    checks["data.community.id"] = isinstance(community.get("id"), str)
    checks["data.community.size"] = isinstance(community.get("size"), (int, float)) and community.get("size", 0) > 0
    checks["data.community.riskLevel"] = isinstance(community.get("riskLevel"), str)

    # Communities list
    communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    checks["data.communityCount"] = isinstance(data.get("communityCount"), (int, float))
    checks["data.communities"] = len(communities) > 0

    # Key members
    key_members = data.get("keyMembers") if isinstance(data.get("keyMembers"), list) else []
    checks["data.keyMembers"] = isinstance(key_members, list) and len(key_members) > 0
    if key_members:
        km0 = key_members[0] if isinstance(key_members[0], dict) else {}
        checks["data.keyMembers[0].id"] = isinstance(km0.get("id"), str)
        checks["data.keyMembers[0].name"] = isinstance(km0.get("name"), str)
        checks["data.keyMembers[0].role"] = isinstance(km0.get("role"), str)

    # Subgraph
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    checks["data.subgraph"] = isinstance(subgraph, dict)
    checks["data.subgraph.nodeCount"] = isinstance(subgraph.get("nodeCount"), (int, float)) and subgraph.get("nodeCount", 0) > 0
    subgraph_nodes = subgraph.get("nodes") if isinstance(subgraph.get("nodes"), list) else []
    subgraph_edges = subgraph.get("edges") if isinstance(subgraph.get("edges"), list) else []
    checks["data.subgraph.nodes"] = len(subgraph_nodes) > 0
    checks["data.subgraph.edges"] = isinstance(subgraph_edges, list)

    # Summary
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    checks["data.summary.communityCount"] = isinstance(summary.get("communityCount"), (int, float))

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/open/v1/community"

    body = dict(DEFAULT_REQUEST)
    if request_overrides:
        body.update(request_overrides)
    body["entity"] = company

    result = call_json(base_url, "POST", api, body, timeout=120)
    response = result.get("response")
    payload = response if isinstance(response, dict) else {}

    validation = validate_response(payload)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    community = data.get("community") if isinstance(data.get("community"), dict) else {}
    communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    key_members = data.get("keyMembers") if isinstance(data.get("keyMembers"), list) else []

    save_result("open_01_community.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "code": payload.get("code"),
        "message": payload.get("message"),
        "traceId": payload.get("traceId"),
        "subject": data.get("subject"),
        "community": community,
        "communityCount": data.get("communityCount"),
        "communities": communities[:10] if isinstance(communities, list) else [],
        "keyMembers": key_members[:10] if isinstance(key_members, list) else [],
        "subgraph": {
            "nodeCount": subgraph.get("nodeCount"),
            "edgeCount": subgraph.get("edgeCount"),
            "nodeSampleCount": len(subgraph.get("nodes") or []),
            "edgeSampleCount": len(subgraph.get("edges") or []),
        },
        "summary": data.get("summary"),
        "validation": validation,
        "response": response,
    })

    ok = payload.get("success") is True and validation["allPass"]
    print_row({"api": api, "statusCode": result.get("statusCode"), "isJson": result.get("isJson"),
               "conclusion": f"正常 ({validation['passed']}/{validation['total']} 项通过)" if ok else f"异常 ({validation['passed']}/{validation['total']} 项通过)"})
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
