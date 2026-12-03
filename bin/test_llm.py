import json
import sys
import urllib.request

payload = {
    "model": "qwen2.5-7b",
    "messages": [{"role": "user", "content": "一句话说明什么是工艺路线"}],
    "max_tokens": 80,
    "temperature": 0.2,
}
req = urllib.request.Request(
    "http://127.0.0.1:8000/v1/chat/completions",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(req, timeout=90) as r:
        d = json.load(r)
    print("ANSWER:", d["choices"][0]["message"]["content"])
    print("usage:", d["usage"])
except Exception as e:
    print("FAIL:", type(e).__name__, str(e)[:200])
    sys.exit(1)
