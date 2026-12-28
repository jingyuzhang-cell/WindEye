"""Anonymous partner-facing API adapters.

Only small, stable business contracts are exposed.  Existing internal graph
and governance handlers are reused directly, while Neo4j properties,
algorithm controls, and frontend-only fields are removed from responses.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.governance_routes import (
    PublicCommunityDiscoveryRequest,
    PublicComplianceReportRequest,
    PublicRiskPathsRequest,
    public_community_discovery,
    public_compliance_report,
    public_risk_paths,
)
from api.graph_routes import (
    ExpandRequest,
    SearchAllRequest,
    expand_node_post,
    search_all_layers_post,
)


router = APIRouter(prefix="/api/open/v1", tags=["open-api"])


class GraphSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=100)
    depth: int = Field(default=1, ge=0, le=3)
    limit: int = Field(default=500, ge=500, le=5000)


class GraphExpandRequest(BaseModel):
    depth: int = Field(default=2, ge=1, le=3)
    limit: int = Field(default=500, ge=500, le=5000)


class EntityRequest(BaseModel):
    entity: str = Field(..., min_length=1, max_length=500)


class CommunityRequest(EntityRequest):
    topK: int = Field(default=50, ge=50, le=500)


class RiskPathsRequest(EntityRequest):
    topK: int = Field(default=5, ge=1, le=20)


class GovernanceReportRequest(EntityRequest):
    format: Literal["docx"] = "docx"


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        result = value.model_dump()
        return result if isinstance(result, dict) else {}
    return {}


def _trace(payload: dict[str, Any], fallback: str) -> str:
    return str(payload.get("traceId") or fallback)


def _ok(data: Any, *, trace_id: str, message: str = "success") -> dict[str, Any]:
    return {
        "success": True,
        "code": "OK",
        "message": message,
        "traceId": trace_id,
        "data": data,
    }


def _error(code: str, message: str, *, trace_id: str, data: Any = None) -> dict[str, Any]:
    return {
        "success": False,
        "code": code,
        "message": message,
        "traceId": trace_id,
        "data": data,
    }


def _internal_failure(payload: dict[str, Any], *, fallback_trace: str) -> dict[str, Any] | None:
    if payload.get("success", True):
        return None
    code = str(payload.get("errorCode") or "ANALYSIS_FAILED")
    message = str(payload.get("message") or payload.get("error") or "查询失败")
    return _error(code, message, trace_id=_trace(payload, fallback_trace))


def _id_secret() -> bytes:
    return os.getenv("OPEN_API_ID_SALT", "windeye-open-v1").encode("utf-8")


def _external_id(raw_id: Any) -> str:
    """Create a stable, signed, opaque ID that can be used by graph/expand."""
    text = str(raw_id or "").strip()
    if not text:
        return ""
    encoded = base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")
    signature = hmac.new(_id_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()[:16]
    return f"ent-{encoded}.{signature}"


def _internal_id(external_id: str) -> str | None:
    token = str(external_id or "").strip()
    if not token.startswith("ent-") or "." not in token:
        return None
    encoded, signature = token[4:].rsplit(".", 1)
    expected = hmac.new(_id_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()[:16]
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        padding = "=" * (-len(encoded) % 4)
        return base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def _subject_inputs(entity: str) -> tuple[str, str]:
    internal_id = _internal_id(entity)
    if internal_id:
        return "", internal_id
    return entity.strip(), ""


def _node_name(node: dict[str, Any]) -> str:
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    for value in (
        node.get("name"),
        node.get("label"),
        props.get("name"),
        props.get("COMPANY_NM"),
        props.get("COMPANYNm"),
        props.get("PERSON_NM"),
        props.get("SECURITY_NM"),
        props.get("title"),
    ):
        if value:
            return str(value)
    return str(node.get("id") or "")


def _node_type(node: dict[str, Any]) -> str:
    explicit = str(node.get("type") or "").strip()
    if explicit and explicit.upper() != "UNKNOWN":
        return explicit.lower()
    labels = [str(item).upper() for item in node.get("labels", []) if item]
    for label in ("COMPANY", "PERSON", "PFUND", "SECURITY", "EVENT", "LAW", "REGULATION"):
        if label in labels:
            return {
                "PFUND": "fund",
                "LAW": "regulation",
                "REGULATION": "regulation",
            }.get(label, label.lower())
    return "unknown"


def _entity(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": _external_id(node.get("id")),
        "name": _node_name(node),
        "type": _node_type(node),
    }


def _subject_payload(subject: dict[str, Any], fallback_name: str = "") -> dict[str, Any]:
    return {
        "id": _external_id(subject.get("id")),
        "name": str(subject.get("name") or fallback_name),
        "type": str(subject.get("type") or "unknown").lower(),
    }


RELATION_NAMES = {
    "INVEST": "投资",
    "WORK": "任职",
    "GUARANTEE": "担保",
    "CONTROLLER": "控制",
    "CONTROL": "控制",
    "MANAGER": "管理",
    "TRUSTEE": "受托",
    "SUE": "诉讼",
    "JOINDER": "共同参与",
    "PARTICIPATE_IN": "参与",
    "MENTION": "提及",
    "TRIGGERS": "触发",
    "REFLECTS": "反映",
    "COMPLIES_WITH": "适用",
    "CAUSE": "因果",
    "BELONG": "归属",
    "TRANSACTION": "交易",
    "WARNING": "预警",
    "RELATED": "关联",
    "RELATED_TO": "关联",
    "ISSUE": "发行",
    "BRANCH": "分支机构",
    "CUSTOMER": "客户",
    "COOPERATE": "合作",
    "SERVE": "服务",
    "PUNISH": "处罚",
    "FRAUD": "欺诈",
    "EXECUTED": "执行",
    "SUPPLIER": "供应商",
    "REGULATE": "监管",
    "REGULATES": "监管",
    "CONSULTANT": "顾问",
    "EXECUTIVE": "高管",
    "LEGAL_PERSON": "法定代表人",
    "CONTAINS": "包含",
    "HAS_RESPONSIBLE_PARTY": "包含责任方",
    "HAS_REGULATOR": "包含监管机构",
    "BASED_ON": "依据",
    "FULFILLS": "履行",
    "EXECUTES": "执行",
    "SUBJECT_TO": "受限于",
    "IN_ACCORDANCE_WITH": "依照",
    "HOLDS_POSITION": "任职",
    "OCCURRED_AT": "发生于",
    "CONSTITUTES": "构成",
    "MAPS_TO_REGULATION": "映射法规",
}


def _relation_name(edge: dict[str, Any]) -> str:
    code = str(edge.get("type") or edge.get("label") or edge.get("relation") or "RELATED_TO")
    return RELATION_NAMES.get(code, code)


def _node_map(nodes: list[Any]) -> dict[str, dict[str, Any]]:
    return {
        str(node.get("id")): node
        for node in nodes
        if isinstance(node, dict) and node.get("id")
    }


def _relations(raw_edges: list[Any], nodes: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in raw_edges:
        if not isinstance(edge, dict):
            continue
        source_raw = str(edge.get("source") or "")
        target_raw = str(edge.get("target") or "")
        source_node = nodes.get(source_raw, {"id": source_raw})
        target_node = nodes.get(target_raw, {"id": target_raw})
        item = {
            "sourceId": _external_id(source_raw),
            "source": _node_name(source_node),
            "relation": _relation_name(edge),
            "targetId": _external_id(target_raw),
            "target": _node_name(target_node),
        }
        key = (item["sourceId"], item["relation"], item["targetId"])
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _search_internal(keyword: str, *, depth: int, node_limit: int) -> dict[str, Any]:
    return _as_dict(
        search_all_layers_post(
            SearchAllRequest(
                query=keyword.strip(),
                layer="all",
                depth=max(1, depth),
                limit=min(node_limit, 1000),
                nodeLimit=node_limit,
                edgeLimit=min(node_limit * 4, 10000),
                type="all",
                relationWhitelist=[],
                includeProperties=False,
                outputFormat="both",
                deduplicate=True,
                responseMode="full",
                traversalMode="bfs",
                prunePolicy="degree_aware",
            )
        )
    )


@router.post("/graph/search-all")
def graph_search_all(req: GraphSearchRequest):
    payload = _search_internal(req.query, depth=req.depth, node_limit=req.limit)
    failure = _internal_failure(payload, fallback_trace="trc-open-graph-search")
    if failure:
        return failure

    raw_matched = payload.get("matchedNodes") if isinstance(payload.get("matchedNodes"), list) else []
    raw_nodes = payload.get("nodes") if isinstance(payload.get("nodes"), list) else []
    raw_edges = payload.get("edges") if isinstance(payload.get("edges"), list) else []
    if req.depth == 0:
        raw_nodes = raw_matched
        raw_edges = []

    all_nodes = _node_map([*raw_matched, *raw_nodes])
    matched = [_entity(node) for node in raw_matched if isinstance(node, dict)]
    nodes = [_entity(node) for node in all_nodes.values()]
    relations = _relations(raw_edges, all_nodes)
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    return _ok(
        {
            "matchedNodes": matched,
            "nodes": nodes,
            "relations": relations,
            "summary": {
                "matchedCount": int(summary.get("matchedCount") or len(matched)),
                "nodeCount": len(nodes),
                "relationCount": len(relations),
            },
        },
        trace_id=_trace(payload, "trc-open-graph-search"),
    )


@router.post("/graph/expand/{node_id}")
def graph_expand(node_id: str, req: GraphExpandRequest):
    internal_node_id = _internal_id(node_id)
    if not internal_node_id:
        return _error("INVALID_NODE_ID", "无效的外部节点ID", trace_id="trc-open-graph-expand")

    payload = _as_dict(
        expand_node_post(
            internal_node_id,
            ExpandRequest(
                depth=req.depth,
                limit=min(req.limit, 1000),
                nodeLimit=req.limit,
                edgeLimit=min(req.limit * 4, 10000),
                relationWhitelist=[],
                layerWhitelist=[],
                includeCrossLayer=True,
                includeProperties=False,
                responseMode="full",
                traversalMode="bfs",
                prunePolicy="degree_aware",
            ),
        )
    )
    failure = _internal_failure(payload, fallback_trace="trc-open-graph-expand")
    if failure:
        return failure

    raw_nodes = payload.get("nodes") if isinstance(payload.get("nodes"), list) else []
    raw_edges = payload.get("edges") if isinstance(payload.get("edges"), list) else []
    nodes_by_id = _node_map(raw_nodes)
    center_raw = nodes_by_id.get(internal_node_id)
    if center_raw is None:
        center_value = payload.get("centerNode")
        center_raw = center_value if isinstance(center_value, dict) else {"id": internal_node_id}
        nodes_by_id.setdefault(internal_node_id, center_raw)
    neighbors = [_entity(node) for raw_id, node in nodes_by_id.items() if raw_id != internal_node_id]
    relations = _relations(raw_edges, nodes_by_id)
    internal_summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    truncated = bool(
        internal_summary.get("truncated")
        or len(nodes_by_id) >= req.limit
        or len(relations) >= min(req.limit * 4, 10000)
    )
    return _ok(
        {
            "centerNode": _entity(center_raw),
            "nodes": neighbors,
            "relations": relations,
            "summary": {
                "depth": req.depth,
                "nodeCount": len(nodes_by_id),
                "relationCount": len(relations),
                "truncated": truncated,
            },
        },
        trace_id=_trace(payload, "trc-open-graph-expand"),
    )


@router.post("/community")
def community(req: CommunityRequest):
    subject_name, subject_id = _subject_inputs(req.entity)
    payload = _as_dict(
        public_community_discovery(
            PublicCommunityDiscoveryRequest(
                subjectName=subject_name,
                subjectId=subject_id,
                depth=2,
                maxNodes=500,
                keyMemberLimit=req.topK,
                responseMode="full",
            )
        )
    )
    failure = _internal_failure(payload, fallback_trace="trc-open-community")
    if failure:
        return failure
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    raw_subject = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    raw = data.get("targetCommunity") if isinstance(data.get("targetCommunity"), dict) else {}
    raw_communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    members = data.get("keyMembers") if isinstance(data.get("keyMembers"), list) else []
    internal_summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    community_data = {
        "id": f"community-{raw.get('communityId')}" if raw.get("communityId") is not None else "",
        "name": str(raw.get("name") or f"{raw_subject.get('name') or req.entity}关联群体"),
        "size": int(raw.get("size") or 0),
        "riskLevel": str(raw.get("riskLevel") or "unknown"),
    }
    communities = []
    for item in raw_communities:
        if not isinstance(item, dict):
            continue
        community_id = item.get("communityId", item.get("community_id", item.get("id")))
        raw_members = item.get("members") if isinstance(item.get("members"), list) else []
        communities.append({
            "id": f"community-{community_id}" if community_id is not None else "",
            "name": str(item.get("name") or item.get("title") or f"社区 {community_id}"),
            "size": int(item.get("memberCount") or item.get("member_count") or item.get("size") or len(raw_members)),
            "riskLevel": str(item.get("riskLevel") or item.get("risk_level") or "unknown"),
        })
    key_members = [
        {
            "id": _external_id(item.get("id")),
            "name": str(item.get("name") or ""),
            "type": str(item.get("type") or "unknown").lower(),
            "role": str(item.get("role") or "member"),
        }
        for item in members
        if isinstance(item, dict)
    ][: req.topK]
    # Subgraph from internal community-discovery response
    subgraph_graph = data.get("graph") if isinstance(data.get("graph"), dict) else {}
    subgraph_nodes = subgraph_graph.get("nodes") if isinstance(subgraph_graph.get("nodes"), list) else []
    subgraph_edges = subgraph_graph.get("edges") if isinstance(subgraph_graph.get("edges"), list) else []
    subgraph = {
        "nodeCount": subgraph_graph.get("nodeCount") or len(subgraph_nodes),
        "edgeCount": subgraph_graph.get("edgeCount") or len(subgraph_edges),
        "nodes": [_entity(node) for node in subgraph_nodes if isinstance(node, dict)],
        "edges": _relations(subgraph_edges, _node_map(subgraph_nodes)),
    }

    return _ok(
        {
            "subject": _subject_payload(raw_subject, fallback_name=req.entity),
            "community": community_data,
            "communityCount": len(communities),
            "communities": communities,
            "keyMembers": key_members,
            "subgraph": subgraph,
            "summary": {
                "communityCount": len(communities),
                "memberCount": int(internal_summary.get("memberCount") or 0),
                "targetCommunitySize": community_data["size"],
            },
        },
        trace_id=_trace(payload, "trc-open-community"),
    )


def _risk_steps(path: dict[str, Any]) -> list[dict[str, str]]:
    nodes = path.get("nodes") if isinstance(path.get("nodes"), list) else []
    relations = path.get("relations") if isinstance(path.get("relations"), list) else []
    steps: list[dict[str, str]] = []
    for index, relation in enumerate(relations):
        if index + 1 >= len(nodes):
            break
        source = nodes[index] if isinstance(nodes[index], dict) else {}
        target = nodes[index + 1] if isinstance(nodes[index + 1], dict) else {}
        code = str(relation or "RELATED_TO")
        steps.append({
            "from": str(source.get("name") or source.get("id") or ""),
            "relation": RELATION_NAMES.get(code, code),
            "to": str(target.get("name") or target.get("id") or ""),
        })
    return steps


@router.post("/risk-paths")
def risk_paths(req: RiskPathsRequest):
    subject_name, subject_id = _subject_inputs(req.entity)
    payload = _as_dict(
        public_risk_paths(
            PublicRiskPathsRequest(
                subjectName=subject_name,
                subjectId=subject_id,
                depth=2,
                maxPaths=req.topK,
                minRiskLevel="low",
                responseMode="full",
            )
        )
    )
    failure = _internal_failure(payload, fallback_trace="trc-open-risk")
    if failure:
        return failure
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    raw_paths = data.get("paths") if isinstance(data.get("paths"), list) else []
    paths = []
    for path in raw_paths[: req.topK]:
        if not isinstance(path, dict):
            continue
        evidence = path.get("evidence") if isinstance(path.get("evidence"), list) else []
        paths.append({
            "id": str(path.get("pathId") or ""),
            "riskLevel": str(path.get("riskLevel") or "unknown"),
            "score": path.get("riskScore", 0),
            "description": str(path.get("description") or ""),
            "steps": _risk_steps(path),
            "evidenceCount": len(evidence),
        })
    raw_subject = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    # Subgraph from risk-paths internal response
    raw_subgraph = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    risk_subgraph_nodes = raw_subgraph.get("nodes") if isinstance(raw_subgraph.get("nodes"), list) else []
    risk_subgraph_edges = raw_subgraph.get("edges") if isinstance(raw_subgraph.get("edges"), list) else []
    risk_subgraph = {
        "nodeCount": len(risk_subgraph_nodes),
        "edgeCount": len(risk_subgraph_edges),
        "nodes": [_entity(node) for node in risk_subgraph_nodes if isinstance(node, dict)],
        "edges": _relations(risk_subgraph_edges, _node_map(risk_subgraph_nodes)),
    }

    return _ok(
        {
            "subject": _subject_payload(raw_subject, fallback_name=req.entity),
            "pathCount": len(paths),
            "paths": paths,
            "subgraph": risk_subgraph,
        },
        trace_id=_trace(payload, "trc-open-risk"),
    )


def _recommendation_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("description", "title", "action", "recommendation", "summary"):
            if item.get(key):
                return str(item[key])
    return ""


@router.post("/governance-report")
def governance_report(req: GovernanceReportRequest):
    subject_name, subject_id = _subject_inputs(req.entity)
    payload = _as_dict(
        public_compliance_report(
            PublicComplianceReportRequest(
                subjectName=subject_name,
                subjectId=subject_id,
                depth=2,
                maxPaths=10,
                includeDocx=True,
                responseMode="full",
            )
        )
    )
    failure = _internal_failure(payload, fallback_trace="trc-open-report")
    if failure:
        return failure
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    subject = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    assessment = data.get("riskAssessment") if isinstance(data.get("riskAssessment"), dict) else {}
    compliance_assess = data.get("complianceAssessment") if isinstance(data.get("complianceAssessment"), dict) else {}
    report = data.get("report") if isinstance(data.get("report"), dict) else {}
    download = report.get("download") if isinstance(report.get("download"), dict) else {}
    download_url = str(download.get("downloadUrl") or "")
    if not download_url:
        return _error(
            "REPORT_EXPORT_FAILED",
            "报告文件生成失败",
            trace_id=_trace(payload, "trc-open-report"),
        )

    # ── Subgraph ──
    report_subgraph_raw = data.get("subgraph") if isinstance(data.get("subgraph"), dict) else {}
    report_subgraph_nodes = report_subgraph_raw.get("nodes") if isinstance(report_subgraph_raw.get("nodes"), list) else []
    report_subgraph_edges = report_subgraph_raw.get("edges") if isinstance(report_subgraph_raw.get("edges"), list) else []
    report_subgraph = {
        "nodeCount": report_subgraph_raw.get("nodeCount") or len(report_subgraph_nodes),
        "edgeCount": report_subgraph_raw.get("edgeCount") or len(report_subgraph_edges),
        "nodes": [_entity(node) for node in report_subgraph_nodes if isinstance(node, dict)],
        "edges": _relations(report_subgraph_edges, _node_map(report_subgraph_nodes)),
    }

    # ── Communities ──
    raw_communities = data.get("communities") if isinstance(data.get("communities"), list) else []
    communities = []
    for item in raw_communities:
        if not isinstance(item, dict):
            continue
        cid = item.get("communityId", item.get("community_id", item.get("id")))
        raw_members = item.get("members") if isinstance(item.get("members"), list) else []
        communities.append({
            "id": f"community-{cid}" if cid is not None else "",
            "name": str(item.get("name") or item.get("title") or f"社区 {cid}"),
            "size": int(item.get("memberCount") or item.get("member_count") or item.get("size") or len(raw_members)),
            "riskLevel": str(item.get("riskLevel") or item.get("risk_level") or "unknown"),
        })

    # ── Risk paths ──
    raw_report_paths = data.get("riskPaths") if isinstance(data.get("riskPaths"), list) else []
    report_paths = []
    for path in raw_report_paths:
        if not isinstance(path, dict):
            continue
        evidence = path.get("evidence") if isinstance(path.get("evidence"), list) else []
        report_paths.append({
            "id": str(path.get("pathId") or ""),
            "riskLevel": str(path.get("riskLevel") or "unknown"),
            "score": path.get("riskScore", 0),
            "description": str(path.get("description") or ""),
            "steps": _risk_steps(path),
            "evidenceCount": len(evidence),
        })

    # ── Community risk paths (cross-community transmission) ──
    raw_community_paths = data.get("communityRiskPaths") if isinstance(data.get("communityRiskPaths"), list) else []
    community_paths = []
    for cp in raw_community_paths:
        if not isinstance(cp, dict):
            continue
        community_paths.append({
            "id": str(cp.get("pathId") or cp.get("path_id") or ""),
            "communityPath": cp.get("communityPath") or cp.get("community_path") or [],
            "riskLevel": str(cp.get("riskLevel") or cp.get("risk_level") or "unknown"),
            "description": str(cp.get("pathDescription") or cp.get("path_description") or ""),
        })

    # ── Report sections ──
    raw_sections = data.get("reportSections") if isinstance(data.get("reportSections"), list) else []
    sections = []
    for sec in raw_sections:
        if not isinstance(sec, dict):
            continue
        sections.append({
            "title": str(sec.get("title") or ""),
            "summary": str(sec.get("summary") or ""),
            "perspective": str(sec.get("perspective") or ""),
        })

    # ── Governance actions ──
    raw_actions = data.get("governanceActions") if isinstance(data.get("governanceActions"), list) else []
    governance_actions = []
    for act in raw_actions:
        if not isinstance(act, dict):
            continue
        governance_actions.append({
            "id": str(act.get("actionId") or act.get("id") or ""),
            "title": str(act.get("title") or ""),
            "description": str(act.get("description") or act.get("measure") or ""),
            "priority": str(act.get("priority") or "medium"),
            "owner": str(act.get("owner") or act.get("department") or ""),
            "target": str(act.get("target") or ""),
        })

    # ── Recommendations ──
    recommendations = [_recommendation_text(item) for item in raw_actions if _recommendation_text(item)]
    if not recommendations:
        findings = data.get("keyFindings") if isinstance(data.get("keyFindings"), list) else []
        recommendations = [str(item) for item in findings if item][:5]

    return _ok(
        {
            "reportId": str(report.get("reportId") or ""),
            "title": str(report.get("title") or f"{subject.get('name') or req.entity} 协同治理社区报告"),
            "generatedAt": str(report.get("generatedAt") or ""),
            "subject": str(subject.get("name") or req.entity),
            "riskLevel": str(assessment.get("riskLevel") or "unknown"),
            "totalScore": assessment.get("totalScore"),
            "executiveSummary": str(assessment.get("summary") or ""),
            "compliance": {
                "matchedRuleCount": int(compliance_assess.get("matchedRuleCount") or 0),
                "violationCount": int(compliance_assess.get("violationCount") or 0),
            },
            "keyFindings": data.get("keyFindings") if isinstance(data.get("keyFindings"), list) else [],
            "recommendations": recommendations,
            "governanceActions": governance_actions,
            "downloadUrl": download_url,
            "subgraph": report_subgraph,
            "communities": communities,
            "communityCount": len(communities),
            "riskPaths": report_paths,
            "riskPathCount": len(report_paths),
            "communityRiskPaths": community_paths,
            "reportSections": sections,
            "pipelineTrace": data.get("pipelineTrace") if isinstance(data.get("pipelineTrace"), dict) else {},
        },
        trace_id=_trace(payload, "trc-open-report"),
        message="报告生成成功",
    )
