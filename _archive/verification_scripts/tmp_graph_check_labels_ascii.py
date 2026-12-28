import json
import urllib.request
from collections import Counter

queries = [
    ('xugong', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=徐工&depth=2&layer=all&limit=500'),
    ('hengda', 'http://127.0.0.1:8002/api/v1/graph/search-all?q=恒大&depth=2&layer=all&limit=500'),
]

for name, url in queries:
    print('---', name)
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            data = json.loads(r.read().decode('utf-8', errors='replace'))
    except Exception as e:
        print('ERR', type(e).__name__, e)
        continue
    nodes = data.get('nodes', [])
    edges = data.get('edges', [])
    print('node count', len(nodes), 'edge count', len(edges))
    label_counts = Counter()
    combo_counts = Counter()
    for n in nodes:
        labels = tuple(n.get('labels', []))
        combo_counts[labels] += 1
        for lbl in labels:
            label_counts[lbl] += 1
    print('top label combos:', combo_counts.most_common(10))
    print('top labels:', label_counts.most_common(20))
    print('first 5 node labels:', [n.get('labels', []) for n in nodes[:5]])
    print()