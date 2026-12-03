import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import ask

CASES = [
    ("Q001", "A型壳体 OP20 精铣工序的主轴转速是多少", "8000"),
    ("Q019", "A型壳体 OP40 现在的装配扭矩是多少？和上一版差多少", "2.5"),
    ("Q037", "近30天（2026-10-27 起）A型壳体的划痕不良一共多少件", "8"),
    ("Q049", "B型支架的盐雾试验时长是多少小时", None),
]

for qid, q, key in CASES:
    r = ask(q)
    print(f"[{qid}] {q[:32]}")
    print(f"   answer : {r['answer'][:110]}")
    print(f"   refused: {r['refused']} | cit: {[(c['doc_id'], c['page']) for c in r['citations']]}")
    print(f"   top4   : {[(e['doc_id'], e['page']) for e in r['evidence'][:4]]}")
    print(f"   sql    : {str(r['sql'])[:100]} | rows: {r['sql_rows']} | err: {str(r['sql_error'])[:60]}")
    print(f"   unsup  : {r['unsupported_numbers']} | {r['latency_ms']}ms")
    print()
