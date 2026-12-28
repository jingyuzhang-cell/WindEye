"""Quick test of SSE JSONP API response structure."""
import requests, json, re, sys

url = 'https://query.sse.com.cn/security/stock/queryCompanyBulletinNew.do'
headers = {
    'Referer': 'https://www.sse.com.cn/',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
}

test_cases = [
    # (label, params)
    ("no filters", {
        'jsonCallBack': 'jsonpCallback', 'isPagination': 'true',
        'pageHelp.pageSize': '25', 'pageHelp.pageNo': '1',
        'pageHelp.beginPage': '1', 'pageHelp.endPage': '1',
        'START_DATE': '', 'END_DATE': '', 'SECURITY_CODE': '',
        'TITLE': '', 'BULLETIN_TYPE': '', 'stockType': '',
    }),
    ("keyword=处罚", {
        'jsonCallBack': 'jsonpCallback', 'isPagination': 'true',
        'pageHelp.pageSize': '25', 'pageHelp.pageNo': '1',
        'pageHelp.beginPage': '1', 'pageHelp.endPage': '1',
        'START_DATE': '', 'END_DATE': '', 'SECURITY_CODE': '',
        'TITLE': '处罚', 'BULLETIN_TYPE': '', 'stockType': '',
    }),
    ("BULLETIN_TYPE filter", {
        'jsonCallBack': 'jsonpCallback', 'isPagination': 'true',
        'pageHelp.pageSize': '25', 'pageHelp.pageNo': '1',
        'pageHelp.beginPage': '1', 'pageHelp.endPage': '1',
        'START_DATE': '', 'END_DATE': '', 'SECURITY_CODE': '',
        'TITLE': '', 'BULLETIN_TYPE': '0108', 'stockType': '',
    }),
]

for label, params in test_cases:
    print(f"\n=== {label} ===")
    r = requests.get(url, params=params, headers=headers, timeout=20)
    print(f"Status: {r.status_code}")
    m = re.match(r"^\s*jsonpCallback\((.*)\)\s*;?\s*$", r.text, re.S)
    if not m:
        print(f"PARSE FAIL: {r.text[:300]}")
        continue
    payload = json.loads(m.group(1))
    ph = payload.get("pageHelp", {})
    total = ph.get("total", -1)
    data = ph.get("data", [])
    result = payload.get("result", [])
    rows = data or result or []
    print(f"total={total}, data_len={len(data)}, result_len={len(result)}, pageSize={ph.get('pageSize')}")
    if rows:
        r0 = rows[0]
        print(f"Keys: {list(r0.keys())}")
        # Show TITLE, BULLETIN_TYPE_DESC, SSEDATE, URL
        to_show = {k: r0.get(k) for k in ['TITLE', 'BULLETIN_TYPE_DESC', 'BULLETIN_TYPE', 'SSEDATE', 'URL', 'SECURITY_CODE'] if k in r0}
        print(f"Sample: {json.dumps(to_show, ensure_ascii=False, default=str)}")
    else:
        print("EMPTY - no rows returned")
        # Show key payload fields
        print(f"Payload keys: {list(payload.keys())}")
        if "message" in payload:
            print(f"Message: {payload['message']}")

print("\nDone.")
