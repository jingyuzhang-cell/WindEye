import json
import urllib.request
import urllib.parse
from collections import Counter

base = 'http://127.0.0.1:8002/api/v1/graph/search-all'
queries = [
    ('xugong', {'q': '徐工', 'depth': 2, 'layer': 'all', 'limit': 500}),
    ('hengda', {'q': '恒大', 'depth': 2, 'layer': 'all', 'limit': 500}),
]

summary = {}
for name, params in queries:
    url = base + '?' + urllib.parse.urlencode(params, encoding='utf-8', doseq=True)
    result = {'url': url}
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            content = r.read().decode('utf-8', errors='replace')
            data = json.loads(content)
    except Exception as e:
        result['error'] = f'{type(e).__name__}: {e}'
        summary[name] = result
        continue
    nodes = data.get('nodes', [])
    edges = data.get('edges', [])
    label_counts = Counter()
    for n in nodes:
        for lbl in n.get('labels', []):
            label_counts[lbl] += 1
    result.update({
        'node_count': len(nodes),
        'edge_count': len(edges),
        'label_counts': dict(label_counts),
        'has_event_label': sum(1 for n in nodes if any(lbl in ['Event','EVENT','SubEvent','SUB_EVENT','TIME','REGULATOR','Means'] for lbl in n.get('labels', []))),
        'has_feature_label': sum(1 for n in nodes if any(lbl in ['Feature','RiskFeature','RiskFactor'] for lbl in n.get('labels', []))),
        'has_regulation_label': sum(1 for n in nodes if any(lbl in ['Regulation','Law','Action','PartyWithResponsibility'] for lbl in n.get('labels', []))),
        'first5_labels': [n.get('labels', []) for n in nodes[:5]],
    })
    summary[name] = result

with open('tmp_graph_search_counts2.json', 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print('OK')
