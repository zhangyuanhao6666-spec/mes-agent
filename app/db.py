"""建表与数据装载：文档块表 + MES 业务表。"""
import csv
import io

import psycopg
from pgvector.psycopg import register_vector

from . import config

DDL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS doc_meta (
  doc_id TEXT NOT NULL,
  version TEXT NOT NULL,
  title TEXT,
  doc_type TEXT,
  product_id TEXT,
  work_center TEXT,
  effective_from DATE,
  effective_to DATE,
  owner TEXT,
  file_path TEXT,
  pages INT,
  confidentiality TEXT,
  PRIMARY KEY (doc_id, version)
);

CREATE TABLE IF NOT EXISTS doc_chunk (
  chunk_id BIGSERIAL PRIMARY KEY,
  doc_id TEXT NOT NULL,
  version TEXT NOT NULL,
  title TEXT,
  doc_type TEXT,
  product_id TEXT,
  work_center TEXT,
  effective_from DATE,
  effective_to DATE,
  page INT,
  section TEXT,
  content TEXT NOT NULL,
  content_hash TEXT,
  embedding vector(1024)
);
CREATE INDEX IF NOT EXISTS idx_chunk_meta ON doc_chunk (doc_id, version, page);
CREATE INDEX IF NOT EXISTS idx_chunk_embedding ON doc_chunk USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ DEFAULT now(),
  user_id TEXT, role TEXT, question TEXT,
  tools TEXT, doc_ids TEXT[], answer TEXT, citations JSONB,
  refused BOOL, latency_ms INT
);

CREATE TABLE IF NOT EXISTS ticket_draft (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ DEFAULT now(),
  wo_id TEXT, action TEXT, reason TEXT, status TEXT DEFAULT 'draft'
);
"""

MES_TABLES = {
    "products": ["product_id TEXT PRIMARY KEY", "name TEXT", "model TEXT", "family TEXT", "unit TEXT", "std_cost REAL", "created_at TEXT"],
    "routings": ["routing_id TEXT PRIMARY KEY", "product_id TEXT", "op_no INT", "op_name TEXT", "work_center TEXT", "std_time_sec INT", "key_params_note TEXT"],
    "work_orders": ["wo_id TEXT PRIMARY KEY", "product_id TEXT", "qty_planned INT", "status TEXT", "line TEXT", "shift TEXT",
                    "planned_start TEXT", "planned_end TEXT", "actual_start TEXT", "actual_end TEXT"],
    "production_records": ["record_id TEXT PRIMARY KEY", "wo_id TEXT", "op_no INT", "equipment_id TEXT", "operator_id TEXT",
                           "qty_good INT", "qty_scrap INT", "start_ts TEXT", "end_ts TEXT", "shift TEXT"],
    "defect_codes": ["defect_code TEXT PRIMARY KEY", "name_cn TEXT", "category TEXT", "severity TEXT", "typical_causes TEXT", "inspect_method TEXT"],
    "lots": ["lot_id TEXT PRIMARY KEY", "product_id TEXT", "wo_id TEXT", "qty INT", "lot_type TEXT", "material_lot TEXT", "supplier TEXT", "mfg_date TEXT"],
    "defects": ["defect_id TEXT PRIMARY KEY", "record_id TEXT", "wo_id TEXT", "lot_id TEXT", "defect_code TEXT", "qty INT",
                "station TEXT", "detected_ts TEXT", "disposition TEXT", "root_cause_code TEXT"],
    "equipment": ["equipment_id TEXT PRIMARY KEY", "name TEXT", "type TEXT", "line TEXT", "work_center TEXT", "install_date TEXT", "status TEXT"],
    "alarms": ["alarm_id TEXT PRIMARY KEY", "equipment_id TEXT", "alarm_code TEXT", "alarm_text TEXT", "level TEXT", "ts TEXT", "cleared_ts TEXT", "action_taken TEXT"],
    "inspections": ["inspection_id TEXT PRIMARY KEY", "wo_id TEXT", "lot_id TEXT", "inspection_item TEXT", "spec_min REAL", "spec_max REAL",
                    "measured REAL", "unit TEXT", "result TEXT", "inspector_id TEXT", "ts TEXT"],
    "bom": ["product_id TEXT", "component_id TEXT", "component_name TEXT", "qty_per REAL", "unit TEXT", "supplier TEXT",
            "PRIMARY KEY (product_id, component_id)"],
    "employees": ["employee_id TEXT PRIMARY KEY", "name TEXT", "role TEXT", "line TEXT", "shift TEXT", "hire_date TEXT"],
}


def connect(register=True):
    conn = psycopg.connect(config.DSN, autocommit=False)
    if register:
        register_vector(conn)
    return conn


def init_schema():
    with connect(register=False) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(DDL)
        for table, cols in MES_TABLES.items():
            conn.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(cols)})")
        conn.commit()


def load_mes(truncate=True):
    """把 02_mes/*.csv 灌进 PG（幂等）。空字符串按 NULL 处理。"""
    ok = {}
    with connect(register=False) as conn:
        with conn.cursor() as cur:
            for table in MES_TABLES:
                path = config.DATA / "02_mes" / f"{table}.csv"
                if not path.exists():
                    ok[table] = "missing"
                    continue
                if truncate:
                    cur.execute(f"TRUNCATE {table}")
                with open(path, encoding="utf-8-sig", newline="") as f:
                    reader = csv.reader(f)
                    header = next(reader)
                    n = 0
                    with cur.copy(f"COPY {table} ({', '.join(header)}) FROM STDIN WITH (FORMAT csv, NULL '')") as cp:
                        for row in reader:
                            if not any(x.strip() for x in row):
                                continue
                            buf = io.StringIO()
                            csv.writer(buf, quoting=csv.QUOTE_MINIMAL).writerow(row)
                            cp.write(buf.getvalue())
                            n += 1
                    ok[table] = n
        conn.commit()
    return ok


if __name__ == "__main__":
    init_schema()
    print("schema ok")
    print(load_mes())
