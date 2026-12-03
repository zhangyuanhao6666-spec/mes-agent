import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:6006"


def post(path, body, token=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


print("1) 无 token 调 /chat")
code, body = post("/chat", {"question": "OP20 主轴转速"})
print("   ->", code, body.get("detail"))

print("2) 登录")
code, body = post("/login", {"username": "quality01", "password": "qa123"})
print("   ->", code, body.get("role"), body.get("name"))
token = body["token"]

print("3) 错误密码")
code, body = post("/login", {"username": "quality01", "password": "bad"})
print("   ->", code, body.get("detail"))

print("4) 带 token 提问")
code, body = post("/chat", {"question": "A型壳体 OP20 精铣工序的主轴转速是多少"}, token)
print("   ->", code, body.get("answer", "")[:60])
print("   引用:", [(c["doc_id"], c["page"]) for c in body.get("citations", [])])

print("5) 操作工角色（只能看 SOP/TRAINING）问 8D 类问题")
code, body2 = post("/login", {"username": "operator01", "password": "op123"})
tok2 = body2["token"]
code, body2 = post("/chat", {"question": "8D-2026-007 划痕不良的根本原因是什么"}, tok2)
print("   ->", code, body2.get("answer", "")[:80])
print("   引用:", [(c["doc_id"], c["page"]) for c in body2.get("citations", [])])
