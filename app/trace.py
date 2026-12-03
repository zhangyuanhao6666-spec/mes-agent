"""轻量链路追踪：按阶段记录 span 落 PG，可选同步到 Langfuse。

设计目标：
- 默认零依赖、零配置即可用（写本地 PG，前端 /traces 可查）；
- 若环境变量 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY 存在且装了 langfuse，则同时上报。
"""
import contextvars
import json
import os
import time
import uuid

from . import db

_cur = contextvars.ContextVar("trace_cur", default=None)
_ensured = False
_langfuse = None
_lf_checked = False


def _ensure_tables():
    global _ensured
    if _ensured:
        return
    with db.connect(register=False) as conn:
        conn.execute(
            """create table if not exists trace_run (
                trace_id text primary key,
                question text,
                user_id text,
                role text,
                total_ms real,
                refused boolean,
                citations int,
                model text,
                ts timestamptz default now()
            )"""
        )
        conn.execute(
            """create table if not exists trace_span (
                id bigserial primary key,
                trace_id text,
                span text,
                ms real,
                meta jsonb,
                ts timestamptz default now()
            )"""
        )
        conn.execute("create index if not exists idx_span_trace on trace_span(trace_id)")
    _ensured = True


def _lf_client():
    global _langfuse, _lf_checked
    if _lf_checked:
        return _langfuse
    _lf_checked = True
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import Langfuse
        _langfuse = Langfuse()
    except Exception:
        _langfuse = None
    return _langfuse


class Span:
    def __init__(self, name, meta=None):
        self.name = name
        self.meta = meta or {}
        self.t0 = None

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        ms = (time.perf_counter() - self.t0) * 1000
        tr = _cur.get()
        if tr is not None:
            tr.add(self.name, ms, self.meta, error=str(exc)[:200] if exc else None)
        return False


class Trace:
    def __init__(self, question, user_id="anonymous", role="process"):
        self.id = uuid.uuid4().hex[:16]
        self.question = question
        self.user_id = user_id
        self.role = role
        self.spans = []
        self.t0 = time.perf_counter()

    def span(self, name, **meta):
        return Span(name, meta)

    def add(self, name, ms, meta, error=None):
        item = {"span": name, "ms": round(ms, 2), "meta": meta}
        if error:
            item["error"] = error
        self.spans.append(item)

    def finish(self, result=None, error=None):
        total = (time.perf_counter() - self.t0) * 1000
        try:
            _ensure_tables()
            with db.connect(register=False) as conn:
                conn.execute(
                    "insert into trace_run(trace_id, question, user_id, role, total_ms, refused, citations, model) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (trace_id) do nothing",
                    (self.id, self.question[:300], self.user_id, self.role, round(total, 2),
                     bool(result and result.get("refused")), len((result or {}).get("citations") or []),
                     (result or {}).get("model") or "qwen3-14b"),
                )
                for s in self.spans:
                    conn.execute(
                        "insert into trace_span(trace_id, span, ms, meta) values (%s,%s,%s,%s::jsonb)",
                        (self.id, s["span"], s["ms"], json.dumps(s, ensure_ascii=False)),
                    )
        except Exception:
            pass  # 追踪失败绝不影响主链路

        lf = _lf_client()
        if lf is not None:
            try:
                tr = lf.trace(name="mes-agent", input=self.question, user_id=self.user_id,
                              metadata={"role": self.role}, trace_id=self.id)
                for s in self.spans:
                    tr.span(name=s["span"], metadata={**s["meta"], "ms": s["ms"]})
                tr.update(output=(result or {}).get("answer", "")[:600], metadata={"refused": bool(result and result.get("refused"))})
            except Exception:
                pass
        return self.id


def start(question, user_id="anonymous", role="process"):
    tr = Trace(question, user_id, role)
    _cur.set(tr)
    return tr


def current():
    return _cur.get()


def span(name, **meta):
    return Span(name, meta)


def reset():
    _cur.set(None)
