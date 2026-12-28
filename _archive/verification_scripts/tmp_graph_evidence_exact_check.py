import json
from backend.core.database import Neo4jClient

client = Neo4jClient.from_env()

entities = [
    '徐工集团工程机械股份有限公司',
    '恒大集团',
]
results = {}
for name in entities:
    rows = client.execute_read(
        '''
MATCH (center)
WHERE coalesce(center.COMPANY_NM, '') = $name
   OR coalesce(center.name, '') = $name
   OR coalesce(center.title, '') = $name
RETURN elementId(center) AS id, labels(center) AS labels, center.COMPANY_NM AS company_nm,
       center.name AS name, center.title AS title
LIMIT 5
''', {'name': name})
    centers = []
    for row in rows:
        cid = row['id']
        neighbor_counts = client.execute_read(
            '''
MATCH (c) WHERE elementId(c) = $cid
MATCH (c)-[r]-(nbr)
RETURN [lbl IN labels(nbr) | lbl] AS labels, count(DISTINCT nbr) AS cnt
LIMIT 200
''', {'cid': cid})
        evidence_counts = client.execute_read(
            '''
MATCH (c) WHERE elementId(c) = $cid
MATCH (c)-[r]-(nbr)
WHERE any(lbl IN labels(nbr) WHERE lbl IN $evidence_labels)
RETURN count(DISTINCT nbr) AS evidence_cnt
''', {'cid': cid, 'evidence_labels': [
                'Event', 'EVENT', 'SubEvent', 'SUB_EVENT', 'TIME', 'REGULATOR', 'Means',
                'Feature', 'RiskFeature', 'RiskFactor', 'AdvantageHolder', 'Influence', 'DisadvantageHolder', 'Advantage',
                'Regulation', 'Law', 'Action', 'PartyWithResponsibility', 'Chapter', 'Section', 'Responsibility', 'RegulatoryAuthority', 'Restriction', 'PunishmentMeasure', 'Punishment', 'Violation', 'Title'
            ]})
        centers.append({
            'center': row,
            'neighbor_distinct_labels': neighbor_counts,
            'direct_evidence_count': evidence_counts[0]['evidence_cnt'] if evidence_counts else 0,
        })
    results[name] = centers
with open('tmp_graph_evidence_exact_check.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
print('done')
