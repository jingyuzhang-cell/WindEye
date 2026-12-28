"""Test SSE progress events by connecting to the crawl endpoint."""
import requests
import json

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

print("Connecting to SSE endpoint...")
response = requests.post(url, json=payload, headers=headers, stream=True, timeout=300)

event_count = 0
for line in response.iter_lines(decode_unicode=True):
    if line:
        print(line)
        event_count += 1
        if event_count > 30:  # Limit output
            print("... (truncated)")
            break

print(f"\nTotal SSE lines received: {event_count}")
