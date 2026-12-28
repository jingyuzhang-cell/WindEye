# -*- coding: utf-8 -*-
"""分析为何部分节点名称退化为 ID：只带通用标签（Entity/NODE）的节点属性分布。"""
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

NAME_FIELDS = [
    'COMPANY_NM', 'PERSON_NM', 'SECURITY_NM', 'REGULATOR_NM',
    'name', 'title', 'text', 'e_text', 'factor_nm', 'feature_nm',
    'canonical_name', 'alias', 'aliases', 'label', 'content', 'definition',
]


async def main():
    driver = AsyncGraphDatabase.driver(URI, auth=(USER, PASSWORD))
    await driver.verify_connectivity()
    async with driver.session() as session:
        # 1) 报告中出现过的具体 ID
        sample_ids = [
            '4:a33932a8-3530-4bd7-bb14-ce721f494adf:1547290',
            '4:a33932a8-3530-4bd7-bb14-ce721f494adf:10164',
            '4:a33932a8-3530-4bd7-bb14-ce721f494adf:10173',
        ]
        samples = []
        for nid in sample_ids:
            res = await session.run(
                "MATCH (n) WHERE elementId(n) = $id OR n.id = $id RETURN labels(n) AS labels, keys(n) AS props LIMIT 1",
                id=nid,
            )
            rec = None
            async for r in res:
                rec = r
            if rec:
                samples.append({"id": nid, "labels": rec["labels"], "props": rec["props"]})

        # 2) 只带通用标签（Entity/NODE）的节点：数量 + 各名称字段覆盖率
        cond = " OR ".join([f"'{l}' IN labels(n)" for l in SPECIFIC_LABELS])
        res = await session.run(
            f"MATCH (n) WHERE size(labels(n)) > 0 AND NOT ({cond}) "
            "RETURN count(n) AS cnt"
        )
        async for r in res:
            generic_count = r["cnt"]

        field_counts = {}
        for f in NAME_FIELDS:
            res = await session.run(
                f"MATCH (n) WHERE size(labels(n)) > 0 AND NOT ({cond}) "
                f"AND (n.`{f}` IS NOT NULL) RETURN count(n) AS cnt"
            )
            async for r in res:
                field_counts[f] = r["cnt"]

        # 3) 通用标签节点按标签组合分组 Top
        res = await session.run(
            f"MATCH (n) WHERE size(labels(n)) > 0 AND NOT ({cond}) "
            "RETURN labels(n) AS ls, count(*) AS cnt ORDER BY cnt DESC LIMIT 10"
        )
        label_combos = [{"labels": r["ls"], "count": r["cnt"]} async for r in res]

        # 4) 全库：有名称字段但没有任何具体标签的节点示例（看真实属性）
        res = await session.run(
            f"MATCH (n) WHERE size(labels(n)) > 0 AND NOT ({cond}) "
            "AND (n.name IS NOT NULL OR n.title IS NOT NULL OR n.text IS NOT NULL) "
            "RETURN labels(n) AS ls, keys(n) AS props LIMIT 5"
        )
        examples = [{"labels": r["ls"], "props": r["props"]} async for r in res]

    await driver.close()
    out = {
        "sample_ids": samples,
        "generic_only_nodes": generic_count,
        "name_field_coverage": field_counts,
        "label_combos": label_combos,
        "examples_with_name_fields": examples,
    }
    with open("tmp_neo4j_generic_nodes.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
