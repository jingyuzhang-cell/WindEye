# -*- coding: utf-8 -*-
"""Full Evidence Subgraph 后端集成验收（真实 Neo4j）。

A 组 — Neo4j 原始统计（纯 Cypher/Python，无任何白名单/剪枝）:
    Subject BFS(depth) → Event 邻居 → Feature 邻居 → Regulation 邻居
    → 最终节点集内部全关系边数。
B 组 — expand_subgraph()（生产参数 relation_whitelist=["*"], evidence_first）。
输出对照表：Subject / Event / Feature / Regulation / Node / Edge。
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "backend"))

os.environ.setdefault("NEO4J_URI", "neo4j://127.0.0.1:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "221221221")

from core.database import Neo4jClient  # noqa: E402
from api import graph_routes as gr  # noqa: E402

EVENT_LABELS = gr.LAYER_LABEL_MAP["Event"]
FEATURE_LABELS = gr.LAYER_LABEL_MAP["Feature"]
REGULATION_LABELS = gr.LAYER_LABEL_MAP["Regulation"]
SUBJECT_LABELS = gr.LAYER_LABEL_MAP["Subject"]


def find_company_with_events(db: Neo4jClient, min_events: int = 10):
    rows, _ = db.execute_read_with_summary(
        "MATCH (c:COMPANY)-[r]-(a) WHERE 'EVENT' IN labels(a) "
        "RETURN elementId(c) AS id, c.COMPANY_NM AS name, count(DISTINCT a) AS cnt "
        "ORDER BY cnt DESC LIMIT 5",
        {}, timeout_seconds=60.0,
    )
    for r in rows:
        if r["cnt"] >= min_events:
            return r["id"], r["name"], r["cnt"]
    return None, None, None


def fetch_slim(db: Neo4jClient, ids) -> dict:
    return gr._fetch_nodes_slim(db, list(ids))


def bf_subjects(db: Neo4jClient, centers, depth: int) -> set:
    """A 组主体网络 BFS：所有关系类型、无白名单、无剪枝。"""
    visited = set(centers)
    frontier = set(centers)
    for _ in range(depth):
        if not frontier:
            break
        nxt = set()
        rows = gr._query_neighbors_by_labels_batch(
            db, list(frontier), SUBJECT_LABELS, None, None,
        )
        for src_rows in rows.values():
            for row in src_rows:
                m = row.get("m")
                if m is None:
                    continue
                mid = str(m.element_id)
                if mid not in visited:
                    visited.add(mid)
                    nxt.add(mid)
        frontier = nxt
    return visited


def neighbors(db: Neo4jClient, source_ids: set, target_labels: list) -> set:
    """无任何关系白名单的邻居查询（真实 schema 全量）。"""
    out = set()
    ids = sorted(source_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows, _ = db.execute_read_with_summary(
            "UNWIND $ids AS nid "
            "MATCH (n)-[r]-(m) "
            "WHERE elementId(n) = nid "
            "  AND any(label IN labels(m) WHERE label IN $tl) "
            "RETURN DISTINCT elementId(m) AS mid",
            {"ids": chunk, "tl": target_labels}, timeout_seconds=120.0,
        )
        for r in rows:
            out.add(str(r["mid"]))
    return out


def count_edges(db: Neo4jClient, node_ids: set) -> int:
    """最终节点集合内部所有真实关系数（无白名单，a<b 去重方向）。"""
    ids = sorted(node_ids)
    total = 0
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows, _ = db.execute_read_with_summary(
            "UNWIND $ids AS nid "
            "MATCH (a)-[r]-(b) "
            "WHERE elementId(a) = nid "
            "  AND elementId(b) IN $ids "
            "  AND elementId(a) < elementId(b) "
            "RETURN count(r) AS cnt",
            {"ids": ids}, timeout_seconds=180.0,
        )
        total += int(rows[0]["cnt"])
    return total


def layer_counts(db: Neo4jClient, node_ids: set) -> dict:
    node_map = fetch_slim(db, node_ids)
    counts = {"Subject": 0, "Event": 0, "Feature": 0, "Regulation": 0, "Unknown": 0}
    for nd in node_map.values():
        labels = nd.get("labels") or []
        counts[gr.resolve_layer(labels)] += 1
    return counts


def raw_stats(db: Neo4jClient, centers: list, depth: int) -> dict:
    t0 = time.time()
    S = bf_subjects(db, centers, depth)
    E = neighbors(db, S, EVENT_LABELS)
    F = neighbors(db, S | E, FEATURE_LABELS)
    R = neighbors(db, S | E | F, REGULATION_LABELS)
    N = S | E | F | R
    edges = count_edges(db, N)
    layers = layer_counts(db, N)
    # nodeTypes（primary type，与后端一致）
    node_map = fetch_slim(db, N)
    node_types: dict[str, int] = {}
    for nd in node_map.values():
        t = gr._normalize_primary_node_type(nd.get("labels") or [])
        node_types[t] = node_types.get(t, 0) + 1
    return {
        "elapsed_s": round(time.time() - t0, 2),
        "nodeCount": len(N),
        "edgeCount": edges,
        "layers": layers,
        "nodeTypes": node_types,
    }


def expand_stats(db: Neo4jClient, center: str, depth: int,
                 pruning: str = "prod") -> dict:
    t0 = time.time()
    if pruning == "prod":
        pruning_config = {
            "policy": "degree_aware",
            "maxExpandDegree": 200,
            "hubKeepLimit": 20,
            "highDegreeLabels": set(gr.DEFAULT_HIGH_DEGREE_LABELS),
            "keepHighDegreeNode": True,
            "includePruningSummary": True,
        }
    else:
        pruning_config = {
            "policy": "none",
            "maxExpandDegree": 200,
            "highDegreeLabels": set(),
            "keepHighDegreeNode": True,
            "includePruningSummary": False,
        }
    result = gr.expand_subgraph(
        db=db,
        center_ids=[center],
        depth=depth,
        node_limit=1000,
        subject_node_limit=1000,
        relation_whitelist=["*"],
        layer_whitelist=list(gr.LAYER_LABEL_MAP.keys()),
        expansion_policy="evidence_first",
        pruning_config=pruning_config,
    )
    stats = result.get("stats") or {}
    summary = result.get("summary") or {}
    nodes, edges = result["nodes"], result["edges"]
    return {
        "elapsed_s": round(time.time() - t0, 2),
        "nodeCount": stats.get("nodeCount"),
        "edgeCount": stats.get("edgeCount"),
        "layers": stats.get("layers"),
        "nodeTypes": stats.get("nodeTypes"),
        "len_nodes": len(nodes),
        "len_edges": len(edges),
        "stats_consistent": (
            stats.get("nodeCount") == len(nodes)
            and stats.get("edgeCount") == len(edges)
        ),
        "truncated": summary.get("truncated"),
        "truncatedBy": summary.get("truncatedBy"),
        "safetyLimit": summary.get("safetyLimit"),
        "warnings": result.get("warnings", []),
    }


def print_compare(title: str, raw: dict, exp: dict):
    print(f"\n===== {title} =====")
    rows = [
        ("Subject", raw["layers"].get("Subject"), exp["layers"].get("Subject")),
        ("Event", raw["layers"].get("Event"), exp["layers"].get("Event")),
        ("Feature", raw["layers"].get("Feature"), exp["layers"].get("Feature")),
        ("Regulation", raw["layers"].get("Regulation"), exp["layers"].get("Regulation")),
        ("Node", raw["nodeCount"], exp["nodeCount"]),
        ("Edge", raw["edgeCount"], exp["edgeCount"]),
    ]
    print(f"{'类型':<12} | {'Neo4j原始':>10} | {'FullSubgraph':>12} | 一致/不一致")
    for name, a, b in rows:
        flag = "一致" if a == b else f"不一致 (diff={ (b or 0) - (a or 0) :+d})"
        print(f"{name:<12} | {a:>10} | {b:>12} | {flag}")
    print(f"stats.nodeCount==len(nodes): {exp['stats_consistent']}")
    print(f"truncated={exp['truncated']} truncatedBy={exp['truncatedBy']}")
    print(f"raw_elapsed={raw['elapsed_s']}s expand_elapsed={exp['elapsed_s']}s")


def check_event_neighbors(db: Neo4jClient, center: str, label: str):
    rows, _ = db.execute_read_with_summary(
        "MATCH (n)-[r]-(m) WHERE elementId(n) = $cid AND 'EVENT' IN labels(m) "
        "RETURN count(DISTINCT m) AS cnt",
        {"cid": center}, timeout_seconds=60.0,
    )
    print(f"  [{label}] event_neighbors={rows[0]['cnt']}")


def main():
    db = Neo4jClient.from_env()
    try:
        forced_center = os.environ.get("VERIFY_CENTER_ID", "").strip()
        if forced_center:
            center, name, cnt = forced_center, os.environ.get("VERIFY_CENTER_NAME", "?"), "-"
            rows, _ = db.execute_read_with_summary(
                "MATCH (n) WHERE elementId(n) = $cid RETURN n",
                {"cid": forced_center}, timeout_seconds=30.0,
            )
            if rows:
                name = rows[0]["n"].get("COMPANY_NM") or rows[0]["n"].get("name") or name
            print(f"== 指定中心 Company: {name}  (elementId={center})")
        else:
            center, name, cnt = find_company_with_events(db, 10)
            if not center:
                print("!! 未找到 >=10 Event 的 Company")
                return 1
            print(f"== 选定中心 Company: {name}  (elementId={center})  直接Event邻居={cnt}")

        for depth in (2,):
            raw = raw_stats(db, [center], depth)
            exp_prod = expand_stats(db, center, depth, pruning="prod")
            exp_none = expand_stats(db, center, depth, pruning="none")
            print_compare(f"depth={depth} (生产 pruning)", raw, exp_prod)
            print_compare(f"depth={depth} (无 pruning)", raw, exp_none)
        # 徐工 / 恒大 中心主体 Event 邻居抽查（直接 Cypher，不依赖 expand_subgraph）
        print("\n===== 徐工中心 Event 邻居抽查 =====")
        for cid in [
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:284511",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359681",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359682",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359684",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359685",
        ]:
            check_event_neighbors(db, cid, cid)
        print("===== 恒大中心 Event 邻居抽查 =====")
        for cid in [
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:27189",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:85981",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:86153",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:86284",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:87013",
        ]:
            check_event_neighbors(db, cid, cid)

        # 徐工 / 恒大：A 组无剪枝原始统计 vs B 组生产参数
        xugong_cids = [
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:284511",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359681",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359682",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359684",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:359685",
        ]
        hengda_cids = [
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:27189",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:85981",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:86153",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:86284",
            "4:a33932a8-3530-4bd7-bb14-ce721f494adf:87013",
        ]
        for kw, cids in [("徐工", xugong_cids), ("恒大", hengda_cids)]:
            t0 = time.time()
            raw = raw_stats(db, cids, 2)
            raw_t = time.time() - t0
            print(f"\n[{kw}] A组原始(无剪枝无白名单): nodes={raw['nodeCount']} "
                  f"edges={raw['edgeCount']} layers={raw['layers']} elapsed={raw_t:.2f}s")
            # B 组无 pruning（无白名单）对照，排除剪枝变量
            t0 = time.time()
            result = gr.expand_subgraph(
                db=db, center_ids=cids, depth=2,
                node_limit=100000, subject_node_limit=100000,
                relation_whitelist=["*"],
                layer_whitelist=list(gr.LAYER_LABEL_MAP.keys()),
                expansion_policy="evidence_first",
                pruning_config={
                    "policy": "none", "maxExpandDegree": 200,
                    "highDegreeLabels": set(),
                    "keepHighDegreeNode": True, "includePruningSummary": False,
                },
            )
            stats = result.get("stats") or {}
            print(f"[{kw}] B组无剪枝 expand_subgraph: nodes={stats.get('nodeCount')} "
                  f"edges={stats.get('edgeCount')} layers={stats.get('layers')} "
                  f"truncated={result.get('summary', {}).get('truncated')} "
                  f"elapsed={time.time()-t0:.2f}s")

        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
