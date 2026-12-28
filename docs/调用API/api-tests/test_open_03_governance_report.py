"""开放 API 治理报告 — POST /api/open/v1/governance-report

验证完整链路：公司名 → 子图 → 群体 → 风险路径 → 治理报告
（含报告章节 / 治理行动 / 合规评估 / 跨群体路径 / 管线追踪）
"""
from __future__ import annotations

import urllib.parse
import urllib.request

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
    "format": "docx",
}


def validate_response(payload: dict) -> dict:
    """Validate open API governance-report response structure."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["code"] = payload.get("code") == "OK"
    checks["traceId"] = isinstance(payload.get("traceId"), str)

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

    # Report identity
    checks["data.reportId"] = isinstance(data.get("reportId"), str) and len(data.get("reportId", "")) > 0
    checks["data.title"] = isinstance(data.get("title"), str) and len(data.get("title", "")) > 0
    checks["data.generatedAt"] = isinstance(data.get("generatedAt"), str)
    checks["data.subject"] = isinstance(data.get("subject"), str) and len(data.get("subject", "")) > 0
    checks["data.riskLevel"] = isinstance(data.get("riskLevel"), str)
    checks["data.totalScore"] = isinstance(data.get("totalScore"), (int, float))

    # Executive summary
    checks["data.executiveSummary"] = isinstance(data.get("executiveSummary"), str) and len(data.get("executiveSummary", "")) > 0

    # Compliance
    compliance = data.get("compliance") if isinstance(data.get("compliance"), dict) else {}
    checks["data.compliance"] = isinstance(compliance, dict)
    checks["data.compliance.matchedRuleCount"] = isinstance(compliance.get("matchedRuleCount"), (int, float))
    checks["data.compliance.violationCount"] = isinstance(compliance.get("violationCount"), (int, float))

    # Key findings & recommendations
    checks["data.keyFindings"] = isinstance(data.get("keyFindings"), list)
    checks["data.recommendations"] = isinstance(data.get("recommendations"), list)

    # Governance actions
    actions = data.get("governanceActions") if isinstance(data.get("governanceActions"), list) else []
    checks["data.governanceActions"] = isinstance(actions, list) and len(actions) > 0
    if actions:
        a0 = actions[0] if isinstance(actions[0], dict) else {}
        checks["data.governanceActions[0].title"] = isinstance(a0.get("title"), str)
        checks["data.governanceActions[0].priority"] = isinstance(a0.get("priority"), str)

    # Download URL
    checks["data.downloadUrl"] = isinstance(data.get("downloadUrl"), str) and len(data.get("downloadUrl", "")) > 0

    # Subgraph
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    checks["data.subgraph"] = isinstance(subgraph, dict)
    checks["data.subgraph.nodeCount"] = isinstance(subgraph.get("nodeCount"), (int, float)) and subgraph.get("nodeCount", 0) > 0
    subgraph_nodes = subgraph.get("nodes") if isinstance(subgraph.get("nodes"), list) else []
    subgraph_edges = subgraph.get("edges") if isinstance(subgraph.get("edges"), list) else []
    checks["data.subgraph.nodes"] = len(subgraph_nodes) > 0
    checks["data.subgraph.edges"] = isinstance(subgraph_edges, list)

    # Communities
    communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    checks["data.communities"] = isinstance(communities, list)
    checks["data.communityCount"] = isinstance(data.get("communityCount"), (int, float))

    # Risk paths
    risk_paths = data.get("riskPaths") if isinstance(data.get("riskPaths"), list) else []
    checks["data.riskPaths"] = isinstance(risk_paths, list)
    checks["data.riskPathCount"] = isinstance(data.get("riskPathCount"), (int, float))

    # Community risk paths
    community_risk_paths = data.get("communityRiskPaths") if isinstance(data.get("communityRiskPaths"), list) else []
    checks["data.communityRiskPaths"] = isinstance(community_risk_paths, list)

    # Report sections
    sections = data.get("reportSections") if isinstance(data.get("reportSections"), list) else []
    checks["data.reportSections"] = isinstance(sections, list)

    # Pipeline trace
    pt = data.get("pipelineTrace") if isinstance(data.get("pipelineTrace"), dict) else {}
    checks["data.pipelineTrace"] = isinstance(pt, dict)

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/open/v1/governance-report"

    body = dict(DEFAULT_REQUEST)
    if request_overrides:
        body.update(request_overrides)
    body["entity"] = company

    result = call_json(base_url, "POST", api, body, timeout=300)
    response = result.get("response")
    payload = response if isinstance(response, dict) else {}

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

    # Download DOCX
    download_url = str(data.get("downloadUrl") or "")
    downloaded = False
    filename = str(data.get("reportId") or "report") + ".docx"
    if download_url:
        url = urllib.parse.urljoin(base_url.rstrip("/") + "/", download_url.lstrip("/"))
        out_path = OUTPUT_DIR / ("open_" + filename)
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                out_path.write_bytes(resp.read())
            downloaded = True
        except Exception:
            pass

    validation = validate_response(payload)

    compliance = data.get("compliance") if isinstance(data.get("compliance"), dict) else {}
    subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    risk_paths = data.get("riskPaths") if isinstance(data.get("riskPaths"), list) else []

    save_result("open_03_governance_report.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "code": payload.get("code"),
        "message": payload.get("message"),
        "traceId": payload.get("traceId"),
        "reportId": data.get("reportId"),
        "title": data.get("title"),
        "generatedAt": data.get("generatedAt"),
        "subject": data.get("subject"),
        "riskLevel": data.get("riskLevel"),
        "totalScore": data.get("totalScore"),
        "executiveSummary": data.get("executiveSummary"),
        "compliance": compliance,
        "keyFindings": data.get("keyFindings"),
        "recommendations": data.get("recommendations"),
        "governanceActions": [
            {"title": a.get("title"), "priority": a.get("priority"), "owner": a.get("owner")}
            for a in (data.get("governanceActions") or [])[:10] if isinstance(a, dict)
        ],
        "download": {
            "url": download_url,
            "downloaded": downloaded,
            "outputFile": str(OUTPUT_DIR / ("open_" + filename)) if downloaded else None,
        },
        "subgraph": {
            "nodeCount": subgraph.get("nodeCount"),
            "edgeCount": subgraph.get("edgeCount"),
        },
        "communityCount": data.get("communityCount"),
        "communitySample": [
            {"id": c.get("id"), "name": c.get("name"), "size": c.get("size"), "riskLevel": c.get("riskLevel")}
            for c in communities[:5] if isinstance(c, dict)
        ],
        "riskPathCount": data.get("riskPathCount"),
        "riskPathSample": [
            {"id": rp.get("id"), "riskLevel": rp.get("riskLevel"), "score": rp.get("score")}
            for rp in risk_paths[:5] if isinstance(rp, dict)
        ],
        "communityRiskPaths": data.get("communityRiskPaths"),
        "reportSections": [
            {"title": s.get("title"), "perspective": s.get("perspective")}
            for s in (data.get("reportSections") or [])[:10] if isinstance(s, dict)
        ],
        "pipelineTrace": data.get("pipelineTrace"),
        "validation": validation,
        "response": response,
    })

    ok = payload.get("success") is True and validation["allPass"] and downloaded
    print_row({"api": api, "statusCode": result.get("statusCode"), "isJson": result.get("isJson"),
               "conclusion": f"正常 ({validation['passed']}/{validation['total']} 项通过, 下载: {'成功' if downloaded else '失败'})" if ok else f"异常 ({validation['passed']}/{validation['total']} 项通过, 下载: {'成功' if downloaded else '失败'})"})
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
