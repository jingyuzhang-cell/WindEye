import time
import urllib.request
import urllib.error

url = 'http://10.0.226.101:8001/api/v1/graph/data'
try:
    t0 = time.time()
    with urllib.request.urlopen(url, timeout=60) as r:
        body = r.read()
    t1 = time.time()
    print('STATUS', r.status)
    print('TIME_MS', int((t1 - t0) * 1000))
    print('LENGTH', len(body))
    sample = body[:1000].decode('utf-8', 'replace')
    print('SAMPLE:\n', sample)
except urllib.error.HTTPError as e:
    print('HTTP ERROR', e.code)
    try:
        print(e.read().decode('utf-8', 'replace'))
    except Exception:
        pass
except Exception as e:
    print('ERROR', type(e).__name__, e)
