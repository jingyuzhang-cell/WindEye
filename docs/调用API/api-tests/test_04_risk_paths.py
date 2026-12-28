"""风险路径 API — POST /api/v1/governance/risk-paths（doc §7）

验证：种子节点 → 子图 → 风险传导路径 → 跨社区路径
"""
from __future__ import annotations

from api_test_common import (
    call_json,
    merge_request_body,
    parse_args,
    print_row,
    resolve_company_node,
    save_result,
)

DEFAULT_BASE_URL = "http://10.0.226.101:8001"
DEFAULT_COMPANY = "徐工集团工程机械股份有限公司"

DEFAULT_REQUEST: dict = {
    "maxHop": 2,
    "maxPathLength": 4,
    "riskPathLimit": 10,
    "minRiskScore": 0,
    "includeNodePath": True,
}


def validate_response(payload: dict) -> dict:
    """Validate response structure matches system implementation."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["traceId"] = isinstance(payload.get("traceId"), str)
    checks["elapsedMs"] = isinstance(payload.get("elapsedMs"), (int, float))

    # Seed nodes
    checks["seedNodes"] = isinstance(payload.get("seedNodes"), list)

    # Risk paths
    risk_paths = payload.get("riskPaths") if isinstance(payload.get("riskPaths"), list) else []
    checks["riskPaths"] = isinstance(payload.get("riskPaths"), list)
    checks["riskPaths.count"] = len(risk_paths) > 0
    if risk_paths:
        rp = risk_paths[0]
        checks["riskPaths[0].pathId"] = isinstance(rp.get("pathId"), str)
        checks["riskPaths[0].riskLevel"] = isinstance(rp.get("riskLevel"), str)
        checks["riskPaths[0].score"] = isinstance(rp.get("score"), (int, float))

    # Subgraph（证据子图）
    subgraph_nodes = payload.get("subgraphNodes") if isinstance(payload.get("subgraphNodes"), list) else []
    subgraph_edges = payload.get("subgraphEdges") if isinstance(payload.get("subgraphEdges"), list) else []
    checks["subgraphNodes"] = isinstance(payload.get("subgraphNodes"), list) and len(subgraph_nodes) > 0
    checks["subgraphEdges"] = isinstance(payload.get("subgraphEdges"), list) and len(subgraph_edges) > 0

    # Summary
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    checks["summary.riskPathCount"] = isinstance(summary.get("riskPathCount"), (int, float))
    checks["summary.nodeCount"] = isinstance(summary.get("nodeCount"), (int, float))

    # Risk transmission
    rt = payload.get("riskTransmission") if isinstance(payload.get("riskTransmission"), dict) else {}
    checks["riskTransmission"] = isinstance(rt, dict)

    # Community risk paths
    checks["communityRiskPaths"] = isinstance(payload.get("communityRiskPaths"), list)

    # Entity resolution
    checks["entityResolution"] = isinstance(payload.get("entityResolution"), dict)

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/v1/governance/risk-paths"

    resolved = resolve_company_node(base_url, company)
    seed_id = resolved.get("nodeId", "")

    body = merge_request_body(DEFAULT_REQUEST, request_overrides)
    if "seedIds" not in body and "seedNames" not in body:
        body["seedIds"] = [seed_id] if seed_id else []
        body["seedNames"] = []

    result = call_json(base_url, "POST", api, body)
    response = result.get("response")
    payload = response if isinstance(response, dict) else {}

    validation = validate_response(payload)

    risk_paths = payload.get("riskPaths") if isinstance(payload.get("riskPaths"), list) else []
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    subgraph_nodes = payload.get("subgraphNodes") if isinstance(payload.get("subgraphNodes"), list) else []
    subgraph_edges = payload.get("subgraphEdges") if isinstance(payload.get("subgraphEdges"), list) else []

    save_result("04_risk_paths.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "elapsedMs": payload.get("elapsedMs"),
        "summary": {
            "seedNodeCount": summary.get("seedNodeCount"),
            "nodeCount": summary.get("nodeCount"),
            "edgeCount": summary.get("edgeCount"),
            "candidatePathCount": summary.get("candidatePathCount"),
            "riskPathCount": summary.get("riskPathCount"),
            "highRiskCount": summary.get("highRiskCount"),
            "mediumRiskCount": summary.get("mediumRiskCount"),
            "lowRiskCount": summary.get("lowRiskCount"),
        },
        "riskPathCount": len(risk_paths),
        "riskPaths": [
            {
                "pathId": p.get("pathId"),
                "riskLevel": p.get("riskLevel"),
                "score": p.get("score"),
                "confidence": p.get("confidence"),
                "pathType": p.get("pathType"),
                "nodeCount": len(p.get("nodeIds") or []),
                "edgeCount": len(p.get("edgeIds") or []),
                "affectedEntityCount": len(p.get("affectedEntities") or []),
                "description": p.get("pathDescription"),
            }
            for p in risk_paths[:10] if isinstance(p, dict)
        ],
        "communityRiskPaths": [
            {
                "pathId": cp.get("pathId") or cp.get("path_id"),
                "communityPath": cp.get("communityPath") or cp.get("community_path"),
                "riskLevel": cp.get("riskLevel") or cp.get("risk_level"),
            }
            for cp in (payload.get("communityRiskPaths") or [])[:5] if isinstance(cp, dict)
        ],
        "subgraphSummary": {
            "nodeCount": len(subgraph_nodes),
            "edgeCount": len(subgraph_edges),
        },
        "riskTransmission": {
            "algorithm": (payload.get("riskTransmission") or {}).get("algorithm"),
            "roundCount": ((payload.get("riskTransmission") or {}).get("summary") or {}).get("roundCount"),
            "activatedEntityCount": ((payload.get("riskTransmission") or {}).get("summary") or {}).get("activatedEntityCount"),
        },
        "warnings": payload.get("warnings"),
        "validation": validation,
        "response": response,
    })

    ok = payload.get("success") is True and validation["allPass"]
    print_row({"api": api, "statusCode": result.get("statusCode"), "isJson": result.get("isJson"),
               "conclusion": f"正常 ({validation['passed']}/{validation['total']} 项通过)" if ok else f"异常 ({validation['passed']}/{validation['total']} 项通过)"})
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
