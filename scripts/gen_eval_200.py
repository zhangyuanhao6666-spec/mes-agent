"""评测集扩容：118 → 200 题（文档表格出题 + MES 数据出题，全部自动校验）。"""
import csv
import os
import pathlib
import random
import re

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent / "data" / "pack"
EVAL = ROOT / "03_eval" / "eval_questions.csv"
DSN = os.environ.get("PGDSN", "host=127.0.0.1 dbname=mesagent user=postgres password=mesagent")
CONN = psycopg.connect(DSN, autocommit=True)
PAGE_RE = re.compile(r"<!--\s*page:(\d+)\s*-->")
NUMERIC = re.compile(r"\d+(?:\.\d+)?\s*(?:rpm|mm/min|mm|µm|μm|N·m|kgf·cm|MPa|℃|%|s\b|min|h\b|件)")
random.seed(20261127)


def rows(sql, *a):
    return CONN.execute(sql, a).fetchall()


def load(name):
    with open(ROOT / "03_eval" / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def pages_of(text):
    parts = PAGE_RE.split(text)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def table_rows(page_text):
    out = []
    for line in page_text.splitlines():
        line = line.strip()
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) >= 2:
            out.append(cells)
    return out


existing = load("eval_questions.csv")
seen_q = {re.sub(r"\s+", "", q["question"]) for q in existing}
next_id = max(int(q["qid"][1:]) for q in existing) + 1

man = load("docs_manifest.csv")
current = {m["doc_id"]: m for m in man if not m.get("effective_to")}

# ---------- 1) 文档题 ----------
cands = []
for did, m in current.items():
    path = ROOT / m["file_path"]
    if not path.exists():
        continue
    text = path.read_text(encoding="utf-8")
    title_m = re.search(r"^# (.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else did
    for pg, body in pages_of(text).items():
        sec_m = re.search(r"^##+ (.+)$", body, re.M)
        section = sec_m.group(1).strip() if sec_m else "正文"
        for cells in table_rows(body):
            label = cells[1] if len(cells) > 2 else cells[0]
            value = cells[2] if len(cells) > 2 else cells[1]
            if not NUMERIC.search(value or "") or len(label) > 16 or len(value) > 60:
                continue
            q = f"{title}里「{label}」的要求是什么"
            if re.sub(r"\s+", "", q) in seen_q:
                continue
            seen_q.add(re.sub(r"\s+", "", q))
            cands.append({
                "qid": f"Q{next_id:03d}", "question": q, "qtype": "direct",
                "expected_answer": value, "expected_source": f"{did}#p{pg}",
                "must_refuse": "0", "difficulty": "easy",
                "notes": f"自动出题：{section}表行",
            })
            next_id += 1

random.shuffle(cands)

# ---------- 2) 数据题 ----------
equipment = [r[0] for r in rows("SELECT DISTINCT equipment_id FROM equipment ORDER BY 1")]
wr_eq = [r[0] for r in rows("SELECT DISTINCT equipment_id FROM production_records ORDER BY 1")]
stations = [r[0] for r in rows("SELECT DISTINCT station FROM defects ORDER BY 1")]
codes = [r[0] for r in rows("SELECT DISTINCT defect_code FROM defects ORDER BY 1")]
products = [r[0] for r in rows("SELECT DISTINCT product_id FROM work_orders ORDER BY 1")][:8]
items = [r[0] for r in rows("SELECT DISTINCT inspection_item FROM inspections ORDER BY 1")]

db_cands = []
for eq in equipment[:10]:
    n = rows("SELECT COUNT(*) FROM alarms WHERE equipment_id = %s", eq)[0][0]
    db_cands.append((f"设备 {eq} 一共报了多少次警", f"{n} 次",
                     f"SELECT COUNT(*) AS c FROM alarms WHERE equipment_id = '{eq}'"))
for eq in wr_eq[:8]:
    n = rows("SELECT COUNT(*) FROM production_records WHERE equipment_id = %s", eq)[0][0]
    db_cands.append((f"设备 {eq} 有多少条报工记录", f"{n} 条",
                     f"SELECT COUNT(*) AS c FROM production_records WHERE equipment_id = '{eq}'"))
for wc in stations[:6]:
    n = rows("SELECT COUNT(*) FROM defects WHERE station = %s", wc)[0][0]
    db_cands.append((f"工位 {wc} 有多少条不良记录", f"{n} 条",
                     f"SELECT COUNT(*) AS c FROM defects WHERE station = '{wc}'"))
for code in codes[:10]:
    n = rows("SELECT COUNT(*) FROM defects WHERE defect_code = %s", code)[0][0]
    db_cands.append((f"不良代码 {code} 一共记录了多少条", f"{n} 条",
                     f"SELECT COUNT(*) AS c FROM defects WHERE defect_code = '{code}'"))
for eq in wr_eq[:6]:
    v = rows("SELECT ROUND(SUM(qty_scrap)*100.0/(SUM(qty_good)+SUM(qty_scrap)),2) FROM production_records WHERE equipment_id = %s", eq)[0][0]
    if v is not None:
        db_cands.append((f"设备 {eq} 的报废率是多少（百分比）", f"{v}%",
                         f"SELECT ROUND(SUM(qty_scrap)*100.0/(SUM(qty_good)+SUM(qty_scrap)),2) AS y FROM production_records WHERE equipment_id = '{eq}'"))
for pid in products:
    n = rows("SELECT COUNT(*) FROM work_orders WHERE product_id = %s", pid)[0][0]
    db_cands.append((f"产品 {pid} 一共有多少张工单", f"{n} 张",
                     f"SELECT COUNT(*) AS c FROM work_orders WHERE product_id = '{pid}'"))
for item in items[:6]:
    v = rows("SELECT ROUND(AVG(measured)::numeric,2) FROM inspections WHERE inspection_item = %s", item)[0][0]
    if v is not None:
        db_cands.append((f"检验项 {item} 的实测平均值是多少", f"{v}",
                         f"SELECT ROUND(AVG(measured)::numeric,2) AS a FROM inspections WHERE inspection_item = '{item}'"))

random.shuffle(db_cands)

# ---------- 3) 组装 ----------
need = 200 - len(existing)
doc_n = min(len(cands), int(need * 0.68))
db_n = min(len(db_cands), need - doc_n)
if doc_n + db_n < need:
    doc_n = min(len(cands), need - db_n)

new_rows = cands[:doc_n]
for q, a, sql in db_cands[:db_n]:
    new_rows.append({
        "qid": f"Q{next_id:03d}", "question": q, "qtype": "doc_db",
        "expected_answer": a, "expected_source": f"SQL:{sql}",
        "must_refuse": "0", "difficulty": "medium", "notes": "自动出题：SQL 采样",
    })
    next_id += 1

all_rows = existing + new_rows
fields = ["qid", "question", "qtype", "expected_answer", "expected_source", "must_refuse", "difficulty", "notes"]
with open(EVAL, "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    w.writerows(all_rows)

dist = {}
for r in all_rows:
    dist[r["qtype"]] = dist.get(r["qtype"], 0) + 1
print(f"总题数 {len(all_rows)}，分布 {dist}")
print(f"新增 {len(new_rows)}（文档 {doc_n} / 数据 {db_n}）")
