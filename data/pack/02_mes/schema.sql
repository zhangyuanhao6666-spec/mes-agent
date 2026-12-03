-- MES 模拟库（SQLite）。CSV 可直接导入，也可用本 DDL 建库后导入。
PRAGMA foreign_keys = ON;

CREATE TABLE products (
  product_id TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT, family TEXT,
  unit TEXT DEFAULT 'pcs', std_cost REAL, created_at TEXT
);
CREATE TABLE routings (
  routing_id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products(product_id),
  op_no INTEGER NOT NULL, op_name TEXT, work_center TEXT, std_time_sec INTEGER, key_params_note TEXT
);
CREATE TABLE work_orders (
  wo_id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products(product_id),
  qty_planned INTEGER, status TEXT CHECK (status IN ('planned','released','in_progress','closed')),
  line TEXT, shift TEXT, planned_start TEXT, planned_end TEXT, actual_start TEXT, actual_end TEXT
);
CREATE TABLE production_records (
  record_id TEXT PRIMARY KEY, wo_id TEXT NOT NULL REFERENCES work_orders(wo_id),
  op_no INTEGER, equipment_id TEXT REFERENCES equipment(equipment_id),
  operator_id TEXT REFERENCES employees(employee_id),
  qty_good INTEGER, qty_scrap INTEGER, start_ts TEXT, end_ts TEXT, shift TEXT
);
CREATE TABLE defect_codes (
  defect_code TEXT PRIMARY KEY, name_cn TEXT, category TEXT, severity TEXT,
  typical_causes TEXT, inspect_method TEXT
);
CREATE TABLE lots (
  lot_id TEXT PRIMARY KEY, product_id TEXT REFERENCES products(product_id),
  wo_id TEXT REFERENCES work_orders(wo_id), qty INTEGER, lot_type TEXT,
  material_lot TEXT, supplier TEXT, mfg_date TEXT
);
CREATE TABLE defects (
  defect_id TEXT PRIMARY KEY, record_id TEXT REFERENCES production_records(record_id),
  wo_id TEXT REFERENCES work_orders(wo_id), lot_id TEXT REFERENCES lots(lot_id),
  defect_code TEXT REFERENCES defect_codes(defect_code), qty INTEGER, station TEXT,
  detected_ts TEXT, disposition TEXT CHECK (disposition IN ('rework','scrap','hold','use_as_is')),
  root_cause_code TEXT
);
CREATE TABLE equipment (
  equipment_id TEXT PRIMARY KEY, name TEXT, type TEXT, line TEXT, work_center TEXT,
  install_date TEXT, status TEXT
);
CREATE TABLE alarms (
  alarm_id TEXT PRIMARY KEY, equipment_id TEXT REFERENCES equipment(equipment_id),
  alarm_code TEXT, alarm_text TEXT, level TEXT, ts TEXT, cleared_ts TEXT, action_taken TEXT
);
CREATE TABLE inspections (
  inspection_id TEXT PRIMARY KEY, wo_id TEXT REFERENCES work_orders(wo_id),
  lot_id TEXT REFERENCES lots(lot_id), inspection_item TEXT,
  spec_min REAL, spec_max REAL, measured REAL, unit TEXT,
  result TEXT CHECK (result IN ('pass','fail','recheck')),
  inspector_id TEXT REFERENCES employees(employee_id), ts TEXT
);
CREATE TABLE bom (
  product_id TEXT REFERENCES products(product_id), component_id TEXT,
  component_name TEXT, qty_per REAL, unit TEXT, supplier TEXT,
  PRIMARY KEY (product_id, component_id)
);
CREATE TABLE employees (
  employee_id TEXT PRIMARY KEY, name TEXT, role TEXT CHECK (role IN ('operator','process','quality','equipment','manager')),
  line TEXT, shift TEXT, hire_date TEXT
);
