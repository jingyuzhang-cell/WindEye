import json
import urllib.request
from collections import Counter

queries = [
    ('徐工', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=徐工&depth=2&layer=all&limit=500'),
    ('恒大', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=恒大&depth=2&layer=all&limit=500'),
]

summary = {}

for name, url in queries:
    result = {'url': url, 'nodes': 0, 'edges': 0, 'label_counts': {}, 'top_label_combos': [], 'first5_labels': []}
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.loads(r.read().decode('utf-8', errors='replace'))
    except Exception as e:
        result['error'] = f"{type(e).__name__}: {e}"
        summary[name] = result
        continue
    nodes = data.get('nodes', [])
    edges = data.get('edges', [])
    result['nodes'] = len(nodes)
    result['edges'] = len(edges)
    label_counts = Counter()
    combo_counts = Counter()
    for n in nodes:
        labels = tuple(n.get('labels', []))
        combo_counts[labels] += 1
        for lbl in labels:
            label_counts[lbl] += 1
    result['label_counts'] = dict(label_counts)
    result['top_label_combos'] = [(list(k), v) for k, v in combo_counts.most_common(20)]
    result['first5_labels'] = [n.get('labels', []) for n in nodes[:5]]
    summary[name] = result

with open('tmp_graph_search_summary.json', 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print('SUMMARY_WRITTEN')
