import json
import urllib.request

q = "A型壳体 OP20 精铣工序的主轴转速是多少"
req = urllib.request.Request("http://127.0.0.1:6006/chat",
                             data=json.dumps({"question": q, "user_id": "test"}).encode(),
                             headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=120) as r:
    d = json.load(r)
print("ANSWER:", d["answer"])
print("REFUSED:", d["refused"])
print("CIT:", [(c["doc_id"], c["page"]) for c in d["citations"]])
print("LATENCY:", d["latency_ms"], "ms")
print("UNSUP:", d["unsupported_numbers"])
