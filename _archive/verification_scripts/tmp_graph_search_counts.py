import json
import urllib.request
from collections import Counter

queries = [
    ('xugong', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=徐工&depth=2&layer=all&limit=500'),
    ('hengda', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=恒大&depth=2&layer=all&limit=500'),
]

summary = {}
for name, url in queries:
    result = {'url': url}
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.loads(r.read().decode('utf-8', errors='replace'))
    except Exception as e:
        result['error'] = f'{type(e).__name__}: {e}'
        summary[name] = result
        continue
    nodes = data.get('nodes', [])
    edges = data.get('edges', [])
    result['node_count'] = len(nodes)
    result['edge_count'] = len(edges)
    label_counts = Counter()
    for n in nodes:
        for lbl in n.get('labels', []):
            label_counts[lbl] += 1
    result['label_counts'] = dict(label_counts)
    # count how many nodes have a label in evidence layers according to graph_routes mapping
    result['has_event_label'] = sum(1 for n in nodes if any(lbl in ['Event','EVENT','SubEvent','SUB_EVENT','TIME','REGULATOR','Means'] for lbl in n.get('labels', [])))
    result['has_feature_label'] = sum(1 for n in nodes if any(lbl in ['Feature','RiskFeature','RiskFactor'] for lbl in n.get('labels', [])))
    result['has_regulation_label'] = sum(1 for n in nodes if any(lbl in ['Regulation','Law','Action','PartyWithResponsibility'] for lbl in n.get('labels', [])))
    result['first5_labels'] = [n.get('labels', []) for n in nodes[:5]]
    summary[name] = result

with open('tmp_graph_search_counts.json', 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print('OK')
