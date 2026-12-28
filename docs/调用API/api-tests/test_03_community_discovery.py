"""群体发现 API — POST /api/v1/governance/community-discovery（doc §6）

验证：种子节点 → k-hop 子图 → 群体发现 → 证据子图 + 社区列表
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
    "responseMode": "full",
    "includeRawSubgraph": True,
    "includeCommunityGraph": True,
}


def validate_response(payload: dict) -> dict:
    """Validate response structure matches system implementation."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["traceId"] = isinstance(payload.get("traceId"), str)
    checks["selectedMethod"] = isinstance(payload.get("selectedMethod"), str)

    # Seed nodes
    checks["seedNodes"] = isinstance(payload.get("seedNodes"), list) and len(payload.get("seedNodes", [])) > 0

    # Subgraph（证据子图）
    subgraph = payload.get("subgraph") or payload.get("connectedSubgraph") or {}
    subgraph_nodes = subgraph.get("nodes") if isinstance(subgraph.get("nodes"), list) else []
    subgraph_edges = subgraph.get("edges") if isinstance(subgraph.get("edges"), list) else []
    checks["subgraph"] = isinstance(subgraph, dict)
    checks["subgraph.nodes"] = len(subgraph_nodes) > 0
    checks["subgraph.edges"] = isinstance(subgraph_edges, list)

    # Connected subgraph
    connected = payload.get("connectedSubgraph") or {}
    checks["connectedSubgraph"] = isinstance(connected, dict)

    # Communities
    communities = payload.get("communities") if isinstance(payload.get("communities"), list) else []
    checks["communities"] = len(communities) > 0
    if communities:
        c0 = communities[0] if isinstance(communities[0], dict) else {}
        checks["communities[0].size"] = isinstance(c0.get("size"), (int, float)) and c0.get("size", 0) > 0
        checks["communities[0].members"] = isinstance(c0.get("members"), list)

    # Summary
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    checks["summary.communityCount"] = isinstance(summary.get("communityCount"), (int, float))
    checks["summary.nodeCount"] = isinstance(summary.get("nodeCount"), (int, float))

    # Entity community map
    entity_map = payload.get("entityCommunityMap") or payload.get("entity_community_map") or {}
    checks["entityCommunityMap"] = isinstance(entity_map, dict)

    # Visualization
    vis = payload.get("visualization") if isinstance(payload.get("visualization"), dict) else {}
    checks["visualization"] = isinstance(vis, dict)

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/v1/governance/community-discovery"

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

    # Extract summary stats for output
    communities = payload.get("communities") if isinstance(payload.get("communities"), list) else []
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    subgraph = payload.get("subgraph") or payload.get("connectedSubgraph") or {}

    save_result("03_community_discovery.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "elapsedMs": payload.get("elapsedMs"),
        "selectedMethod": payload.get("selectedMethod"),
        "fallbackReason": payload.get("fallbackReason"),
        "summary": {
            "seedNodeCount": summary.get("seedNodeCount"),
            "nodeCount": summary.get("nodeCount") or subgraph.get("nodeCount"),
            "edgeCount": summary.get("edgeCount") or subgraph.get("edgeCount"),
            "communityCount": summary.get("communityCount"),
            "seedCommunityId": summary.get("seedCommunityId"),
        },
        "communities": [
            {
                "communityId": c.get("communityId") or c.get("community_id") or c.get("id"),
                "size": c.get("size"),
                "density": c.get("density"),
                "internalEdges": c.get("internalEdges") or c.get("internal_edges"),
                "coreCount": len(c.get("coreNodes") or c.get("core_nodes") or []),
                "bridgeCount": len(c.get("bridgeNodes") or c.get("bridge_nodes") or []),
                "dominantLayer": c.get("dominantLayer") or c.get("dominant_layer"),
                "memberCount": len(c.get("members") or []),
            }
            for c in communities[:10] if isinstance(c, dict)
        ],
        "subgraphSummary": {
            "nodeCount": subgraph.get("nodeCount") or len(subgraph.get("nodes") or []),
            "edgeCount": subgraph.get("edgeCount") or len(subgraph.get("edges") or []),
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
