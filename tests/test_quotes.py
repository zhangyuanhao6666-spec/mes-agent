import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import ask

for q in ["A型壳体 OP20 精铣工序的主轴转速是多少", "近30天 A型壳体的划痕不良一共多少件"]:
    r = ask(q)
    print("Q:", q)
    print("  ANSWER:", r["answer"][:150])
    print("  REFUSED:", r["refused"], "| SQL:", (r["sql"] or "")[:60])
    for c in r["citations"]:
        print("  CITE:", c.get("kind"), c.get("doc_id"), "|", c.get("quote")[:100])
    print()
