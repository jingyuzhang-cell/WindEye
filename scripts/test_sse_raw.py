"""Connect to SSE endpoint and log all events."""
import requests, json, time

url = "http://localhost:8002/api/v1/pipeline/crawl/run"
payload = {
    "mode": "quick",
    "data_type": "risk_event",
    "sources": ["sse"],
    "max_pages": 1,
    "max_files": 2,
}
headers = {
    "Content-Type": "application/json",
    "X-WindEye-Dev-Auth": "true",
}

print("Connecting to SSE...")
response = requests.post(url, json=payload, headers=headers, stream=True, timeout=180)

event_count = 0
for line in response.iter_lines(decode_unicode=True):
    if line:
        print(f"[{event_count}] {line}")
        event_count += 1
        if event_count >= 40:
            print("... (truncated)")
            break

print(f"Total lines: {event_count}")
