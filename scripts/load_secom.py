"""载入 SECOM（UCI 真实半导体制造数据）到 PG，并生成 8 道真实数据评测题。"""
import csv
import os
import pathlib
import statistics
from datetime import datetime

import psycopg

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
DSN = os.environ.get("PGDSN", "host=127.0.0.1 dbname=mesagent user=postgres password=mesagent")
conn = psycopg.connect(DSN, autocommit=True)

# 解压
if not (DATA / "secom" / "secom.data").exists():
    import zipfile
    with zipfile.ZipFile(DATA / "secom.zip") as z:
        z.extractall(DATA / "secom")

rows = [l.split() for l in (DATA / "secom" / "secom.data").read_text().strip().splitlines()]
labels = [l.split() for l in (DATA / "secom" / "secom_labels.data").read_text().strip().splitlines()]
print("SECOM 原始：", len(rows), "条记录 ×", len(rows[0]), "个特征")

conn.execute("DROP TABLE IF EXISTS secom")
conn.execute("CREATE TABLE secom (record_id int primary key, label int, ts timestamp, feat text)")
conn.execute("DROP TABLE IF EXISTS secom_stat")
conn.execute("CREATE TABLE secom_stat (feature text primary key, missing_rate real, mean real, std real)")

recs = []
for i, r in enumerate(rows, start=1):
    parts = labels[i - 1]
    lab = int(parts[0])
    ts_raw = " ".join(parts[1:]).strip().strip('"')
    ts = datetime.strptime(ts_raw, "%d/%m/%Y %H:%M:%S")
    recs.append((i, lab, ts, " ".join(r)))
with conn.cursor() as cur:
    cur.executemany("INSERT INTO secom (record_id, label, ts, feat) VALUES (%s,%s,%s,%s)", recs)

ncol = len(rows[0])
stats = []
for c in range(ncol):
    vals, miss = [], 0
    for r in rows:
        v = r[c]
        if v == "NaN":
            miss += 1
            continue
        try:
            vals.append(float(v))
        except ValueError:
            miss += 1
    mr = miss / len(rows)
    if vals:
        stats.append((f"f{c+1}", mr, sum(vals) / len(vals), statistics.pstdev(vals)))
    else:
        stats.append((f"f{c+1}", mr, 0.0, 0.0))
with conn.cursor() as cur:
    cur.executemany("INSERT INTO secom_stat (feature, missing_rate, mean, std) VALUES (%s,%s,%s,%s)",
                    [(a, b, c, d) for a, b, c, d in stats])

fails = sum(1 for r in recs if r[1] == 1)
span = conn.execute("SELECT min(ts), max(ts) FROM secom").fetchone()
worst = conn.execute("SELECT feature, missing_rate FROM secom_stat ORDER BY missing_rate DESC LIMIT 3").fetchall()

print(f"入库：{len(recs)} 条（fail {fails} / pass {len(recs)-fails}），时间跨度 {span[0]} ~ {span[1]}")
print("缺失率最高：", worst)

# 生成评测题
qs = [
    ("SECOM 数据集一共有多少条晶圆批次记录", f"{len(recs)} 条",
     "SELECT COUNT(*) AS c FROM secom"),
    ("SECOM 数据集中不良（fail）记录有多少条", f"{fails} 条",
     "SELECT COUNT(*) AS c FROM secom WHERE label = 1"),
    ("SECOM 数据集的不良率是多少（百分比）", f"{round(fails*100.0/len(recs),2)}%",
     "SELECT ROUND(SUM(CASE WHEN label=1 THEN 1 ELSE 0 END)*100.0/COUNT(*),2) AS r FROM secom"),
    ("SECOM 数据的采集时间跨度是哪段", f"{span[0]} 至 {span[1]}",
     "SELECT min(ts), max(ts) FROM secom"),
    ("SECOM 中缺失率最高的特征是哪个", f"{worst[0][0]}（缺失率 {worst[0][1]:.3f}）",
     "SELECT feature, missing_rate FROM secom_stat ORDER BY missing_rate DESC LIMIT 1"),
    ("SECOM 里特征 f1 的缺失率是多少", f"{stats[0][1]:.4f}",
     "SELECT missing_rate FROM secom_stat WHERE feature = 'f1'"),
    ("SECOM 里缺失率超过 50% 的特征有多少个", f"{conn.execute('SELECT COUNT(*) FROM secom_stat WHERE missing_rate > 0.5').fetchone()[0]} 个",
     "SELECT COUNT(*) AS c FROM secom_stat WHERE missing_rate > 0.5"),
    ("SECOM 中 pass 记录有多少条", f"{len(recs)-fails} 条",
     "SELECT COUNT(*) AS c FROM secom WHERE label = -1"),
]

out = DATA / "pack" / "03_eval" / "eval_secom.csv"
with open(out, "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["qid", "question", "qtype", "expected_answer", "expected_source", "must_refuse", "difficulty", "notes"])
    for i, (q, a, sql) in enumerate(qs, start=1):
        w.writerow([f"S{i:02d}", q, "doc_db", a, f"SQL:{sql}", 0, "medium", "真实公开数据：UCI SECOM"])
print("题目已写入", out)
