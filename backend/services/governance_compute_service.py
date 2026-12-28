"""Phase 2 计算服务层：证据子图一次构建，群体/传导内存复用 + 统一缓存接线。

职责边界：
  - Router 只负责：校验参数 → 调本服务 → 包响应；
  - 本服务负责：subgraph_hash 规范化、群体/传导的内存算法入口、
    gov_get_or_compute 缓存（fromCache 标志）、KG dataVersion 失效。

关键不变量：
  - 传入 subgraph 时，community / transmission **不访问 Neo4j**；
  - 同一分析内 expand_subgraph 只应发生一次（由编排层保证）；
  - 缓存指纹包含：subgraph_hash + 算法版本 + 算法参数（评审修订点 3）。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from typing import Any

from services.governance_cache_service import (
    TTL,
    get_data_version,
    gov_fingerprint,
    gov_get,
    gov_get_or_compute,
    gov_key,
)

logger = logging.getLogger("services.governance_compute")

# 算法版本：算法实现/阈值变更时递增，旧缓存自动失效
ALGORITHM_VERSION = os.getenv("GOV_ALGORITHM_VERSION", "2026-09-11-v1")
COMMUNITY_ALGORITHM_VERSION = os.getenv("GOV_COMMUNITY_ALGORITHM_VERSION", ALGORITHM_VERSION)
TRANSMISSION_ALGORITHM_VERSION = os.getenv("GOV_TRANSMISSION_ALGORITHM_VERSION", "2026-09-18-v3")
REPORT_ALGORITHM_VERSION = os.getenv("GOV_REPORT_ALGORITHM_VERSION", ALGORITHM_VERSION)


# ── 子图规范化哈希（只计算一次，后续阶段复用）──────────────────────────


def _node_identity(node: dict[str, Any]) -> str:
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    return str(
        node.get("id")
        or node.get("element_id")
        or props.get("id")
        or props.get("name")
        or props.get("COMPANY_NM")
        or ""
    )


def subgraph_hash_of(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
    """规范化子图哈希：与节点/边顺序无关，结果稳定。"""
    node_ids = sorted({_node_identity(n) for n in nodes if isinstance(n, dict)})
    edge_triples = sorted({
        (
            str(e.get("source") or e.get("start") or ""),
            str(e.get("relation") or e.get("label") or e.get("type") or ""),
            str(e.get("target") or e.get("end") or ""),
        )
        for e in edges if isinstance(e, dict)
    })
    raw = json_dumps_sorted({"nodes": node_ids, "edges": edge_triples})
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def json_dumps_sorted(payload: Any) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def extract_subgraph_payload(subgraph: dict[str, Any] | None) -> tuple[list, list, str | None]:
    """从 {nodes, edges} 入参提取节点/边与子图哈希。"""
    if not isinstance(subgraph, dict):
        return [], [], None
    nodes = subgraph.get("nodes")
    edges = subgraph.get("edges")
    if not isinstance(nodes, list):
        nodes = []
    if not isinstance(edges, list):
        edges = []
    return nodes, edges, subgraph_hash_of(nodes, edges)


def kg_data_version() -> int:
    """KG 数据版本：Neo4j 图数据更新（管线 import）时递增，使子图/算法缓存失效。"""
    return get_data_version("kg")


# ── 群体发现：纯内存（不访问 Neo4j）────────────────────────────────────


def _detect_communities_sync(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    method: str,
    min_community_size: int,
) -> dict[str, Any]:
    from dra_ma.tools.community_discovery_tools import CommunityDiscoveryTool

    return CommunityDiscoveryTool.detect_communities(
        nodes, edges, method=method, min_community_size=min_community_size,
    )


async def compute_community_on_subgraph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    method: str = "auto",
    min_community_size: int = 2,
) -> dict[str, Any]:
    """内存群体发现（to_thread，避免阻塞事件循环；不访问 Neo4j）。"""
    return await asyncio.to_thread(
        _detect_communities_sync, nodes, edges, method, min_community_size,
    )


def get_or_compute_community(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    method: str = "auto",
    min_community_size: int = 2,
    workspace: str = "default",
    force: bool = False,
) -> tuple[dict[str, Any], bool]:
    """群体发现缓存：subgraph_hash + 算法版本 + 参数 → 命中返回 (payload, True)。"""
    subgraph_hash = subgraph_hash_of(nodes, edges)
    cache_key = gov_key(
        "community", workspace, entity=subgraph_hash,
        data_version=kg_data_version(),
        request_hash=gov_fingerprint({
            "algorithm_version": COMMUNITY_ALGORITHM_VERSION,
            "method": method,
            "min_community_size": min_community_size,
        }),
    )
    if not force:
        cached = gov_get(cache_key)
        if isinstance(cached, dict):
            return cached, True

    # 同步路由已运行于 FastAPI 线程池：直接同步计算（异步编排用 compute_*_on_subgraph）
    payload = gov_get_or_compute(
        cache_key,
        lambda: _detect_communities_sync(nodes, edges, method, min_community_size),
        ttl=TTL["community"],
        force=force,
    )
    return payload, False


# ── 风险传导：纯内存子图（不访问 Neo4j）────────────────────────────────


def _analyze_on_subgraph_sync(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    seed_names: list[str],
    *,
    max_depth: int,
    max_rounds: int,
    max_nodes: int,
    max_paths: int,
    known_node_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    from risk_transmission import get_risk_transmission_service

    return get_risk_transmission_service().analyze_on_subgraph(
        nodes, edges, seed_names,
        max_depth=max_depth,
        max_rounds=max_rounds,
        max_nodes=max_nodes,
        max_paths=max_paths,
        known_node_ids=known_node_ids,
    )


async def compute_transmission_on_subgraph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    seed_names: list[str],
    *,
    max_depth: int = 3,
    max_rounds: int = 8,
    max_nodes: int = 1000,
    max_paths: int = 100,
    known_node_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """内存风险传导（to_thread；不访问 Neo4j）。"""
    return await asyncio.to_thread(
        _analyze_on_subgraph_sync, nodes, edges, seed_names,
        max_depth=max_depth, max_rounds=max_rounds,
        max_nodes=max_nodes, max_paths=max_paths,
        known_node_ids=known_node_ids,
    )


def get_or_compute_transmission(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    seed_names: list[str],
    *,
    max_depth: int = 3,
    max_rounds: int = 8,
    max_nodes: int = 1000,
    max_paths: int = 100,
    known_node_ids: dict[str, str] | None = None,
    workspace: str = "default",
    force: bool = False,
) -> tuple[dict[str, Any], bool]:
    """风险传导缓存：subgraph_hash + 种子 + 算法版本 + 参数。"""
    subgraph_hash = subgraph_hash_of(nodes, edges)
    cache_key = gov_key(
        "transmission", workspace, entity=subgraph_hash,
        data_version=kg_data_version(),
        request_hash=gov_fingerprint({
            "algorithm_version": TRANSMISSION_ALGORITHM_VERSION,
            "seed_names": sorted(seed_names),
            "max_depth": max_depth,
            "max_rounds": max_rounds,
            "max_nodes": max_nodes,
            "max_paths": max_paths,
        }),
    )
    if not force:
        cached = gov_get(cache_key)
        if isinstance(cached, dict):
            return cached, True

    payload = gov_get_or_compute(
        cache_key,
        lambda: _analyze_on_subgraph_sync(
            nodes, edges, seed_names,
            max_depth=max_depth, max_rounds=max_rounds,
            max_nodes=max_nodes, max_paths=max_paths,
            known_node_ids=known_node_ids,
        ),
        ttl=TTL["transmission"],
        force=force,
    )
    return payload, False


# ── 报告（确定性模板）：必须传预计算结果；不再隐式重跑算法 ──────────────


def report_cache_key(
    *,
    subgraph_hash: str,
    community_hash: str,
    risk_hash: str,
    query: str,
    workspace: str = "default",
) -> str:
    return gov_key(
        "report", workspace, entity=subgraph_hash,
        data_version=kg_data_version(),
        request_hash=gov_fingerprint({
            "algorithm_version": REPORT_ALGORITHM_VERSION,
            "community_hash": community_hash,
            "risk_hash": risk_hash,
            "query": query,
        }),
    )
