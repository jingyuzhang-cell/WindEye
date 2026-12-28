import json
import urllib.request
import urllib.error

url = 'http://127.0.0.1:8002/api/v1/graph/search-all'
payload = {
    'query': '徐工',
    'layer': 'all',
    'depth': 2,
    'limit': 100,
    'nodeLimit': 1000,
    'layerWhitelist': ['Subject', 'Event', 'Feature', 'Regulation'],
    'relationWhitelist': [],
    'includeProperties': True,
    'outputFormat': 'subgraph',
    'deduplicate': True,
    'responseMode': 'full',
    'traversalMode': 'cascade',
}

data = json.dumps(payload).encode('utf-8')
req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
try:
    with urllib.request.urlopen(req, timeout=20) as r:
        print('OK', r.status)
        print(r.read(20000).decode('utf-8', errors='replace'))
except urllib.error.HTTPError as e:
    print('HTTP', e.code)
    print(e.read(20000).decode('utf-8', errors='replace'))
except Exception as e:
    print('ERR', type(e).__name__, e)
