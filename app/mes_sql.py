"""参数化 MES 查询模板：确定性 SQL + 带口径的确定性答案。"""
import re
from datetime import date, timedelta

from . import config, db

DEFAULT_CODES = {"划痕": "VIS-001", "划伤": "VIS-001", "脏污": "VIS-002", "毛刺": "VIS-003"}
_codes_cache = {"map": None, "rev": None}


def defect_code_map():
    if _codes_cache["map"] is None:
        try:
            with db.connect(register=False) as conn:
                rows = conn.execute("SELECT defect_code, name_cn FROM defect_codes").fetchall()
            _codes_cache["map"] = {name: code for code, name in rows if name}
        except Exception:
            _codes_cache["map"] = dict(DEFAULT_CODES)
        _codes_cache["rev"] = {v: k for k, v in _codes_cache["map"].items()}
    return _codes_cache["map"]


def code_label(code):
    defect_code_map()
    return f"{_codes_cache['rev'].get(code, code)}（{code}）"


def product_label(pid):
    for name, code in config.NAME_TO_PRODUCT.items():
        if code == pid:
            return f"{name}（{pid}）"
    return pid or "全部产品"


def find_defect_code(q):
    m = defect_code_map()
    for name in sorted(m, key=len, reverse=True):
        if name in q:
            return m[name]
    for code in set(m.values()):
        if code and code.lower() in q.lower():
            return code
    return None


def find_product(q):
    for model in sorted(config.MODEL_TO_PRODUCT, key=len, reverse=True):
        if re.search(re.escape(model) + r"(?![0-9A-Za-z])", q, re.I):
            return config.MODEL_TO_PRODUCT[model]
    for name, code in sorted(config.NAME_TO_PRODUCT.items(), key=lambda x: -len(x[0])):
        if name in q:
            return code
    return None


def find_month_range(q):
    m = re.search(r"(20\d{2})[-年/](\d{1,2})", q)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        start = date(y, mo, 1)
        end = date(y + (mo == 12), (mo % 12) + 1, 1)
        return start.isoformat(), end.isoformat(), f"{y}-{mo:02d}"
    if re.search(r"近\s*30\s*天|最近30天", q):
        today = date.today()
        start = today - timedelta(days=30)
        return start.isoformat(), (today + timedelta(days=1)).isoformat(), f"近30天（{start} 至 {today}）"
    return None, None, "全部时间"


def find_equipment(q):
    m = re.search(r"(EQ-[A-Z]+-\d+)", q, re.I)
    return m.group(1).upper() if m else None


def find_alarm_code(q):
    m = re.search(r"(ALM-\d+)", q, re.I)
    return m.group(1).upper() if m else None


TEMPLATES = {
    "defect_qty": "SELECT COALESCE(SUM(d.qty),0) AS qty FROM defects d JOIN work_orders w ON d.wo_id = w.wo_id WHERE 1=1 {code} {product} {period}",
    "scrap_top_product": "SELECT w.product_id, SUM(r.qty_scrap) AS scrap FROM production_records r JOIN work_orders w ON r.wo_id = w.wo_id WHERE 1=1 {period} GROUP BY w.product_id ORDER BY scrap DESC LIMIT 1",
    "yield_rate": "SELECT ROUND(100.0*SUM(r.qty_good)/(SUM(r.qty_good)+SUM(r.qty_scrap)),2) AS yield_pct FROM production_records r JOIN work_orders w ON r.wo_id = w.wo_id WHERE 1=1 {product} {period}",
    "alarm_count": "SELECT COUNT(*) AS alarms FROM alarms a WHERE 1=1 {equipment} {alarm} {period}",
    "defect_top_station": "SELECT station, SUM(qty) AS qty FROM defects WHERE 1=1 {period} GROUP BY station ORDER BY qty DESC LIMIT 1",
    "missing_lot": "SELECT COUNT(*) AS missing FROM defects WHERE lot_id IS NULL OR lot_id = ''",
    "defect_by_root_cause": "SELECT COALESCE(SUM(qty),0) AS qty FROM defects WHERE root_cause_code = %(rc)s",
    "inspection_fail_top": "SELECT inspection_item, ROUND(100.0*SUM(CASE WHEN result='fail' THEN 1 ELSE 0 END)/COUNT(*),2) AS fail_pct FROM inspections GROUP BY inspection_item ORDER BY fail_pct DESC LIMIT 1",
    "avg_measured": "SELECT ROUND(AVG(measured),2) AS avg_value FROM inspections WHERE inspection_item = %(item)s {unit}",
    "lot_trace": "SELECT material_lot, supplier FROM lots WHERE lot_id = %(lot)s",
    "alarm_top_equipment": "SELECT equipment_id, COUNT(*) AS cnt FROM alarms WHERE alarm_code = %(alarm)s GROUP BY equipment_id ORDER BY cnt DESC LIMIT 1",
    "yield_by_shift": "SELECT shift, ROUND(100.0*SUM(qty_good)/(SUM(qty_good)+SUM(qty_scrap)),2) AS y FROM production_records WHERE 1=1 {period} GROUP BY shift ORDER BY shift DESC",
    "equipment_never_alarmed": "SELECT e.equipment_id FROM equipment e LEFT JOIN alarms a ON a.equipment_id = e.equipment_id WHERE a.alarm_id IS NULL ORDER BY e.equipment_id",
    "station_above_threshold": "SELECT station, SUM(qty) AS s FROM defects GROUP BY station HAVING SUM(qty) > %(threshold)s ORDER BY s DESC",
}

DATE_COL = {
    "defect_qty": "d.detected_ts", "scrap_top_product": "r.start_ts", "yield_rate": "r.start_ts",
    "alarm_count": "a.ts", "defect_top_station": "detected_ts", "yield_by_shift": "start_ts",
}
PRODUCT_COL = {"defect_qty": "w.product_id", "yield_rate": "w.product_id"}

TABLE_OF = {
    "defect_qty": "defects、work_orders", "scrap_top_product": "production_records、work_orders",
    "yield_rate": "production_records、work_orders", "alarm_count": "alarms",
    "defect_top_station": "defects", "missing_lot": "defects", "defect_by_root_cause": "defects",
    "inspection_fail_top": "inspections", "avg_measured": "inspections", "lot_trace": "lots",
    "alarm_top_equipment": "alarms", "yield_by_shift": "production_records",
    "equipment_never_alarmed": "equipment、alarms", "station_above_threshold": "defects",
}


def resolve(q):
    p = {"product": find_product(q), "code": find_defect_code(q), "start": None, "end": None,
         "period_label": None, "equipment": find_equipment(q), "alarm": find_alarm_code(q),
         "unit": None, "item": None}
    p["start"], p["end"], p["period_label"] = find_month_range(q)

    if re.search(r"从未.*报警|没有.*报警|无报警|从未产生过", q) and re.search(r"设备|几台|多少台", q):
        return "equipment_never_alarmed", p
    m_thr = re.search(r"(?:超过|大于|高于|>)\s*(\d+)", q)
    if m_thr and re.search(r"工位", q):
        p["threshold"] = int(m_thr.group(1))
        return "station_above_threshold", p
    if re.search(r"缺批次|没有批次|批次号为空|追溯不上", q):
        return "missing_lot", p
    if re.search(r"良率", q) and re.search(r"班次|白班|夜班", q):
        return "yield_by_shift", p
    if re.search(r"良率", q):
        return "yield_rate", p
    if re.search(r"报废", q) and re.search(r"最多|哪个产品|排名", q):
        return "scrap_top_product", p
    if re.search(r"报警|告警", q) and re.search(r"最多|哪台|哪个设备", q) and p["alarm"]:
        return "alarm_top_equipment", p
    if re.search(r"报警|告警|报了多少次", q):
        return "alarm_count", p
    if re.search(r"不良|缺陷", q) and re.search(r"工位", q) and re.search(r"最多|哪个", q):
        return "defect_top_station", p
    if re.search(r"不良|缺陷|多少件|一共", q) and p["code"]:
        return "defect_qty", p
    if re.search(r"不合格率|不合格.*最高", q):
        return "inspection_fail_top", p
    if re.search(r"平均", q) and re.search(r"实测|检验值|扭矩|厚度", q):
        p["item"] = "装配扭矩" if "扭矩" in q else None
        m = re.search(r"单位是\s*([A-Za-z·]+)", q)
        if m:
            p["unit"] = m.group(1)
        return "avg_measured", p
    m2 = re.search(r"(LOT-\d{4}-\d{4})", q, re.I)
    if m2:
        p["lot"] = m2.group(1).upper()
        return "lot_trace", p
    m3 = re.search(r"(RC-\d+)", q, re.I)
    if m3:
        p["rc"] = m3.group(1).upper()
        return "defect_by_root_cause", p
    return None, None


def build_sql(name, p):
    frag = {"code": "", "product": "", "period": "", "equipment": "", "alarm": "", "unit": ""}
    if p.get("start") and name in DATE_COL:
        col = DATE_COL[name]
        frag["period"] = f"AND {col}::timestamp >= %(start)s AND {col}::timestamp < %(end)s"
    if p.get("code") and name == "defect_qty":
        frag["code"] = "AND d.defect_code = %(code)s"
    if p.get("product") and name in PRODUCT_COL:
        frag["product"] = f"AND {PRODUCT_COL[name]} = %(product)s"
    if p.get("equipment") and name == "alarm_count":
        frag["equipment"] = "AND a.equipment_id = %(equipment)s"
    if p.get("alarm") and name == "alarm_count":
        frag["alarm"] = "AND a.alarm_code = %(alarm)s"
    if p.get("unit") and name == "avg_measured":
        frag["unit"] = "AND unit = %(unit)s"
    return " ".join(TEMPLATES[name].format(**frag).split())


def build_hint(name, p, rows):
    """把值、口径、时间范围写成一句完整的话，而不是只给一个数字。"""
    val = rows[0] if rows else []
    period = p.get("period_label") or "全部时间"
    prod = product_label(p.get("product")) if p.get("product") else "全部产品"
    code = code_label(p["code"]) if p.get("code") else ""
    equip = p.get("equipment") or "全部设备"

    if name == "defect_qty":
        return f"{period}，{prod}的{code}不良合计 {val[0] if val else 0} 件（不良明细逐条累加 qty，不含报废数）。"
    if name == "scrap_top_product":
        return (f"{period}，报废数量最多的产品是 {val[0]}，报废 {val[1]} 件"
                f"（按 production_records.qty_scrap 汇总）。") if val else f"{period}无报废记录。"
    if name == "yield_rate":
        return f"{period}，{prod}的良率 {val[0] if val else '—'}%（良品 ÷（良品 + 报废））。"
    if name == "yield_by_shift":
        parts = "；".join(f"{r[0]} {r[1]}%" for r in rows)
        return f"{period}，各班次良率：{parts}（良品 ÷（良品 + 报废））。"
    if name == "alarm_count":
        scope = f"设备 {equip}" if p.get("equipment") else "全部设备"
        code_s = f"、报警码 {p['alarm']}" if p.get("alarm") else ""
        return f"{period}，{scope}{code_s} 共报警 {val[0] if val else 0} 次。"
    if name == "defect_top_station":
        return (f"{period}，不良数量最多的工位是 {val[0]}，共 {val[1]} 件（按 defects.qty 汇总）。"
                if val else f"{period} 无不良记录。")
    if name == "missing_lot":
        return f"当前共有 {val[0] if val else 0} 条不良记录缺少批次号（lot_id 为空），这部分无法追溯到原材料批次。"
    if name == "defect_by_root_cause":
        return f"根因代码 {p.get('rc')} 对应不良合计 {val[0] if val else 0} 件（全部时间、全部产品）。"
    if name == "inspection_fail_top":
        return (f"不合格率最高的检验项目是“{val[0]}”，不合格率 {val[1]}%（按 inspections 全部记录统计）。"
                if val else "无检验记录。")
    if name == "avg_measured":
        return (f"检验项目“{p.get('item')}”的实测平均值 {val[0]}（单位 {p.get('unit') or '不限'}，全部记录）。"
                if val else "无匹配的检验记录。")
    if name == "lot_trace":
        return (f"批次 {p.get('lot')} 使用的原材料批号为 {val[0]}，供应商 {val[1]}。"
                if val else f"未找到批次 {p.get('lot')}。")
    if name == "equipment_never_alarmed":
        ids = [r[0] for r in rows]
        if not ids:
            return "全部设备都产生过报警。"
        return f"共有 {len(ids)} 台设备从未产生过任何报警：{'、'.join(ids)}（全量设备台账左连接报警表，报警为空即从未报警）。"
    if name == "station_above_threshold":
        if not rows:
            return f"没有不良数量超过 {p.get('threshold')} 件的工位。"
        detail = "、".join(f"{r[0]}（{r[1]} 件）" for r in rows)
        return f"不良数量超过 {p.get('threshold')} 件的工位有 {len(rows)} 个：{detail}（按 defects.qty 汇总后筛选）。"
    if name == "alarm_top_equipment":
        return (f"报警码 {p.get('alarm')} 出现次数最多的设备是 {val[0]}，共 {val[1]} 次。"
                if val else f"未找到报警码 {p.get('alarm')} 的记录。")
    return ""


# ---- 通用「按实体计数 / 报废率」模板：覆盖新增的 MES 统计题型 ----
COUNT_SPECS = [
    (r"设备\s*(EQ-[A-Z0-9\-]+)", r"报警|报了多少次警|几次警", "alarms", "equipment_id", "次"),
    (r"设备\s*(EQ-[A-Z0-9\-]+)", r"报工记录", "production_records", "equipment_id", "条"),
    (r"工位\s*(WC-[A-Z0-9\-]+)", r"不良记录", "defects", "station", "条"),
    (r"不良代码\s*([A-Z]+-\d+)", r"多少条|记录了多少", "defects", "defect_code", "条"),
    (r"产品\s*(P-[A-Z0-9]+)", r"工单", "work_orders", "product_id", "张"),
]
ENTITY_CN = {"alarms": "报警记录", "production_records": "报工记录", "defects": "不良记录", "work_orders": "工单"}


def generic_count(q):
    for id_pat, kw_pat, table, col, unit in COUNT_SPECS:
        mi = re.search(id_pat, q)
        if not mi or not re.search(kw_pat, q):
            continue
        ent = mi.group(1)
        sql = f"SELECT COUNT(*) AS c FROM {table} WHERE {col} = %(ent)s"
        with db.connect(register=False) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            cur = conn.execute(sql, {"ent": ent})
            rows = [[str(c) for c in r] for r in cur.fetchall()]
            try:
                display = cur.mogrify(sql, {"ent": ent}).decode("utf-8", "replace")
            except Exception:
                display = sql.replace("%(ent)s", f"'{ent}'")
        n = rows[0][0] if rows else "0"
        return {
            "columns": ["c"], "rows": rows, "sql": display, "sql_template": sql,
            "template": "generic_count",
            "hint": f"{ent} 在{ENTITY_CN.get(table, table)}中一共 {n} {unit}"
                    f"（按 {col} 精确匹配统计）。",
            "source_table": table,
        }
    if re.search(r"报废率", q):
        mi = re.search(r"(EQ-[A-Z0-9\-]+|WC-[A-Z0-9\-]+)", q)
        if mi:
            ent = mi.group(1)
            col = "equipment_id" if ent.startswith("EQ-") else "station"
            sql = ("SELECT ROUND(SUM(qty_scrap)*100.0/(SUM(qty_good)+SUM(qty_scrap)),2) AS y "
                   f"FROM production_records WHERE {col} = %(ent)s")
            with db.connect(register=False) as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                cur = conn.execute(sql, {"ent": ent})
                rows = [[None if c is None else str(c) for c in r] for r in cur.fetchall()]
                try:
                    display = cur.mogrify(sql, {"ent": ent}).decode("utf-8", "replace")
                except Exception:
                    display = sql.replace("%(ent)s", f"'{ent}'")
            if rows and rows[0][0] is not None:
                return {
                    "columns": ["y"], "rows": rows, "sql": display, "sql_template": sql,
                    "template": "generic_scrap_rate",
                    "hint": f"{ent} 的报废率为 {rows[0][0]}%（报废数 ÷（良品数 + 报废数））。",
                    "source_table": "production_records",
                }
    return None


def run(q):
    g = generic_count(q)
    if g:
        return g

    name, p = resolve(q)
    if not name:
        return None
    if name == "avg_measured" and not p.get("item"):
        return None
    sql = build_sql(name, p)
    params = {k: v for k, v in p.items() if v is not None and k in sql}
    with db.connect(register=False) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        cur = conn.execute(sql, params)
        cols = [d.name for d in cur.description]
        rows = [[None if c is None else str(c) for c in r] for r in cur.fetchall()]
        try:
            display_sql = cur.mogrify(sql, params).decode("utf-8", "replace")
        except Exception:
            display_sql = sql
            for k, v in params.items():
                display_sql = display_sql.replace(f"%({k})s", f"'{v}'")
    return {
        "columns": cols, "rows": rows,
        "sql": display_sql, "sql_template": sql,
        "template": name,
        "hint": build_hint(name, p, rows),
        "source_table": TABLE_OF.get(name, ""),
    }


if __name__ == "__main__":
    for q in ["近30天 A型壳体的划痕不良一共多少件", "2026-11 报废数量最多的产品是哪个，报废多少件",
              "2026-10 A型壳体的良率是多少", "2026-09 三坐标 EQ-QC-01 报了多少次警",
              "有多少条不良记录缺批次号", "白班和夜班的良率分别是多少"]:
        r = run(q)
        print(f"{q}\n  → {r['hint']}\n  → SQL: {r['sql'][:110]}")
