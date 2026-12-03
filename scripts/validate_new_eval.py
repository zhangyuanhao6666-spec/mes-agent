"""校验新评测集：SQL 能否执行、答案数值是否能在被引页找到。"""
import csv
import os
import pathlib
import re
import sys

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "pack"
DSN = os.environ.get("PGDSN", "host=127.0.0.1 dbname=mesagent user=postgres password=mesagent")
PAGE_RE = re.compile(r"<!--\s*page:(\d+)\s*-->")
NUM = re.compile(r"\d+(?:\.\d+)?")
NOISE = re.compile(
    r"DOC-[A-Z0-9\-]+|8D-\d{4}-\d{3}|ECN-\d{4}-\d{3}|ALM-\d{4}|LOT-\d{4}-\d{4}|RC-\d{2}"
    r"|\bv\d+(?:\.\d+)?|\b20\d{2}[-/年]\d{1,2}(?:[-/月]\d{1,2})?"
)


def load(name):
    with open(ROOT / "03_eval" / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def numbers(text):
    return set(NUM.findall(NOISE.sub(" ", text or "")))


def pages_of(text):
    parts = PAGE_RE.split(text)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


qs = load("eval_questions.csv")
rows_man = load("docs_manifest.csv")
man = {}
for m in rows_man:
    key = (m["doc_id"], m["version"])
    man[key] = m
    if not m.get("effective_to"):
        man.setdefault(m["doc_id"], m)
        man[m["doc_id"]] = m  # 现行版本

sql_ok = sql_bad = 0
doc_ok = doc_bad = 0
bad_rows = []

conn = psycopg.connect(DSN, autocommit=True)
for q in qs:
    src = (q["expected_source"] or "").strip()
    if q["qtype"] == "doc_db":
        sql = src[4:].strip() if src.upper().startswith("SQL:") else src
        try:
            rows = conn.execute(sql).fetchall()
        except Exception as e:
            sql_bad += 1
            bad_rows.append((q["qid"], "SQL 失败", str(e)[:80]))
            continue
        flat = " ".join(" ".join(str(c) for c in r) for r in rows)
        miss = {n for n in numbers(q["expected_answer"]) if n not in flat}
        if miss:
            sql_bad += 1
            bad_rows.append((q["qid"], f"SQL 结果缺 {sorted(miss)}", flat[:60]))
        else:
            sql_ok += 1
        continue

    if q["qtype"] == "reject":
        continue

    text = ""
    for part in [p.strip() for p in src.split(";") if p.strip()]:
        if "#p" not in part:
            continue
        left, pg = part.rsplit("#p", 1)
        left, _, ver = left.partition("@")
        did = left
        m = man.get((did, ver)) if ver else man.get(did)
        if not m:
            bad_rows.append((q["qid"], f"文档不存在 {did}", ""))
            break
        f = ROOT / m["file_path"]
        if not f.exists():
            bad_rows.append((q["qid"], f"文件缺失 {m['file_path']}", ""))
            break
        text += pages_of(f.read_text(encoding="utf-8")).get(int(pg), "")
    else:
        miss = {n for n in numbers(q["expected_answer"]) if n not in text}
        if miss:
            doc_bad += 1
            bad_rows.append((q["qid"], f"被引页缺 {sorted(miss)}", q["expected_answer"][:50]))
        else:
            doc_ok += 1

print(f"题目 {len(qs)}：doc_db {sql_ok} 通过 / {sql_bad} 失败；文档题 {doc_ok} 通过 / {doc_bad} 失败")
print("\n问题清单：")
for qid, msg, ctx in bad_rows:
    print(f"  {qid}: {msg}  {ctx}")
