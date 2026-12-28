from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator

from dra_ma.governance.context import GovernanceContext
from dra_ma.governance.events import EventPublisher
from dra_ma.governance.modules.base import GovernanceModule

logger = logging.getLogger(__name__)


def _node_has_name(node: dict) -> bool:
    """检查图谱节点是否有可显示的名称（非纯 ID），覆盖四层节点常见属性名。"""
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    # 顶层字段（兼容某些序列化方式直接将属性提升到顶层）
    name = (
        node.get("name") or props.get("name")
        or node.get("title") or props.get("title")
        or node.get("COMPANY_NM") or props.get("COMPANY_NM")
        or node.get("PERSON_NM") or props.get("PERSON_NM")
        or node.get("zh_name") or props.get("zh_name")
        or node.get("label") or props.get("label")
        or node.get("type") or props.get("type")
    )
    if name and str(name).strip():
        return True
    # properties 中遍历所有常见四层名称字段（覆盖 Event / Feature / Regulation）
    for key in (
        "name", "title", "COMPANY_NM", "PERSON_NM", "zh_name", "label",
        "EVENT_NM", "EVENT_NAME", "event_title", "event_name",
        "feature_name", "RISKFACTOR", "RiskFactor",
        "LAW_NM", "LAW_NAME", "law_name", "doc_title", "regulation_title",
        "REGULATION_NM", "ACTION_NM", "PUNISHMENT_NM",
        "SECURITY_NM", "FUND_NM", "FUND_NAME",
        "ABBR_NAME", "SHORT_NAME", "FULL_NAME",
        "abbr", "ALIAS", "alias",
    ):
        v = props.get(key)
        if v and str(v).strip():
            return True
    return False


@dataclass
class _EvidenceSubgraph:
    """Lightweight evidence subgraph object."""
    nodes: list[dict] = field(default_factory=list)
    edges: list[dict] = field(default_factory=list)
    evidence_paths: list[dict] = field(default_factory=list)
    cypher_records: list[dict] = field(default_factory=list)
    verified_claims: list[dict] = field(default_factory=list)
    insufficient_entities: bool = False
    insufficient_reason: str = ""
    confidence: float = 0.0
    stats: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)


class EvidenceModule(GovernanceModule):
    name = "subgraph"
    depends_on = ["entity_resolution"]
    output_events = ["stage", "subgraph"]

    async def run(
        self,
        ctx: GovernanceContext,
        services: Any,
        publisher: EventPublisher,
    ) -> AsyncGenerator[str, None]:
        yield publisher.emit(
            "subgraph",
            "stage",
            "running",
            {"stage_name": "图谱推理", "agent_action": "search-all 检索证据子图..."},
        )

        ctx.subgraph = await self._retrieve_via_search_all(ctx)

        if ctx.subgraph.insufficient_entities:
            if ctx.intent_type == "risk_analysis" and ctx.file_content:
                ctx.file_context = ctx.file_context or await services._extract_file_context(ctx.file_content)
                ctx.subgraph = services._build_file_context_subgraph(ctx.file_context)
                ctx.report = services._build_file_context_report(
                    query=ctx.query,
                    file_context=ctx.file_context,
                    subgraph=ctx.subgraph,
                    resolved_entities=ctx.resolved_entities,
                    unresolved_entities=ctx.unresolved_entities,
                )
                for line in self._emit_file_report(ctx, publisher, status="warning"):
                    yield line
                return

            if ctx.intent_type == "risk_analysis":
                # Always emit the subgraph SSE event — even when evidence is
                # insufficient, the frontend needs the available nodes/edges so
                # the evidence graph panel can show what data exists (e.g. the
                # confirmed center node with its direct neighbours).
                ctx.relation_types = sorted(set(
                    str(e.get("relation") or e.get("type") or e.get("label") or "?")
                    for e in ctx.subgraph.edges
                ))
                yield publisher.emit(
                    "subgraph",
                    "subgraph",
                    "warning",
                    {
                        "nodes": ctx.subgraph.nodes,
                        "edges": ctx.subgraph.edges,
                        "node_count": len(ctx.subgraph.nodes),
                        "edge_count": len(ctx.subgraph.edges),
                        "relation_types": ctx.relation_types,
                        "confidence": ctx.subgraph.confidence,
                        "insufficient_reason": ctx.subgraph.insufficient_reason,
                    },
                )
                ctx.report = self._build_insufficient_risk_report(ctx, services)
                for line in self._emit_insufficient_report(ctx, publisher):
                    yield line
                return

            # Emit the available subgraph data before the warning / done events
            # so the frontend evidence graph panel can still show what exists.
            ctx.relation_types = sorted(set(
                str(e.get("relation") or e.get("type") or e.get("label") or "?")
                for e in ctx.subgraph.edges
            ))
            yield publisher.emit(
                "subgraph",
                "subgraph",
                "warning",
                {
                    "nodes": ctx.subgraph.nodes,
                    "edges": ctx.subgraph.edges,
                    "node_count": len(ctx.subgraph.nodes),
                    "edge_count": len(ctx.subgraph.edges),
                    "relation_types": ctx.relation_types,
                    "confidence": ctx.subgraph.confidence,
                    "insufficient_reason": ctx.subgraph.insufficient_reason,
                },
            )
            yield publisher.emit(
                "subgraph",
                "stage",
                "warning",
                {"stage_name": "图谱推理", "agent_action": "未检索到足够实体，证据不足"},
            )
            yield publisher.emit(
                "done",
                "done",
                "success",
                {"level": "insufficient_evidence", "message": "未检索到足够关系证据，无法形成稳定风险评级"},
            )
            return

        ctx.relation_types = sorted(set(
            str(e.get("relation") or e.get("type") or e.get("label") or "?")
            for e in ctx.subgraph.edges
        ))
        logger.warning(
            "[GovernanceEvidence] nodes=%s edges=%s relation_types=%s",
            len(ctx.subgraph.nodes), len(ctx.subgraph.edges),
            json.dumps(ctx.relation_types, ensure_ascii=False),
        )
        yield publisher.emit(
            "subgraph",
            "subgraph",
            "success",
            {
                "nodes": ctx.subgraph.nodes,
                "edges": ctx.subgraph.edges,
                "node_count": len(ctx.subgraph.nodes),
                "edge_count": len(ctx.subgraph.edges),
                "relation_types": ctx.relation_types,
                "confidence": ctx.subgraph.confidence,
                "stats": ctx.subgraph.stats,
                "meta": ctx.subgraph.meta,
            },
        )

    async def _retrieve_via_search_all(
        self,
        ctx: GovernanceContext,
    ) -> _EvidenceSubgraph:
        """Retrieve evidence subgraph aligned with POST /api/v1/graph/search-all.

        Phase 0 — Center discovery（已确认 ID → FullText → Exact → CONTAINS → Evidence Content）
        Phase 1 — Center evidence preload（expand_subgraph Phase 0）
        Phase 2 — Subject Network BFS（subject_node_limit 仅约束主体层）
        Phase 3 — All-Subject Evidence Closure（expand_subgraph 内：所有入选主体补齐事件/特征/法规）
        Phase 4 — Closure edge query（闭包关系）
        Phase 5 — Full stats（基于完整证据子图）
        """
        t0 = time.time()
        from core.database import Neo4jClient
        from api.graph_routes import (
            DEFAULT_HIGH_DEGREE_LABELS,
            EVIDENCE_LABELS,
            LAYER_LABEL_MAP,
            SEARCH_CONTENT_PROPERTIES,
            SEARCH_NAME_PROPERTIES,
            _fulltext_search_centers,
            _keyword_variants,
            expand_subgraph,
        )

        # Resolved node IDs are authoritative.  Name search is only a fallback
        # for older callers that did not provide confirmed graph identities.
        seed_names = [
            r.canonical_name
            for r in ctx.resolved_entities
            if getattr(r, "canonical_name", None)
        ]
        confirmed_center_ids = list(dict.fromkeys(
            str(getattr(r, "kg_node_id", "") or "").strip()
            for r in ctx.resolved_entities
            if str(getattr(r, "kg_node_id", "") or "").strip()
        ))
        keyword = seed_names[0] if seed_names else ctx.query
        if not confirmed_center_ids and not keyword.strip():
            logger.warning("[Evidence] empty keyword; insufficient entities")
            return _EvidenceSubgraph(
                insufficient_entities=True,
                insufficient_reason="主体未确认",
            )

        depth = 5
        node_limit = 1000
        edge_limit = max(node_limit * 10, 10000)
        center_limit = min(node_limit, 50)

        # -- Phase 1: keyword-based center discovery (mirrors search-all) --
        db = Neo4jClient.from_env()
        params: dict = {
            "keyword": keyword,
            "keywords": _keyword_variants(keyword),
            "center_limit": center_limit,
        }

        matched_nodes_map: dict[str, dict] = {}
        center_records: list = []

        if confirmed_center_ids:
            confirmed_query = """
            UNWIND $center_ids AS nid
            MATCH (center)
            WHERE elementId(center) = nid
            RETURN center, 0 AS match_rank
            """
            try:
                center_records, _ = db.execute_read_with_summary(
                    confirmed_query,
                    {"center_ids": confirmed_center_ids},
                    timeout_seconds=10.0,
                )
                logger.info(
                    "[Evidence] confirmed center lookup: requested=%d matched=%d",
                    len(confirmed_center_ids),
                    len(center_records),
                )
            except Exception:
                logger.exception("[Evidence] confirmed center lookup failed")

        # 1a) Primary: fulltext index search
        if not center_records:
            try:
                center_records = _fulltext_search_centers(keyword, center_limit, None)
            except Exception:
                logger.warning("[Evidence] fulltext search failed, falling back")

        # 1b) Supplementary: exact match via B-tree indexed properties
        exact_conditions = " OR ".join(
            f"coalesce(center.{prop}, '') = $keyword"
            for prop in SEARCH_NAME_PROPERTIES
        )
        center_exact_query = f"""
        MATCH (center)
        WHERE ({exact_conditions})
        WITH DISTINCT center LIMIT $center_limit
        RETURN center, 0 AS match_rank
        """
        if not confirmed_center_ids:
            try:
                exact_records, _ = db.execute_read_with_summary(
                    center_exact_query, params, timeout_seconds=10.0,
                )
                seen = {r.get("center").element_id for r in center_records if r.get("center")}
                for row in exact_records:
                    c = row.get("center")
                    if c is not None and c.element_id not in seen:
                        seen.add(c.element_id)
                        center_records.append({"center": c, "match_rank": 0})
            except Exception:
                logger.warning("[Evidence] exact-match query failed")

        # 1c) Fallback: CONTAINS scan
        if not center_records:
            conditions = " OR ".join(
                f"coalesce(center.{prop}, '') CONTAINS $keyword"
                for prop in SEARCH_NAME_PROPERTIES
            )
            fallback_query = f"""
            MATCH (center)
            WHERE ({conditions})
            WITH DISTINCT center,
                 CASE WHEN center.name = $keyword OR center.title = $keyword
                      OR center.COMPANY_NM = $keyword OR center.PERSON_NM = $keyword
                      THEN 0 ELSE 1
                 END AS match_rank
            ORDER BY match_rank LIMIT $center_limit
            RETURN center, match_rank
            """
            try:
                fb_records, _ = db.execute_read_with_summary(
                    fallback_query, params, timeout_seconds=30.0,
                )
                center_records = list(fb_records)
            except Exception:
                logger.exception("[Evidence] CONTAINS fallback failed")

        # 1d) Supplementary: evidence-layer content search (align with search-all)
        # A subject-name hit must not suppress Event/Feature/Regulation records
        # whose content mentions the same entity.  This allows disconnected-but-
        # explicit evidence records to enter the closure traversal.
        #
        # In addition to the standard _keyword_variants (which may be too
        # specific, e.g. "徐工集团工程机械"), aggressively strip all known
        # company suffixes so short mentions like "徐工" are captured.
        _COMPANY_SUFFIXES = (
            "股份有限公司", "有限责任公司", "集团有限公司", "有限公司",
            "股份公司", "集团公司", "控股集团", "集团",
            "工程机械", "机械", "科技", "技术", "投资", "控股",
            "发展", "实业", "产业", "国际",
        )
        content_keywords = list(_keyword_variants(keyword))
        stripped = keyword
        while True:
            prev = stripped
            for suffix in _COMPANY_SUFFIXES:
                if stripped.endswith(suffix):
                    stripped = stripped[:-len(suffix)]
                    break
            if stripped == prev or len(stripped) < 2:
                break
        if stripped not in content_keywords and len(stripped) >= 2:
            content_keywords.append(stripped)
        # Also add the first 2-4 characters as a short alias
        short = keyword[:2] if len(keyword) >= 2 else keyword
        if short not in content_keywords and len(short) >= 2:
            content_keywords.append(short)
        if len(keyword) >= 3:
            short3 = keyword[:3]
            if short3 not in content_keywords:
                content_keywords.append(short3)
        if len(keyword) >= 4:
            short4 = keyword[:4]
            if short4 not in content_keywords:
                content_keywords.append(short4)
        if len(content_keywords) > 1:
            logger.warning(
                "[Evidence] content search keywords: %s",
                json.dumps(content_keywords, ensure_ascii=False),
            )
        supplemental_conditions = " OR ".join(
            f"any(term IN $content_keywords WHERE coalesce(center.{prop}, '') CONTAINS term)"
            for prop in SEARCH_CONTENT_PROPERTIES
        )
        supplemental_params = dict(params)
        supplemental_params["evidenceLabels"] = EVIDENCE_LABELS
        supplemental_params["content_keywords"] = content_keywords
        supplemental_query = f"""
        MATCH (center)
        WHERE any(label IN labels(center) WHERE label IN $evidenceLabels)
          AND ({supplemental_conditions})
        WITH DISTINCT center LIMIT $center_limit
        RETURN center, 2 AS match_rank
        """
        try:
            supplemental_records, _ = db.execute_read_with_summary(
                supplemental_query,
                supplemental_params,
                timeout_seconds=30.0,
            )
            seen_center_ids = {
                r.get("center").element_id
                for r in center_records
                if r.get("center") is not None
            }
            added = 0
            for row in supplemental_records:
                center = row.get("center")
                if center is not None and center.element_id not in seen_center_ids:
                    seen_center_ids.add(center.element_id)
                    center_records.append(row)
                    added += 1
            if added > 0:
                logger.warning(
                    "[Evidence] supplemental content search added %d Event/Feature/Regulation centers",
                    added,
                )
        except Exception:
            logger.warning("[Evidence] supplemental content search failed, continuing")

        for record in center_records:
            center_obj = record.get("center")
            if center_obj is None:
                continue
            cid = center_obj.element_id
            matched_nodes_map[cid] = Neo4jClient.serialize_node(center_obj)
            if len(matched_nodes_map) >= center_limit:
                break

        if not matched_nodes_map:
            logger.warning(
                "[Evidence] keyword search returned no center nodes for '%s'",
                keyword[:80],
            )
            return _EvidenceSubgraph(
                insufficient_entities=True,
                insufficient_reason="已确认主体在图谱中不存在",
            )

        center_ids = list(matched_nodes_map.keys())
        logger.info(
            "[Evidence] keyword center discovery: keyword=%s matched=%d",
            keyword[:80], len(center_ids),
        )

        # evidence_first 模式不做关系类型过滤，确保四层事理图谱完整
        relation_whitelist: list[str] | None = ["*"]

        pruning_config = {
            "policy": "degree_aware",
            "maxExpandDegree": 200,
            "hubKeepLimit": 20,
            "highDegreeLabels": set(DEFAULT_HIGH_DEGREE_LABELS),
            "keepHighDegreeNode": True,
            "includePruningSummary": True,
        }

        # -- Phase 2: expand_subgraph (same as search-all) --
        logger.info(
            "[Evidence] expand_subgraph: centers=%d keyword=%s depth=%d "
            "nodeLimit=%d edgeLimit=%d intent=%s",
            len(center_ids), keyword[:80], depth, node_limit, edge_limit,
            ctx.intent_type,
        )

        result = expand_subgraph(
            db=db,
            center_ids=center_ids,
            depth=depth,
            node_limit=node_limit,
            subject_node_limit=int(os.getenv("FULL_EVIDENCE_SUBJECT_LIMIT", "1000")),
            edge_limit=edge_limit,
            relation_whitelist=relation_whitelist,
            layer_whitelist=list(LAYER_LABEL_MAP.keys()),
            expansion_policy="evidence_first",
            pruning_config=pruning_config,
        )

        raw_nodes = result.get("nodes", [])
        raw_edges = result.get("edges", [])

        # ── 诊断日志：展开后原始数据 ──
        logger.warning(
            "[Evidence] expand_subgraph raw: nodes=%d edges=%d",
            len(raw_nodes), len(raw_edges),
        )
        # 统计原始节点的标签分布
        raw_label_counts: dict[str, int] = {}
        raw_nameless_samples: list[dict] = []
        for n in raw_nodes:
            labels = n.get("labels") or n.get("label") or []
            if isinstance(labels, str):
                labels = [labels]
            for lbl in labels:
                raw_label_counts[lbl] = raw_label_counts.get(lbl, 0) + 1
            if not _node_has_name(n) and len(raw_nameless_samples) < 5:
                raw_nameless_samples.append({
                    "labels": labels,
                    "props_keys": list((n.get("properties") or {}).keys())[:10],
                    "props_sample": {
                        k: (str(v)[:80] if v else "<empty>")
                        for k, v in list((n.get("properties") or {}).items())[:5]
                    },
                })
        logger.warning(
            "[Evidence] raw label distribution: %s",
            json.dumps(raw_label_counts, ensure_ascii=False),
        )
        if raw_nameless_samples:
            logger.warning(
                "[Evidence] raw nameless node samples (will be filtered): %s",
                json.dumps(raw_nameless_samples, ensure_ascii=False),
            )

        # 过滤无名称节点
        named_nodes = [n for n in raw_nodes if _node_has_name(n)]
        filtered_out = len(raw_nodes) - len(named_nodes)
        if filtered_out > 0:
            logger.warning(
                "[Evidence] _node_has_name filter: removed %d / %d nodes (%.1f%%)",
                filtered_out, len(raw_nodes),
                100.0 * filtered_out / max(len(raw_nodes), 1),
            )

        named_ids = {str(n.get("id") or n.get("element_id") or "") for n in named_nodes if str(n.get("id") or n.get("element_id") or "")}
        edges = []
        evidence_paths: list[dict[str, Any]] = []
        edges_dropped_no_src = 0
        edges_dropped_no_tgt = 0
        for index, raw_edge in enumerate(raw_edges):
            edge = dict(raw_edge)
            src = str(edge.get("source") or edge.get("start") or "")
            tgt = str(edge.get("target") or edge.get("end") or "")
            # 仅保留两端都是有名节点的边
            if src not in named_ids:
                edges_dropped_no_src += 1
                continue
            if tgt not in named_ids:
                edges_dropped_no_tgt += 1
                continue
            edge_id = str(edge.get("id") or f"evidence-edge-{index + 1}")
            edge["id"] = edge_id
            edges.append(edge)
            evidence_paths.append({
                "node_ids": [edge.get("source"), edge.get("target")],
                "edge_ids": [edge_id],
                "description": (
                    f"图谱关系证据：{edge.get('relation') or edge.get('type') or 'RELATED'}"
                ),
                "confidence": float(edge.get("confidence", 0.75) or 0.75),
            })
        summary = result.get("summary", {})
        warnings_list = result.get("warnings", [])
        stats = result.get("stats") or {}
        meta = {
            "depth": depth,
            "expansionPolicy": "evidence_first",
            "truncated": bool(summary.get("truncated", False)),
            "truncationReason": summary.get("truncatedBy"),
            "safetyLimit": summary.get("safetyLimit"),
        }
        elapsed = time.time() - t0
        logger.warning(
            "[EvidenceSubgraph] centers=%d subjects=%d events=%d features=%d regulations=%d "
            "nodes=%d edges=%d truncated=%s elapsed=%.2fs",
            len(center_ids),
            (stats.get("layers") or {}).get("Subject", 0),
            (stats.get("layers") or {}).get("Event", 0),
            (stats.get("layers") or {}).get("Feature", 0),
            (stats.get("layers") or {}).get("Regulation", 0),
            stats.get("nodeCount", len(named_nodes)),
            stats.get("edgeCount", len(edges)),
            bool(summary.get("truncated", False)),
            elapsed,
        )

        logger.warning(
            "[Evidence] edge filter: dropped_no_src=%d dropped_no_tgt=%d "
            "kept=%d / %d",
            edges_dropped_no_src, edges_dropped_no_tgt,
            len(edges), len(raw_edges),
        )

        logger.warning(
            "[Evidence] FINAL result: named_nodes=%d edges=%d truncated=%s warnings=%d",
            len(named_nodes), len(edges),
            summary.get("truncated", False),
            len(warnings_list),
        )

        insufficient_reason = ""
        if not ctx.resolved_entities:
            insufficient_reason = "主体未确认"
        elif not named_nodes:
            insufficient_reason = "未检索到有效节点"
        elif not edges:
            insufficient_reason = "未检索到有效关系"

        return _EvidenceSubgraph(
            nodes=named_nodes,
            edges=edges,
            evidence_paths=evidence_paths,
            insufficient_entities=bool(insufficient_reason),
            insufficient_reason=insufficient_reason,
            confidence=0.85 if named_nodes and edges else 0.0,
            stats=stats,
            meta=meta,
        )

    def _emit_file_report(
        self,
        ctx: GovernanceContext,
        publisher: EventPublisher,
        status: str,
    ) -> list[str]:
        report = ctx.report or {}
        self._store_terminal_report(ctx, report)
        return [
            publisher.emit("subgraph", "subgraph", status, {
                "nodes": ctx.subgraph.nodes,
                "edges": ctx.subgraph.edges,
                "node_count": len(ctx.subgraph.nodes),
                "edge_count": len(ctx.subgraph.edges),
                "relation_types": sorted(set(e.get("relation") or e.get("type") or "MENTION" for e in ctx.subgraph.edges)),
                "confidence": ctx.subgraph.confidence,
            }),
            publisher.emit("graph_analytics", "entity_stats", "success", report.get("entity_stats", {})),
            publisher.emit("graph_analytics", "community", "success", report.get("community_info", {})),
            publisher.emit("risk_analysis", "risk_paths", "success", {
                "candidate_paths": report.get("risk_paths", []),
                "interpreted_paths": report.get("risk_paths", []),
                "merged_paths": report.get("risk_paths", []),
            }),
            publisher.emit("risk_analysis", "anomaly_findings", "success", report.get("anomaly_findings", [])),
            publisher.emit("compliance", "compliance", "success", report.get("compliance_matches", [])),
            publisher.emit("scoring", "scoring", "warning", report.get("risk_scores", {})),
            publisher.emit("governance", "governance", "success", report.get("governance_plan", {})),
            publisher.emit("reporting", "report", "success", report),
            publisher.emit("done", "done", "success", {
                "intent_type": "risk_analysis",
                "risk_level": report.get("overall_risk_level"),
                "node_count": len(ctx.subgraph.nodes),
                "edge_count": len(ctx.subgraph.edges),
                "source": "file_context_fallback",
            }),
        ]

    def _build_insufficient_risk_report(self, ctx: GovernanceContext, services: Any) -> dict:
        resolved_names = [r.canonical_name for r in ctx.resolved_entities if getattr(r, "canonical_name", None)]
        unresolved_names = [r.raw for r in ctx.unresolved_entities if getattr(r, "raw", None)]
        raw_names = ctx.raw_entities or []
        subjects = resolved_names or raw_names or unresolved_names
        subject_text = "、".join(subjects[:6]) if subjects else "用户查询中的风险主体"
        reason = "未检索到足够实体或关系证据，无法稳定生成风险传导路径。"
        if unresolved_names:
            reason = f"部分实体未能在图谱中精确对齐：{'、'.join(unresolved_names[:4])}。"

        recommendations = [
            {"priority": "紧急", "action": f"核验“{subject_text}”的标准主体名称、简称和工商全称。", "owner": "数据治理组"},
            {"priority": "一般", "action": "补充关联公司、股权、任职、资金往来和监管处罚关系后重新生成社区报告。", "owner": "风控部"},
            {"priority": "一般", "action": "将未命中的简称/别名写入实体别名库，避免同类查询再次断链。", "owner": "知识图谱维护组"},
        ]

        return {
            "analysis_id": ctx.analysis_id,
            "report_id": ctx.analysis_id,
            "query_summary": ctx.query,
            "executive_summary": f"已识别到风险分析意图，关注主体为 {subject_text}。{reason} 当前报告先给出证据补强和治理处置建议。",
            "entity_stats": {
                "total_entities": len(subjects),
                "total_relations": 0,
                "top_entities": [
                    {"id": name, "name": name, "type": "COMPANY", "degree": 0}
                    for name in subjects[:10]
                ],
            },
            "community_info": {
                "algorithm": "insufficient_evidence",
                "communities": [{
                    "community_id": 0,
                    "size": len(subjects),
                    "density": 0,
                    "members": [{"id": name, "name": name, "type": "COMPANY"} for name in subjects[:20]],
                    "top_entities": [{"id": name, "name": name, "type": "COMPANY"} for name in subjects[:8]],
                    "core_nodes": [{"id": name, "name": name, "type": "COMPANY"} for name in subjects[:3]],
                }],
                "visualization": {"flow": ["实体识别", "群体发现", "风险传导", "合规分析", "治理报告"]},
            },
            "entity_community_map": {
                "entities": [{"id": name, "name": name, "communities": [{"community_id": 0}]} for name in subjects],
                "unmapped_count": len(unresolved_names),
            },
            "risk_paths": [],
            "anomaly_findings": [{
                "id": "insufficient-evidence",
                "title": "图谱证据不足",
                "description": reason,
                "severity": "medium",
                "related_entities": subjects[:6],
            }],
            "compliance_matches": [{
                "regulation": "实体识别与数据治理要求",
                "matched_issue": reason,
                "risk_level": "medium",
                "action": "补充主体别名、关系边和证据来源后再进行合规匹配。",
            }],
            "risk_scores": {
                "base_overall": None,
                "final_overall": None,
                "overall": None,
                "level": "insufficient_evidence",
                "level_label": "证据不足",
                "reason": reason,
            },
            "governance_plan": {
                "measures": recommendations,
                "escalation_rules": ["关键主体无法对齐时，先进入实体确认和数据补强流程。"],
                "monitoring_checklist": ["核验主体标准名称", "补齐关联关系", "复查资金往来和监管处罚记录"],
            },
            "overall_risk_level": "insufficient_evidence",
            "recommendations": recommendations,
            "markdown_report": "\n".join([
                f"# {subject_text}社区风险报告",
                "",
                "## 1. 当前结论",
                reason,
                "",
                "## 2. 已识别主体",
                subject_text,
                "",
                "## 3. 治理建议",
                "先完成实体标准名、别名和关系证据补强，再重新执行风险传导与合规分析。",
            ]),
            "integrated_report": "",
            "subtasks_completed": 3,
            "subgraph_summary": {"node_count": len(getattr(ctx.subgraph, "nodes", []) or []), "edge_count": len(getattr(ctx.subgraph, "edges", []) or [])},
            "resolved_entities": [services._serialize_resolved(r) for r in ctx.resolved_entities],
            "unresolved_entities": [{"raw": name} for name in unresolved_names],
            "evidence_chains": {"chains": [], "overall_confidence": 0.0},
        }

    def _emit_insufficient_report(self, ctx: GovernanceContext, publisher: EventPublisher) -> list[str]:
        report = ctx.report or {}
        self._store_terminal_report(ctx, report)
        return [
            publisher.emit("subgraph", "stage", "warning", {"stage_name": "图谱检索", "agent_action": "未检索到足够实体，证据不足"}),
            publisher.emit("graph_analytics", "entity_stats", "warning", report.get("entity_stats", {})),
            publisher.emit("graph_analytics", "community", "warning", report.get("community_info", {})),
            publisher.emit("risk_analysis", "anomaly_findings", "warning", report.get("anomaly_findings", [])),
            publisher.emit("compliance", "compliance", "warning", report.get("compliance_matches", [])),
            publisher.emit("scoring", "scoring", "warning", report.get("risk_scores", {})),
            publisher.emit("governance", "governance", "warning", report.get("governance_plan", {})),
            publisher.emit("reporting", "report", "warning", report),
            publisher.emit("done", "done", "success", {
                "intent_type": "risk_analysis",
                "risk_level": "insufficient_evidence",
                "node_count": report.get("subgraph_summary", {}).get("node_count", 0),
                "edge_count": report.get("subgraph_summary", {}).get("edge_count", 0),
                "source": "insufficient_evidence_report",
                "analysis_id": ctx.analysis_id,
            }),
        ]

    @staticmethod
    def _store_terminal_report(ctx: GovernanceContext, report: dict[str, Any]) -> None:
        from dra_ma.governance.analysis_store import put_analysis

        report.setdefault("analysis_id", ctx.analysis_id)
        report.setdefault("report_id", ctx.analysis_id)
        subgraph = ctx.subgraph
        try:
            put_analysis(ctx.analysis_id, {
                "query": ctx.query,
                "report": report,
                "subgraph": {
                    "nodes": list(getattr(subgraph, "nodes", []) or []),
                    "edges": list(getattr(subgraph, "edges", []) or []),
                },
                "communities": (report.get("community_info") or {}).get("communities", []),
                "risk_paths": report.get("risk_paths", []),
            })
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("[Evidence] analysis snapshot persistence failed: %s", exc)
