"""开放 API 风险路径 — POST /api/open/v1/risk-paths

验证：公司名 → 子图 → 风险路径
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
    "topK": 5,
}


def validate_response(payload: dict) -> dict:
    """Validate open API risk-paths response structure."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["code"] = payload.get("code") == "OK"
    checks["traceId"] = isinstance(payload.get("traceId"), str)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

    # Subject
    subject = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    checks["data.subject"] = isinstance(subject, dict)
    checks["data.subject.name"] = isinstance(subject.get("name"), str) and len(subject.get("name", "")) > 0

    # Paths
    paths = data.get("paths") if isinstance(data.get("paths"), list) else []
    checks["data.pathCount"] = isinstance(data.get("pathCount"), (int, float))
    checks["data.paths"] = isinstance(paths, list)
    if paths:
        p0 = paths[0] if isinstance(paths[0], dict) else {}
        checks["data.paths[0].id"] = isinstance(p0.get("id"), str)
        checks["data.paths[0].riskLevel"] = isinstance(p0.get("riskLevel"), str)
        checks["data.paths[0].score"] = isinstance(p0.get("score"), (int, float))
        checks["data.paths[0].steps"] = isinstance(p0.get("steps"), list)

    # Subgraph
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    checks["data.subgraph"] = isinstance(subgraph, dict)
    checks["data.subgraph.nodeCount"] = isinstance(subgraph.get("nodeCount"), (int, float)) and subgraph.get("nodeCount", 0) > 0
    subgraph_nodes = subgraph.get("nodes") if isinstance(subgraph.get("nodes"), list) else []
    subgraph_edges = subgraph.get("edges") if isinstance(subgraph.get("edges"), list) else []
    checks["data.subgraph.nodes"] = len(subgraph_nodes) > 0
    checks["data.subgraph.edges"] = isinstance(subgraph_edges, list)

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/open/v1/risk-paths"

    body = dict(DEFAULT_REQUEST)
    if request_overrides:
        body.update(request_overrides)
    body["entity"] = company

    result = call_json(base_url, "POST", api, body, timeout=120)
    response = result.get("response")
    payload = response if isinstance(response, dict) else {}

    validation = validate_response(payload)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    paths = data.get("paths") if isinstance(data.get("paths"), list) else []
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}

    save_result("open_02_risk_paths.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "code": payload.get("code"),
        "message": payload.get("message"),
        "traceId": payload.get("traceId"),
        "subject": data.get("subject"),
        "pathCount": data.get("pathCount"),
        "paths": [
            {
                "id": p.get("id"),
                "riskLevel": p.get("riskLevel"),
                "score": p.get("score"),
                "description": p.get("description"),
                "stepCount": len(p.get("steps") or []),
                "evidenceCount": p.get("evidenceCount"),
            }
            for p in paths[:10] if isinstance(p, dict)
        ],
        "subgraph": {
            "nodeCount": subgraph.get("nodeCount"),
            "edgeCount": subgraph.get("edgeCount"),
            "nodeSampleCount": len(subgraph.get("nodes") or []),
            "edgeSampleCount": len(subgraph.get("edges") or []),
        },
        "validation": validation,
        "response": response,
    })

    ok = payload.get("success") is True and validation["allPass"]
    print_row({"api": api, "statusCode": result.get("statusCode"), "isJson": result.get("isJson"),
               "conclusion": f"正常 ({validation['passed']}/{validation['total']} 项通过)" if ok else f"异常 ({validation['passed']}/{validation['total']} 项通过)"})
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
