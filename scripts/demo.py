"""2 分钟演示脚本：权限 → 越权 → 切角色 → 引用 → 拒答 → 链路追踪。

用法：python demo.py
依赖：本机 API 已启动（默认 http://127.0.0.1:6006）
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:6006"
W = 64

C = {
    "reset": "\033[0m", "dim": "\033[2m", "bold": "\033[1m",
    "blue": "\033[38;5;68m", "green": "\033[38;5;71m", "red": "\033[38;5;131m",
    "yellow": "\033[38;5;179m", "grey": "\033[38;5;245m", "cyan": "\033[38;5;73m",
}


def c(color, text):
    return C[color] + str(text) + C["reset"]


def display_len(s):
    return sum(2 if ord(ch) > 127 else 1 for ch in s)


def title(text, num=None):
    time.sleep(1.1)
    print()
    print(c("blue", "+" + "-" * (W - 2) + "+"))
    label = "%d. %s" % (num, text) if num else text
    pad = W - 4 - display_len(label)
    print(c("blue", "| ") + c("bold", label) + " " * max(0, pad) + c("blue", " |"))
    print(c("blue", "+" + "-" * (W - 2) + "+"))


def wrap(text, width=W - 4, indent="  "):
    lines, cur, cur_len = [], "", 0
    for ch in text:
        n = 2 if ord(ch) > 127 else 1
        if cur_len + n > width:
            lines.append(indent + cur)
            cur, cur_len = "", 0
        cur += ch
        cur_len += n
    if cur:
        lines.append(indent + cur)
    return "\n".join(lines)


def call(path, body=None, token=None, timeout=180):
    req = urllib.request.Request(
        BASE + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 **({"Authorization": "Bearer " + token} if token else {})},
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP %d: %s" % (e.code, e.read().decode()[:120]))


def login(user, pw):
    d = call("/login", {"username": user, "password": pw})
    print(c("grey", "  登录：%s（角色 %s）" % (d["name"], d["role"])))
    return d["token"], d["role"]


def ask(token, question):
    print()
    print(c("cyan", "  问：") + c("bold", question))
    t0 = time.time()
    r = call("/chat", {"question": question}, token)
    dur = (time.time() - t0) * 1000
    tag = c("red", "拒答") if r["refused"] else c("green", "回答")
    tid = r.get("trace_id", "-")
    print(c("grey", "  [") + tag + c("grey", "  %dms  trace=%s]" % (dur, tid)))
    print(wrap(r["answer"]))
    docs = [x for x in (r.get("citations") or []) if x.get("kind", "doc") == "doc"]
    if docs:
        cits = "、".join("%s v%s p%d" % (x["doc_id"], x.get("version", ""), x["page"]) for x in docs)
        print(c("grey", "  引用：") + c("blue", cits))
    time.sleep(0.8)
    return r


def show_spans(trace_id, token):
    d = call("/traces/" + trace_id, None, token)
    spans = d["spans"]
    total = max(d["total_ms"], 1)
    print()
    print(c("grey", "  链路追踪 %s（总 %.0fms）" % (trace_id, d["total_ms"])))
    for s in spans:
        meta = (s["meta"] or {}).get("meta", {})
        bar = "#" * max(1, int(s["ms"] / total * 28))
        name = "%-11s" % s["span"]
        ms = "%8.1fms" % s["ms"]
        pct = "%5.1f%%  %s" % (s["ms"] / total * 100, meta)
        print("  " + c("cyan", name) + " " + c("yellow", ms) + " " + c("blue", bar) + " " + c("grey", pct))
    gen = next((s["ms"] for s in spans if s["span"] == "llm_answer"), 0)
    if gen:
        fast = sum(s["ms"] for s in spans if s["span"] in ("search", "rerank"))
        print(c("grey", "  → 生成占 %.0f%%，检索与重排仅占 %.0f%%" % (gen / total * 100, fast / total * 100)))


def main():
    time.sleep(0.6)
    print()
    print(c("blue", "=" * W))
    print(c("bold", "  MES 工艺知识 Agent | 端到端演示"))
    print(c("grey", "  可溯源问答 | 版本治理 | 角色权限 | 链路追踪"))
    print(c("blue", "=" * W))

    health = call("/healthz")
    print(c("grey", "  健康检查：" + json.dumps(health, ensure_ascii=False)))

    title("操作工问 8D 问题：应被权限拦截", 1)
    tok_op, _ = login("operator01", "op123")
    ask(tok_op, "8D-2026-007 划痕不良的根本原因是什么")

    title("切换到质量角色：同一问题正常回答并带引用", 2)
    tok_qa, _ = login("quality01", "qa123")
    r2 = ask(tok_qa, "8D-2026-007 划痕不良的根本原因是什么")

    title("参数题：答最新版本，并给出页码引用", 3)
    ask(tok_qa, "A型壳体 OP40 装配时 M3×8 螺钉的拧紧力矩是多少")

    title("资料没有的内容：拒答而不是编造", 4)
    ask(tok_qa, "B型支架的盐雾试验时长是多少小时")

    title("统计题：走参数化 SQL 模板（不是 NL2SQL）", 5)
    r5 = ask(tok_qa, "从未产生过任何报警的设备有几台")
    if r5.get("sql"):
        print(c("grey", "  模板 SQL：" + r5["sql"][:118]))
    if r5.get("trace_id"):
        show_spans(r5["trace_id"], tok_qa)

    if r2.get("trace_id"):
        title("文档问答的耗时分布", 6)
        show_spans(r2["trace_id"], tok_qa)

    title("审计日志：每次问答可追溯", 7)
    for t in call("/traces?limit=3", None, tok_qa)["items"]:
        flag = c("red", "拒") if t["refused"] else c("green", "答")
        print("  " + c("grey", t["ts"][:19]) + "  " + flag + "  %7.0fms  " % t["total_ms"]
              + c("grey", "%-9s" % t["role"]) + " " + t["question"][:32])

    print()
    print(c("blue", "=" * W))
    print(c("green", "  演示结束：权限、引用、拒答、模板 SQL、链路追踪全部可用"))
    print(c("blue", "=" * W))
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
