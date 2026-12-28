# -*- coding: utf-8 -*-
"""查询 Neo4j 中直连事件层(Event)的 COMPANY 列表。"""
import json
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
    # 1) 直连事件的公司在各关系类型下的分布
    rows, _ = db.execute_read_with_summary(
        "MATCH (c:COMPANY)-[r]-(e) WHERE 'EVENT' IN labels(e) "
        "RETURN type(r) AS rel, count(DISTINCT c) AS companies, "
        "count(DISTINCT e) AS events, count(r) AS relCount "
        "ORDER BY companies DESC",
        {}, timeout_seconds=300.0,
    )
    print("== 关系类型分布 (COMPANY -- EVENT) ==")
    for r in rows:
        print(f"  {r['rel']}: 公司 {r['companies']}  事件 {r['events']}  关系 {r['relCount']}")

    # 2) TOP 公司列表（按直连事件数排序）
    rows, _ = db.execute_read_with_summary(
        "MATCH (c:COMPANY)-[r]-(e) WHERE 'EVENT' IN labels(e) "
        "RETURN elementId(c) AS cid, c.COMPANY_NM AS name, "
        "count(DISTINCT e) AS eventCount "
        "ORDER BY eventCount DESC LIMIT 50",
        {}, timeout_seconds=300.0,
    )
    companies = []
    print("\n== 直连事件层公司 TOP 50 ==")
    print(f"{'排名':<4} {'公司名称':<44} {'事件数':>6}")
    for i, r in enumerate(rows, 1):
        name = r["name"] or "(无名)"
        companies.append({
            "rank": i, "name": name, "elementId": r["cid"], "eventCount": int(r["eventCount"]),
        })
        print(f"{i:<4} {name:<44} {r['eventCount']:>6}")

    # 3) 总数
    rows, _ = db.execute_read_with_summary(
        "MATCH (c:COMPANY)-[r]-(e) WHERE 'EVENT' IN labels(e) "
        "RETURN count(DISTINCT c) AS companyTotal, count(DISTINCT e) AS eventTotal",
        {}, timeout_seconds=300.0,
    )
    print(f"\n总计：直连事件的 COMPANY = {rows[0]['companyTotal']}，被连接的 EVENT = {rows[0]['eventTotal']}")

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp_company_event_list.json"),
              "w", encoding="utf-8") as f:
        json.dump(companies, f, ensure_ascii=False, indent=2)
    print("已保存: tmp_company_event_list.json")
finally:
    db.close()
