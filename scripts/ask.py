import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sys
import traceback

from app.agent import ask

q = sys.argv[1] if len(sys.argv) > 1 else "A型壳体 OP40 现在的装配扭矩是多少？和上一版差多少"
try:
    r = ask(q)
    print("Q:", q)
    print("ANSWER:", r["answer"][:160])
    print("REFUSED:", r["refused"], "| UNSUP:", r["unsupported_numbers"], "| TOP:", r.get("top_score"))
    print("CIT:", [(c["doc_id"], c["page"]) for c in r["citations"]])
except Exception:
    traceback.print_exc()
