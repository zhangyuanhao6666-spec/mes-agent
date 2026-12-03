"""在线验证链路追踪：登录 → 提问 → 拉 /traces 与 span 明细。"""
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


tok = call("/login", {"username": "quality01", "password": "qa123"})["token"]

QUESTIONS = [
    "A型壳体 OP20 精铣工序的主轴转速是多少",
    "从未产生过任何报警的设备有几台",
]
for q in QUESTIONS:
    r = call("/chat", {"question": q}, tok)
    print(f"Q: {q[:28]} -> {r['answer'][:46]}")
    print(f"   trace_id={r.get('trace_id')} refused={r['refused']}")

traces = call("/traces?limit=3", None, tok)["items"]
print(f"\n最近 {len(traces)} 次调用：")
for t in traces:
    print(f"  {t['trace_id']}  {t['total_ms']:>7.0f}ms  {t['role']:<8} refused={t['refused']}  {t['question'][:26]}")

tid = traces[0]["trace_id"]
detail = call(f"/traces/{tid}", None, tok)
print(f"\ntrace {tid} 的 span：")
for s in detail["spans"]:
    meta = s["meta"] or {}
    inner = meta.get("meta", {})
    print(f"  {s['span']:<12} {s['ms']:>8.1f}ms  {inner}")
