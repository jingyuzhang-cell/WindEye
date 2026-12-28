# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, r"c:\Users\a\Desktop\windeye\backend")
os.environ.setdefault("NEO4J_URI", "neo4j://127.0.0.1:7687")
os.environ.setdefault("NEO4J_USER", "neo4j")
os.environ.setdefault("NEO4J_PASSWORD", "221221221")

from core.database import Neo4jClient
from api import graph_routes as gr

db = Neo4jClient.from_env()
try:
    for layer, lbls in [
        ("Feature", gr.LAYER_LABEL_MAP["Feature"]),
        ("Regulation", gr.LAYER_LABEL_MAP["Regulation"]),
    ]:
        rows, _ = db.execute_read_with_summary(
            "MATCH (c:COMPANY) "
            "OPTIONAL MATCH (c)-[r]-(m) "
            "WITH c, collect(m) AS ms "
            "RETURN count(c) AS total, "
            "  sum(CASE WHEN any(x IN ms WHERE any(l IN labels(x) WHERE l IN $tl)) THEN 1 ELSE 0 END) AS linked",
            {"tl": lbls}, timeout_seconds=300.0,
        )
        total = int(rows[0]["total"])
        linked = int(rows[0]["linked"] or 0)
        print(layer, linked, "/", total, round(100.0 * linked / max(total, 1), 3), "%")
finally:
    db.close()
