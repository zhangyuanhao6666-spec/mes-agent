import json
import urllib.request

BASE = "http://127.0.0.1:6006"


def call(path, body=None, token=None):
    req = urllib.request.Request(
        BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})},
        method="GET" if body is None else "POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


tok = call("/login", {"username": "process01", "password": "pe123"})["token"]
call("/chat", {"question": "M3×8 螺钉的拧紧力矩是多少"}, tok)
items = call("/traces?limit=1", None, tok)["items"]
tid = items[0]["trace_id"]
d = call(f"/traces/{tid}", None, tok)
print(f"{tid}  total={d['total_ms']:.0f}ms  refused={d['refused']}  role={d['role']}")
for s in d["spans"]:
    print(f"  {s['span']:<12} {s['ms']:>8.1f}ms  meta={s['meta'].get('meta', {})}")
