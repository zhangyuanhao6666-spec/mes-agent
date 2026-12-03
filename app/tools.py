"""四个工具：文档检索 / MES 查询 / 历史异常 / 工单草稿。"""
import json
import re

from . import config, db, retrieve

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|vacuum|comment|merge)\b", re.I
)

MES_SCHEMA = """
products(product_id, name, model, family, unit, std_cost)
routings(routing_id, product_id, op_no, op_name, work_center, std_time_sec, key_params_note)
work_orders(wo_id, product_id, qty_planned, status, line, shift, planned_start, planned_end, actual_start, actual_end)
production_records(record_id, wo_id, op_no, equipment_id, operator_id, qty_good, qty_scrap, start_ts, end_ts, shift)
defects(defect_id, record_id, wo_id, lot_id, defect_code, qty, station, detected_ts, disposition, root_cause_code)
defect_codes(defect_code, name_cn, category, severity, typical_causes, inspect_method)
lots(lot_id, product_id, wo_id, qty, lot_type, material_lot, supplier, mfg_date)
equipment(equipment_id, name, type, line, work_center, install_date, status)
alarms(alarm_id, equipment_id, alarm_code, alarm_text, level, ts, cleared_ts, action_taken)
inspections(inspection_id, wo_id, lot_id, inspection_item, spec_min, spec_max, measured, unit, result, inspector_id, ts)
bom(product_id, component_id, component_name, qty_per, unit, supplier)
employees(employee_id, name, role, line, shift, hire_date)
"""

_BASE_TABLES = {line.split("(")[0].strip() for line in MES_SCHEMA.strip().splitlines() if "(" in line}


def _discover_schema(base: str) -> str:
    """把库里额外的表（如接入的真实数据集）自动补进 schema 描述，避免 NL2SQL 看不到表。"""
    try:
        with db.connect(register=False) as conn:
            cur = conn.execute(
                "select table_name, string_agg(column_name, ', ' order by ordinal_position) "
                "from information_schema.columns where table_schema = 'public' "
                "and table_name not like 'doc\\_%' and table_name not in ('audit_log','schema_migrations') "
                "group by table_name order by table_name"
            )
            rows = cur.fetchall()
    except Exception:
        return base
    extra = [f"{t}({c})" for t, c in rows if t not in _BASE_TABLES]
    if not extra:
        return base
    return base.rstrip() + "\n" + "\n".join(extra) + "\n"


MES_SCHEMA = _discover_schema(MES_SCHEMA)


def search_docs(query, product_id=None, work_center=None, doc_types=None, top_k=None):
    hits = retrieve.search(
        query, product_id=product_id, work_center=work_center,
        doc_types=doc_types, top_k=top_k or config.TOPK_FINAL,
    )
    return [
        {"doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
         "section": h["section"], "title": h["title"], "score": h["score"],
         "doc_type": h.get("doc_type"), "text": h["content"]}
        for h in hits
    ]


def validate_sql(sql: str) -> str:
    s = sql.strip().rstrip(";").strip()
    if not re.match(r"^(select|with)\b", s, re.I):
        raise ValueError("只允许 SELECT / WITH 查询")
    if ";" in s:
        raise ValueError("不允许多条语句")
    if FORBIDDEN.search(s):
        raise ValueError("包含被禁止的写操作关键字")
    return s


def query_mes(sql, limit_rows=50):
    s = validate_sql(sql)
    with db.connect(register=False) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        cur = conn.execute(s)
        cols = [d.name for d in cur.description]
        rows = cur.fetchmany(limit_rows)
    return {"columns": cols, "rows": [[str(c) if c is not None else None for c in r] for r in rows], "sql": s}


def get_incident_history(defect_code=None, product_id=None, days=180, limit=10):
    where, args = ["1=1"], []
    if defect_code:
        where.append("d.defect_code = %s")
        args.append(defect_code)
    if product_id:
        where.append("w.product_id = %s")
        args.append(product_id)
    args.append(limit)
    sql = f"""
        SELECT d.defect_id, d.defect_code, dc.name_cn, d.qty, d.station, d.detected_ts,
               d.disposition, d.root_cause_code, w.product_id
        FROM defects d
        LEFT JOIN defect_codes dc ON dc.defect_code = d.defect_code
        LEFT JOIN work_orders w ON w.wo_id = d.wo_id
        WHERE {' AND '.join(where)}
        ORDER BY d.detected_ts DESC LIMIT %s
    """
    with db.connect(register=False) as conn:
        cur = conn.execute(sql, args)
        cols = [c.name for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    return rows


def draft_ticket(wo_id, action, reason):
    with db.connect(register=False) as conn:
        row = conn.execute(
            "INSERT INTO ticket_draft (wo_id, action, reason) VALUES (%s,%s,%s) RETURNING id",
            (wo_id, action, reason),
        ).fetchone()
        conn.commit()
    return {"draft_id": row[0], "status": "draft", "note": "草稿已生成，需人工确认后提交"}


def tool_specs():
    return [
        {"name": "search_docs", "description": "工艺/质量/设备文档检索，返回带页码的片段",
         "parameters": {"query": "string", "product_id": "string?", "work_center": "string?", "doc_types": "list?"}},
        {"name": "query_mes", "description": "只读 SQL 查询 MES 业务库",
         "parameters": {"sql": "string"}},
        {"name": "get_incident_history", "description": "同类不良的历史记录",
         "parameters": {"defect_code": "string?", "product_id": "string?", "days": "int?"}},
        {"name": "draft_ticket", "description": "生成工单草稿（不直接提交）",
         "parameters": {"wo_id": "string", "action": "string", "reason": "string"}},
    ]
