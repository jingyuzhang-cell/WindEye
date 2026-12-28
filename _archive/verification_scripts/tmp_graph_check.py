import json
import urllib.request
import urllib.error

for url in [
    'http://127.0.0.1:8002/api/v1/graph/data?limit=1',
    'http://127.0.0.1:8002/api/v1/graph/search-all?q=%E5%BE%90%E5%B7%A5&depth=2&layer=all&limit=500',
    'http://127.0.0.1:8002/api/v1/graph/search-all?q=%E6%81%92%E5%A4%A7&depth=2&layer=all&limit=500',
    'http://127.0.0.1:8002/api/v1/graph/search-all?q=%E6%81%92%E5%A4%A7&depth=2&layer=all&limit=1000',
]:
    print('\nURL:', url)
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=20) as r:
            content = r.read(10000).decode('utf-8', errors='replace')
            print('HTTP', r.status)
            print(content[:3000])
    except urllib.error.HTTPError as e:
        print('HTTPERR', e.code)
        print(e.read(3000).decode('utf-8', errors='replace'))
    except Exception as e:
        print('ERR', type(e).__name__, e)
