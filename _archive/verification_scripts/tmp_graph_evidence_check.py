import json
from backend.core.database import Neo4jClient

client = Neo4jClient.from_env()
keywords = ['徐工', '恒大']
evidence_labels = [
    'Event', 'EVENT', 'SubEvent', 'SUB_EVENT', 'TIME', 'REGULATOR', 'Means',
    'Feature', 'RiskFeature', 'RiskFactor', 'AdvantageHolder', 'Influence', 'DisadvantageHolder', 'Advantage',
    'Regulation', 'Law', 'Action', 'PartyWithResponsibility', 'Chapter', 'Section', 'Responsibility', 'RegulatoryAuthority', 'Restriction', 'PunishmentMeasure', 'Punishment', 'Violation', 'Title'
]

results = {}
for kw in keywords:
    rows = client.execute_read(
        '''
MATCH (center)
WHERE any(prop IN ['COMPANY_NM', 'name', 'title'] WHERE coalesce(center[prop], '') CONTAINS $kw)
  AND any(lbl IN labels(center) WHERE lbl IN ['Entity','COMPANY','NODE'])
RETURN elementId(center) AS id, labels(center) AS labels, center.COMPANY_NM AS company_nm,
       center.name AS name, center.title AS title
LIMIT 20
''', {'kw': kw})
    centers = []
    for row in rows:
        cid = row['id']
        direct_evidence = client.execute_read(
            '''
MATCH (c) WHERE elementId(c) = $cid
MATCH (c)-[]-(nbr)
WHERE any(lbl IN labels(nbr) WHERE lbl IN $evidence_labels)
RETURN count(DISTINCT nbr) AS direct_evidence_count
''', {'cid': cid, 'evidence_labels': evidence_labels})
        two_hop_evidence = client.execute_read(
            '''
MATCH (c) WHERE elementId(c) = $cid
MATCH (c)-[*1..2]-(nbr)
WHERE any(lbl IN labels(nbr) WHERE lbl IN $evidence_labels)
RETURN count(DISTINCT nbr) AS two_hop_evidence_count
''', {'cid': cid, 'evidence_labels': evidence_labels})
        centers.append({
            'center': row,
            'direct_evidence_count': direct_evidence[0]['direct_evidence_count'] if direct_evidence else 0,
            'two_hop_evidence_count': two_hop_evidence[0]['two_hop_evidence_count'] if two_hop_evidence else 0,
        })
    results[kw] = centers
with open('tmp_graph_evidence_check.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
print('done')
