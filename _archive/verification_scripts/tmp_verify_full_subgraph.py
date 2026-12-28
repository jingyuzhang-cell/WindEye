# -*- coding: utf-8 -*-
"""Full Evidence Subgraph 真实验证脚本（直接调用 expand_subgraph）。

输出: loaded（后端完整子图）节点/边数、layers 统计、truncated 状态、
      以及模拟前端 hopDepth=1 的可见节点/边数。
"""
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "backend"))

os.environ.setdefault("NEO4J_URI", "neo4j://127.0.0.1:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "221221221")

from core.database import Neo4jClient  # noqa: E402
from api import graph_routes as gr  # noqa: E402

KEYWORD = os.environ.get("VERIFY_KW", "徐工")
DEPTH = int(os.environ.get("VERIFY_DEPTH", "2"))
CENTER_LIMIT = int(os.environ.get("VERIFY_CENTERS", "5"))


def find_centers(kw: str, limit: int = 5) -> list[str]:
    """与 EvidenceModule Phase 0 一致的中心发现：复用 /graph/search-all。"""
    payload = {
        "query": kw, "layer": "all", "depth": 2, "limit": limit,
        "nodeLimit": 1000,
        "layerWhitelist": ["Subject", "Event", "Feature", "Regulation"],
        "relationWhitelist": [], "includeProperties": True,
        "outputFormat": "subgraph", "deduplicate": True,
        "responseMode": "full", "traversalMode": "cascade",
    }
    req = urllib.request.Request(
        "http://127.0.0.1:8002/api/v1/graph/search-all",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    ids = []
    for m in data.get("matchedNodes", [])[:limit]:
        nid = m.get("id")
        if nid:
            ids.append(nid)
            props = m.get("properties") or {}
            name = props.get("COMPANY_NM") or props.get("name") or props.get("title") or ""
            print(f"[center] {name}  labels={m.get('labels')}  id={nid}")
    return ids


def simulate_visible(nodes: list[dict], edges: list[dict], centers: list[str], hop: int = 1):
    """模拟前端 hopDepth 过滤: 中心 + hop 跳内可达节点, 及其间边。"""
    adj: dict[str, list[tuple[str, str]]] = {}
    all_nodes = {n["id"]: n for n in nodes}
    edge_list = []
    for e in edges:
        src, tgt = e.get("source"), e.get("target")
        if src is None or tgt is None:
            continue
        adj.setdefault(src, []).append(tgt)
        adj.setdefault(tgt, []).append(src)
        edge_list.append(e)

    visible = set()
    frontier = set(centers)
    for _ in range(hop + 1):
        if not frontier:
            break
        visible |= frontier
        nxt = set()
        for nid in frontier:
            for m in adj.get(nid, []):
                if m not in visible:
                    nxt.add(m)
        frontier = nxt

    visible_ids = {nid for nid in visible if nid in all_nodes}
    visible_edges = [
        e for e in edge_list
        if e["source"] in visible_ids and e["target"] in visible_ids
    ]
    truncated_note = ""
    if len(visible_ids) > 300 or len(visible_edges) > 800:
        truncated_note = " (前端 300/800 展示保护截断)"
    return len(visible_ids), len(visible_edges), truncated_note


def main():
    client = Neo4jClient.from_env()
    try:
        center_ids_env = os.environ.get("VERIFY_CENTER_IDS", "")
        if center_ids_env:
            centers = [c.strip() for c in center_ids_env.split(",") if c.strip()]
            print(f"[center] direct ids: {centers}")
        else:
            centers = find_centers(KEYWORD, CENTER_LIMIT)
        if not centers:
            print("!! 未找到中心节点")
            return 1
        t0 = time.time()
        result = gr.expand_subgraph(
            db=client,
            center_ids=centers,
            depth=DEPTH,
            node_limit=1000,
            subject_node_limit=1000,
            expansion_policy="evidence_first",
            pruning_config={
                "policy": "none",
                "maxExpandDegree": 200,
                "highDegreeLabels": set(),
                "keepHighDegreeNode": True,
                "includePruningSummary": False,
            },
        )
        elapsed = time.time() - t0
        nodes, edges = result["nodes"], result["edges"]
        stats = result.get("stats") or {}
        summary = result.get("summary") or {}
        visible_n, visible_e, note = simulate_visible(nodes, edges, centers, hop=1)
        report = {
            "keyword": KEYWORD,
            "depth": DEPTH,
            "elapsed_s": round(elapsed, 2),
            "centers": centers,
            "loaded_nodes": len(nodes),
            "loaded_edges": len(edges),
            "stats_nodeCount": stats.get("nodeCount"),
            "stats_edgeCount": stats.get("edgeCount"),
            "stats_consistent": stats.get("nodeCount") == len(nodes) and stats.get("edgeCount") == len(edges),
            "layers": stats.get("layers"),
            "nodeTypes": stats.get("nodeTypes"),
            "truncated": summary.get("truncated"),
            "truncatedBy": summary.get("truncatedBy"),
            "safetyLimit": summary.get("safetyLimit"),
            "actualDepth": summary.get("actualDepth"),
            "visible_nodes_at_hop1": visible_n,
            "visible_edges_at_hop1": visible_e,
            "visible_note": note,
        }
        print("\n===== FULL SUBGRAPH VERIFICATION REPORT =====")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
