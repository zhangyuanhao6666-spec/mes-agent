import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import mes_sql

CASES = [
    "从未产生过任何报警的设备有几台",
    "不良数量超过 1000 件的工位有几个",
    "不良数量超过 500 件的工位有几个",
]
for q in CASES:
    r = mes_sql.run(q)
    if not r:
        print(f"{q} -> 无模板（会回退 LLM）")
        continue
    print(f"{q}\n  模板={r['template']}\n  答案={r['hint']}\n  SQL={r['sql'][:90]}")
