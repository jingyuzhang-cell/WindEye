import os
import json
from backend.core.database import Neo4jClient

labels = {
    'Event': ['Event', 'EVENT', 'SubEvent', 'SUB_EVENT', 'TIME', 'REGULATOR', 'Means'],
    'Feature': ['Feature', 'RiskFeature', 'RiskFactor'],
    'Regulation': ['Regulation', 'Law', 'Action', 'PartyWithResponsibility'],
}

try:
    client = Neo4jClient.from_env()
    print('NEO4J_URI', os.getenv('NEO4J_URI', 'bolt://localhost:7687'))
    print('NEO4J_USER', os.getenv('NEO4J_USER') or os.getenv('NEO4J_USERNAME'))
    print('NEO4J_DB', os.getenv('NEO4J_DATABASE', 'neo4j'))
    client.verify_connectivity()
    print('CONNECTIVITY: OK')
except Exception as e:
    print('CONNECTIVITY_ERR', type(e).__name__, e)
    raise

summary = {}
for layer, layer_labels in labels.items():
    q = 'MATCH (n) WHERE any(lbl IN labels(n) WHERE lbl IN $labels) RETURN count(n) AS c'
    res = client.execute_read(q, {'labels': layer_labels})
    summary[layer] = res[0]['c'] if res else 0

# also count entity/company nodes
res = client.execute_read('MATCH (n) WHERE any(lbl IN labels(n) WHERE lbl IN ["Entity","COMPANY","NODE"]) RETURN count(n) AS c')
summary['EntityCompanyNode'] = res[0]['c'] if res else 0

# count relationships between COMPANY/Entity and evidence layers
for layer, layer_labels in labels.items():
    q = '''
        MATCH (a)
        WHERE any(lbl IN labels(a) WHERE lbl IN ['Entity','COMPANY','NODE'])
        MATCH (b)
        WHERE any(lbl IN labels(b) WHERE lbl IN $labels)
        MATCH (a)-[r]-(b)
        RETURN count(DISTINCT r) AS rel_count, count(DISTINCT a) AS a_count, count(DISTINCT b) AS b_count
    '''
    res = client.execute_read(q, {'labels': layer_labels})
    summary[f'entity_to_{layer}_rels'] = res[0] if res else {'rel_count': 0, 'a_count': 0, 'b_count': 0}

# search sample centers for 徐工 and 恒大 by partial name on Entity/COMPANY
for keyword in ['徐工', '恒大']:
    q = '''
        MATCH (n)
        WHERE any(lbl IN labels(n) WHERE lbl IN ['Entity','COMPANY','NODE'])
          AND (coalesce(n.COMPANY_NM, '') CONTAINS $kw OR coalesce(n.name, '') CONTAINS $kw OR coalesce(n.title, '') CONTAINS $kw)
        RETURN count(n) AS c, collect(distinct labels(n))[0..20] AS sample_labels
        LIMIT 1
    '''
    res = client.execute_read(q, {'kw': keyword})
    summary[f'center_count_{keyword}'] = res[0] if res else {'c': 0, 'sample_labels': []}

with open('tmp_db_inspect.json', 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print('WRITTEN tmp_db_inspect.json')
