# -*- coding: utf-8 -*-
"""中国恒大集团：证据连接深度审计 v2。

口径：
1) 中心 579881（中国恒大集团）直连 Event/Feature/Regulation 统计
2) 无剪枝一跳主体集合 S1（全部主体邻居）的证据连接统计
3) 无剪枝二跳主体集合 S2 的证据连接统计
4) 全库 COMPANY 证据覆盖率佐证
"""
import os
import sys
import time

sys.path.insert(0, r"c:\Users\a\Desktop\windeye\backend")
os.environ.setdefault("NEO4J_URI", "neo4j://127.0.0.1:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "221221221")

from core.database import Neo4jClient
from api import graph_routes as gr

CID = "4:a33932a8-3530-4bd7-bb14-ce721f494adf:579881"
EVENT_LABELS = gr.LAYER_LABEL_MAP["Event"]
FEATURE_LABELS = gr.LAYER_LABEL_MAP["Feature"]
REGULATION_LABELS = gr.LAYER_LABEL_MAP["Regulation"]


def audit(db, ids, tag):
    """统计 ids 集合中连证据层的主体数/邻居数/关系数。"""
    print(f"\n== {tag}: 主体 {len(ids)} 个 ==")
    for layer, labels in [("Event", EVENT_LABELS), ("Feature", FEATURE_LABELS), ("Regulation", REGULATION_LABELS)]:
        hit = set()
        nbrs = set()
        rels = 0
        ids_list = sorted(ids)
        for i in range(0, len(ids_list), 300):
            rows, _ = db.execute_read_with_summary(
                "UNWIND $ids AS nid "
                "MATCH (n)-[r]-(m) "
                "WHERE elementId(n) = nid "
                "  AND any(l IN labels(m) WHERE l IN $tl) "
                "RETURN collect(DISTINCT elementId(n)) AS hit, "
                "       collect(DISTINCT elementId(m)) AS nbrs, "
                "       count(r) AS rels",
                {"ids": ids_list[i:i + 300], "tl": labels}, timeout_seconds=180.0,
            )
            for r in rows:
                hit |= {str(x) for x in (r["hit"] or [])}
                nbrs |= {str(x) for x in (r["nbrs"] or [])}
                rels += int(r["rels"] or 0)
        print(f"  {layer:<12}: 命中主体 {len(hit):>6}   distinct邻居 {len(nbrs):>6}   关系 {rels}")


def subject_bfs(db, centers, depth):
    """无剪枝主体网络 BFS，返回各跳集合。"""
    visited = set(centers)
    frontier = set(centers)
    layers = [set(centers)]
    for _ in range(depth):
        if not frontier:
            layers.append(set())
            continue
        nxt = set()
        rows = gr._query_neighbors_by_labels_batch(
            db, list(frontier), gr.SUBJECT_LABELS, None, None)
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
        layers.append(set(nxt))
    return layers


def main():
    db = Neo4jClient.from_env()
    try:
        t0 = time.time()
        # 1) 中心直连
        audit(db, {CID}, "中心 中国恒大集团(579881) 直连")

        # 2) 主体网络一跳/二跳（无剪枝）
        layers = subject_bfs(db, [CID], 2)
        s1 = layers[1]
        s2 = layers[2]
        print(f"\n主体网络：一跳 {len(s1)} 个，二跳 {len(s2)} 个")
        audit(db, s1, "一跳主体集合 S1")
        audit(db, s2, "二跳主体集合 S2")

        # 3) 全库证据覆盖率佐证
        print("\n== 全库 COMPANY 证据覆盖率 ==")
        for layer, labels in [("Event", EVENT_LABELS), ("Feature", FEATURE_LABELS), ("Regulation", REGULATION_LABELS)]:
            rows, _ = db.execute_read_with_summary(
                "MATCH (c:COMPANY) "
                "WITH count(c) AS total "
                "MATCH (c:COMPANY)-[r]-(m) "
                "WHERE any(l IN labels(m) WHERE l IN $tl) "
                "RETURN total, count(DISTINCT c) AS linked",
                {"tl": labels}, timeout_seconds=300.0,
            )
            total = int(rows[0]["total"])
            linked = int(rows[0]["linked"])
            print(f"  COMPANY 连 {layer:<12}: {linked:>8} / {total}  ({100.0 * linked / max(total, 1):.3f}%)")
        print(f"\ntotal elapsed={time.time()-t0:.1f}s")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
