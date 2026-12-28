import os
import json
from backend.core.database import Neo4jClient

client = Neo4jClient.from_env()

queries = [
    {
        'keyword': '徐工',
        'label_prop': ['COMPANY_NM', 'name', 'title'],
    },
    {
        'keyword': '恒大',
        'label_prop': ['COMPANY_NM', 'name', 'title'],
    },
]

results = {}
for entry in queries:
    kw = entry['keyword']
    q = '''
MATCH (center)
WHERE any(prop IN $props WHERE coalesce(center[prop], '') CONTAINS $kw)
  AND any(lbl IN labels(center) WHERE lbl IN ['Entity','COMPANY','NODE'])
WITH center, size([(center)--() | 1]) AS deg
RETURN elementId(center) AS id, labels(center) AS labels,
       center.COMPANY_NM AS company_nm, center.name AS name, center.title AS title,
       deg
ORDER BY deg DESC
LIMIT 10
'''
    rows = client.execute_read(q, {'props': entry['label_prop'], 'kw': kw})
    out = []
    for row in rows:
        center_id = row['id']
        neighbors = client.execute_read(
            '''
MATCH (c) WHERE elementId(c) = $cid
MATCH (c)-[r]-(nbr)
RETURN elementId(nbr) AS nid, labels(nbr) AS labels, nbr.COMPANY_NM AS company_nm,
       nbr.name AS name, nbr.title AS title, type(r) AS rel, count(*) AS rel_count
LIMIT 50
''', {'cid': center_id}
        )
        out.append({
            'center': row,
            'neighbors': neighbors,
            'neighbor_count': len(neighbors),
        })
    results[kw] = out

with open('tmp_graph_center_info.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
print('done')
