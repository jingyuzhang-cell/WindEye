# -*- coding: utf-8 -*-
"""Enumerate all node labels + property keys and relationship types in Neo4j."""
import asyncio
import json
from collections import defaultdict

from neo4j import AsyncGraphDatabase

URI = "neo4j://127.0.0.1:7687"
USER = "neo4j"
PASSWORD = "221221221"


async def main():
    driver = AsyncGraphDatabase.driver(URI, auth=(USER, PASSWORD))
    await driver.verify_connectivity()

    async with driver.session() as session:
        # ── node labels + counts ──
        label_counts = {}
        res = await session.run("MATCH (n) UNWIND labels(n) AS l RETURN l, count(*) AS cnt ORDER BY cnt DESC")
        async for rec in res:
            label_counts[rec["l"]] = rec["cnt"]

        # ── label -> property keys (schema-level) ──
        label_props = defaultdict(set)
        res = await session.run(
            "CALL db.schema.nodeTypeProperties() YIELD nodeLabels, propertyName "
            "RETURN nodeLabels, propertyName"
        )
        async for rec in res:
            for lab in rec["nodeLabels"]:
                label_props[lab].add(rec["propertyName"])

        # ── relationship types + counts ──
        rel_counts = {}
        res = await session.run(
            "CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType"
        )
        rel_types = [rec["relationshipType"] async for rec in res]
        for rt in rel_types:
            res2 = await session.run(
                "MATCH ()-[r:`" + rt.replace("`", "") + "`]->() RETURN count(r) AS cnt"
            )
            async for rec2 in res2:
                rel_counts[rt] = rec2["cnt"]

        # ── relationship type -> property keys ──
        rel_props = defaultdict(set)
        res = await session.run(
            "CALL db.schema.relTypeProperties() YIELD relType, propertyName RETURN relType, propertyName"
        )
        async for rec in res:
            rel_props[rec["relType"]].add(rec["propertyName"])

    await driver.close()

    out = {
        "node_labels": {
            lab: {"count": label_counts.get(lab, 0), "properties": sorted(label_props.get(lab, []))}
            for lab in sorted(label_counts, key=lambda l: -label_counts[l])
        },
        "relationship_types": {
            rt: {"count": rel_counts.get(rt, 0), "properties": sorted(rel_props.get(rt, []))}
            for rt in sorted(rel_counts, key=lambda r: -rel_counts[r])
        },
    }
    with open("tmp_neo4j_schema_stats.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
