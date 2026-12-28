"""治理报告 API — POST /api/v1/governance/compliance-report（doc §8）

验证完整链路：种子节点 → 子图 → 群体 → 风险路径 → 治理报告
内部自动编排 community-discovery → risk-paths → compliance-report
"""
from __future__ import annotations

import urllib.parse
import urllib.request
from api_test_common import (
    OUTPUT_DIR,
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
    "exportFormats": ["docx"],
    "responseMode": "full",
    "includeRawSubgraph": True,
    "includeCommunityGraph": True,
}


def validate_response(payload: dict) -> dict:
    """Validate complete governance report response structure."""
    checks = {}

    # Top-level
    checks["success"] = payload.get("success") is True
    checks["traceId"] = isinstance(payload.get("traceId"), str)
    checks["reportId"] = isinstance(payload.get("reportId"), str)
    checks["subject"] = isinstance(payload.get("subject"), str) and len(payload.get("subject", "")) > 0
    checks["generatedAt"] = isinstance(payload.get("generatedAt"), str)
    checks["elapsedMs"] = isinstance(payload.get("elapsedMs"), (int, float))

    # Report
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    checks["report.title"] = isinstance(report.get("title"), str)
    checks["report.executiveSummary"] = isinstance(report.get("executiveSummary"), str)
    checks["report.sections"] = isinstance(report.get("reportSections"), list) and len(report.get("reportSections", [])) > 0
    checks["report.recommendations"] = isinstance(report.get("recommendations"), list)

    # Compliance
    compliance = payload.get("compliance") if isinstance(payload.get("compliance"), dict) else {}
    checks["compliance.riskLevel"] = isinstance(compliance.get("riskLevel"), str)
    checks["compliance.status"] = isinstance(compliance.get("status"), str)
    checks["compliance.matchedRules"] = isinstance(compliance.get("matchedRules"), list)
    checks["compliance.violations"] = isinstance(compliance.get("violations"), list)

    # Compliance indicators
    indicators = payload.get("complianceIndicators") if isinstance(payload.get("complianceIndicators"), dict) else {}
    checks["complianceIndicators"] = isinstance(indicators, dict)

    # Governance
    governance = payload.get("governance") if isinstance(payload.get("governance"), dict) else {}
    checks["governance.actions"] = isinstance(governance.get("actions"), list) and len(governance.get("actions", [])) > 0
    checks["governance.timeline"] = isinstance(governance.get("timeline"), list)
    checks["governance.priority"] = isinstance(governance.get("priority"), str)

    # View model
    vm = payload.get("viewModel") if isinstance(payload.get("viewModel"), dict) else {}
    checks["viewModel"] = isinstance(vm, dict)

    # Community result（上游群体发现结果）
    cr = payload.get("communityResult") if isinstance(payload.get("communityResult"), dict) else {}
    community_subgraph = cr.get("subgraph") if isinstance(cr.get("subgraph"), dict) else {}
    communities = cr.get("communities") if isinstance(cr.get("communities"), list) else []
    checks["communityResult"] = isinstance(cr, dict)
    checks["communityResult.subgraph"] = isinstance(community_subgraph, dict)
    checks["communityResult.communities"] = len(communities) > 0

    # Risk result（上游风险路径结果）
    rr = payload.get("riskResult") if isinstance(payload.get("riskResult"), dict) else {}
    risk_paths = rr.get("riskPaths") if isinstance(rr.get("riskPaths"), list) else []
    checks["riskResult"] = isinstance(rr, dict)
    checks["riskResult.riskPaths"] = len(risk_paths) > 0

    # Pipeline trace
    pt = payload.get("pipelineTrace") if isinstance(payload.get("pipelineTrace"), dict) else {}
    checks["pipelineTrace"] = isinstance(pt, dict)

    # Entity resolution
    er = payload.get("entityResolution") if isinstance(payload.get("entityResolution"), dict) else {}
    checks["entityResolution"] = isinstance(er, dict)

    # Export files
    export_files = payload.get("exportFiles") if isinstance(payload.get("exportFiles"), dict) else {}
    docx = export_files.get("docx") if isinstance(export_files.get("docx"), dict) else {}
    checks["exportFiles.docx.downloadUrl"] = isinstance(docx.get("downloadUrl"), str)

    all_pass = all(checks.values())
    return {
        "allPass": all_pass,
        "passed": sum(1 for v in checks.values() if v),
        "total": len(checks),
        "checks": {k: ("通过" if v else "失败") for k, v in checks.items()},
    }


def main() -> int:
    base_url, company, request_overrides = parse_args(DEFAULT_BASE_URL, DEFAULT_COMPANY)
    api = "/api/v1/governance/compliance-report"

    resolved = resolve_company_node(base_url, company)
    seed_name = resolved.get("nodeName") or company
    seed_id = resolved.get("nodeId", "")

    body = merge_request_body(DEFAULT_REQUEST, request_overrides)
    if "seedIds" not in body and "seedNames" not in body:
        body["seedIds"] = [seed_id] if seed_id else []
        body["seedNames"] = []
    if "focusEntities" not in body:
        body["focusEntities"] = [seed_name]

    result = call_json(base_url, "POST", api, body, timeout=300)
    response = result.get("response")
    payload = response if isinstance(response, dict) else {}

    # Download .docx
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    export_files = payload.get("exportFiles") if isinstance(payload.get("exportFiles"), dict) else {}
    docx = export_files.get("docx") if isinstance(export_files.get("docx"), dict) else {}
    download_url = str(docx.get("downloadUrl") or "")
    filename = str(docx.get("fileName") or report.get("reportId") or "report") + ".docx"

    downloaded = False
    if download_url:
        url = urllib.parse.urljoin(base_url.rstrip("/") + "/", download_url.lstrip("/"))
        out_path = OUTPUT_DIR / filename
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                out_path.write_bytes(resp.read())
            downloaded = True
        except Exception:
            pass

    validation = validate_response(payload)

    # Extract structured summary
    governance = payload.get("governance") if isinstance(payload.get("governance"), dict) else {}
    compliance = payload.get("compliance") if isinstance(payload.get("compliance"), dict) else {}
    cr = payload.get("communityResult") if isinstance(payload.get("communityResult"), dict) else {}
    rr = payload.get("riskResult") if isinstance(payload.get("riskResult"), dict) else {}
    indicators = payload.get("complianceIndicators") if isinstance(payload.get("complianceIndicators"), dict) else {}

    save_result("05_compliance_report.json", {
        "api": api,
        "statusCode": result.get("statusCode"),
        "success": payload.get("success"),
        "reportId": payload.get("reportId"),
        "subject": payload.get("subject"),
        "generatedAt": payload.get("generatedAt"),
        "elapsedMs": payload.get("elapsedMs"),
        "report": {
            "title": report.get("title"),
            "executiveSummary": report.get("executiveSummary"),
            "sectionCount": len(report.get("reportSections") or []),
            "sections": [
                {"title": s.get("title"), "perspective": s.get("perspective")}
                for s in (report.get("reportSections") or [])[:10] if isinstance(s, dict)
            ],
            "recommendationCount": len(report.get("recommendations") or []),
            "recommendations": (report.get("recommendations") or [])[:10],
        },
        "compliance": {
            "status": compliance.get("status"),
            "riskLevel": compliance.get("riskLevel"),
            "score": compliance.get("score"),
            "matchedRuleCount": len(compliance.get("matchedRules") or []),
            "violationCount": len(compliance.get("violations") or []),
        },
        "governance": {
            "priority": governance.get("priority"),
            "actionCount": len(governance.get("actions") or []),
            "actions": [
                {"title": a.get("title"), "priority": a.get("priority"), "owner": a.get("owner") or a.get("department")}
                for a in (governance.get("actions") or [])[:10] if isinstance(a, dict)
            ],
            "timelineCount": len(governance.get("timeline") or []),
        },
        "upstream": {
            "community": {
                "communityCount": len(cr.get("communities") or []),
                "subgraphNodeCount": (cr.get("subgraph") or {}).get("nodeCount") or 0,
                "subgraphEdgeCount": (cr.get("subgraph") or {}).get("edgeCount") or 0,
            },
            "riskPaths": {
                "pathCount": len(rr.get("riskPaths") or []),
            },
        },
        "indicators": {
            "totalScore": indicators.get("totalScore"),
            "riskLevel": indicators.get("riskLevel"),
        },
        "download": {
            "url": download_url,
            "downloaded": downloaded,
            "outputFile": str(OUTPUT_DIR / filename) if downloaded else None,
        },
        "pipelineTrace": payload.get("pipelineTrace"),
        "validation": validation,
        "response": response,
    })

    ok = payload.get("success") is True and validation["allPass"] and downloaded
    conclusion = f"正常 ({validation['passed']}/{validation['total']} 项通过)" if ok else f"异常 ({validation['passed']}/{validation['total']} 项通过, 下载: {'成功' if downloaded else '失败'})"
    print_row({"api": api, "statusCode": result.get("statusCode"), "isJson": result.get("isJson"), "conclusion": conclusion})
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
