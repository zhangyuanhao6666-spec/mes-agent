"""在真实公开数据（SECOM）上跑 8 道题，检验模板覆盖不到时 LLM 兜底 NL2SQL 的能力。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import csv
import pathlib
import re

from app.agent import ask

NUM = re.compile(r"\d+(?:\.\d+)?")
ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "pack" / "03_eval" / "eval_secom.csv"

rows = list(csv.DictReader(open(ROOT, encoding="utf-8-sig")))
ok = 0
for q in rows:
    r = ask(q["question"], use_sql=True)
    ans = r["answer"]
    exp_nums = set(NUM.findall(q["expected_answer"]))
    got = exp_nums & set(NUM.findall(ans))
    good = bool(exp_nums) and got == exp_nums
    ok += good
    print(f"{q['qid']} {'PASS' if good else 'FAIL'} {q['question'][:30]}")
    print(f"    期望 {q['expected_answer'][:40]} | 实际 {ans[:60]}")
    print(f"    SQL 来源 {r.get('sql_source')}")
print(f"\nSECOM 真实数据：{ok}/{len(rows)} 正确（模板未覆盖，全部由 LLM 生成 SQL）")
