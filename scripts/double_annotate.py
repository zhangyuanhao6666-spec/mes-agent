"""二次标注：用独立的一次 LLM 抽取复核自动生成的题目，输出分歧清单。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import csv
import pathlib
import re

from app.agent import llm

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "pack"
PAGE_RE = re.compile(r"<!--\s*page:(\d+)\s*-->")
NUM = re.compile(r"\d+(?:\.\d+)?")
NOISE = re.compile(r"DOC-[A-Z0-9\-]+|\bv\d+(?:\.\d+)?|\b20\d{2}[-/年]\d{1,2}(?:[-/月]\d{1,2})?|φ\d+")


def load(name):
    with open(ROOT / "03_eval" / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def pages_of(text):
    parts = PAGE_RE.split(text)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def nums(text):
    return set(NUM.findall(NOISE.sub(" ", text or "")))


qs = [q for q in load("eval_questions.csv") if q["notes"].startswith("自动出题：") and "#p" in q["expected_source"]]
man = {m["doc_id"]: m for m in load("docs_manifest.csv") if not m.get("effective_to")}

agree = disagree = 0
rows = []
for q in qs:
    did, pg = q["expected_source"].rsplit("#p", 1)
    m = man.get(did)
    if not m:
        continue
    page = pages_of((ROOT / m["file_path"]).read_text(encoding="utf-8")).get(int(pg), "")
    if not page.strip():
        continue
    prompt = (
        "下面是一份工艺文件的页面内容。请只依据这段内容回答问题，只输出答案本身（含单位），不要解释。\n\n"
        f"资料：\n{page[:1500]}\n\n问题：{q['question']}"
    )
    try:
        second = llm([{"role": "user", "content": prompt}], temperature=0.0, max_tokens=80).strip()
    except Exception as e:
        second = f"ERR {e}"
    same = nums(q["expected_answer"]) <= nums(second) or nums(second) <= nums(q["expected_answer"])
    if same:
        agree += 1
    else:
        disagree += 1
        rows.append((q["qid"], q["question"], q["expected_answer"], second, q["expected_source"]))

print(f"二次标注复核 {len(qs)} 题：一致 {agree}，分歧 {disagree}")
print("\n分歧清单（保留 expected，需人工复核）：")
for r in rows[:20]:
    print(f"  {r[0]} {r[1][:34]}\n     标注={r[2][:40]} | 复核={r[3][:40]} | {r[4]}")

out = ROOT / "03_eval" / "annotation_report.csv"
with open(out, "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["qid", "question", "expected", "second_pass", "source"])
    w.writerows(rows)
print(f"\n分歧明细：{out}")
