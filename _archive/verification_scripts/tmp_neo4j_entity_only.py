# -*- coding: utf-8 -*-
"""查看仅 Entity 标签且无名称字段的节点示例属性值。"""
import asyncio
import json

from neo4j import AsyncGraphDatabase

URI = "neo4j://127.0.0.1:7687"
USER = "neo4j"
PASSWORD = "221221221"

SPECIFIC_LABELS = [
    'COMPANY', 'Company', 'PERSON', 'EVENT', 'Event', 'SUB_EVENT', 'TIME',
    'SECURITY', 'PFUND', 'PFCOMPANY', 'REGULATOR', 'Institution',
    'RiskFeature', 'RiskFactor', 'Action', 'Regulation', 'Law', 'Actor', 'Account',
    'Means', 'AdvantageHolder', 'DisadvantageHolder', 'Influence', 'Advantage',
    'Chapter', 'Section', 'Responsibility', 'PartyWithResponsibility',
    'RegulatoryAuthority', 'Restriction', 'PunishmentMeasure', 'Punishment',
    'Violation', 'Title', 'EntityAlias',
]
cond = " OR ".join([f"'{l}' IN labels(n)" for l in SPECIFIC_LABELS])
NAME_FIELDS = ['COMPANY_NM', 'PERSON_NM', 'SECURITY_NM', 'REGULATOR_NM', 'name', 'title',
               'text', 'e_text', 'factor_nm', 'feature_nm', 'canonical_name', 'alias', 'aliases']
name_cond = " OR ".join([f"n.`{f}` IS NOT NULL" for f in NAME_FIELDS])


async def main():
    driver = AsyncGraphDatabase.driver(URI, auth=(USER, PASSWORD))
    await driver.verify_connectivity()
    async with driver.session() as session:
        res = await session.run(
            f"MATCH (n) WHERE size(labels(n)) > 0 AND NOT ({cond}) AND NOT ({name_cond}) "
            "RETURN labels(n) AS ls, keys(n) AS props, elementId(n) AS eid LIMIT 8"
        )
        rows = []
        async for r in res:
            props = r["props"]
            vals = {}
            for p in props[:12]:
                rec = await session.run(
                    "MATCH (n) WHERE elementId(n)=$eid RETURN toString(n[$p]) AS v LIMIT 1",
                    eid=r["eid"], p=p,
                )
                async for rr in rec:
                    v = rr["v"]
                    vals[p] = (v[:80] + '…') if v and len(v) > 80 else v
            rows.append({"labels": r["ls"], "props": props, "values": vals})
    await driver.close()
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
