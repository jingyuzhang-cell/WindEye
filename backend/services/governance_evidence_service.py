"""证据子图快照持久化服务（Phase 1 阻塞项）。

职责：协同监管在传导/证据分析步构建一次证据子图，把 ComplianceIndicatorEngine.compute
所需的全部输入序列化存入 Redis（key=windeye:gov:evidence:{analysis_id}，TTL 24h），MySQL 只存
subgraph_ref（Redis key）/ subgraph_hash（指纹）/ evidence_package（摘要）。

合规评价 evaluate(taskId) 按 analysis_id 从 Redis 恢复快照，禁止回退重查 Neo4j；快照缺失/过期时
返回「证据包未产出/已过期」，不硬造分。

说明：完整图 JSON 不塞 MySQL；Redis 关闭（REDIS_ENABLED=false）时快照不落盘，
evaluate 返回「证据包未产出」——降级为不造假而非重查图。
"""

from __future__ import annotations

from typing import Any

from core.redis_client import cache_get_json, cache_set_json
from services.governance_cache_service import gov_fingerprint

EVIDENCE_TTL = 24 * 3600
EVIDENCE_KEY_PREFIX = "windeye:gov:evidence:"


def evidence_key(analysis_id: str) -> str:
    return f"{EVIDENCE_KEY_PREFIX}{analysis_id}"


def build_evidence_summary(package: dict[str, Any]) -> dict[str, Any]:
    """由完整证据包推导摘要（只存计数与关键字段，不入全量图）。"""
    nodes = package.get("nodes") or []
    edges = package.get("edges") or []
    risk_paths = package.get("risk_paths") or []
    compliance_matches = package.get("compliance_matches") or []
    evidence_chains = package.get("evidence_chains") or {}
    chains = evidence_chains.get("chains", []) if isinstance(evidence_chains, dict) else []
    risk_scores = package.get("risk_scores") or {}
    final_overall = risk_scores.get("final_overall") if isinstance(risk_scores, dict) else None
    return {
        "nodeCount": len(nodes),
        "edgeCount": len(edges),
        "riskPathCount": len(risk_paths),
        "complianceMatchCount": len(compliance_matches),
        "evidenceChainCount": len(chains),
        "hasRiskScores": final_overall is not None,
        "finalOverall": final_overall,
    }


def save_evidence_package(analysis_id: str, package: dict[str, Any]) -> tuple[str, str] | None:
    """保存完整证据包到 Redis，返回 (subgraph_ref, subgraph_hash)；失败返回 None。"""
    subgraph_ref = evidence_key(analysis_id)
    subgraph_hash = gov_fingerprint(package)
    ok = cache_set_json(subgraph_ref, package, ttl=EVIDENCE_TTL)
    return (subgraph_ref, subgraph_hash) if ok else None


def load_evidence_package(analysis_id: str) -> dict[str, Any] | None:
    """从 Redis 恢复证据包；缺失/过期/Redis 关闭返回 None。"""
    return cache_get_json(evidence_key(analysis_id))
