"""FastAPI 服务：问答接口 + 审计落库 + 简易前端。"""
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import agent, config, db, rerank, retrieve, tools

# 运行时状态：把「重排是否真的在 GPU 上」变成可观测指标。
# 之前 rerank 显存不足会静默退到 CPU 且永不升回，线上表现为「能用但慢一倍」，
# 日志里只有一行 print，很容易被当成正常的模型加载信息忽略掉。
RUNTIME = {"rerank_device": None, "warm": False}


def _warmup():
    """启动即加载 embedding 与 reranker，并固化重排设备。

    放在 startup 而不是首个请求做，是为了让「落到 CPU」在启动阶段就暴露：
    此时还能重启，而不是等用户问到第 20 个问题时才觉得慢。
    """
    try:
        retrieve.get_model()
    except Exception as e:
        print(f"[ERROR] embedding 预热失败: {type(e).__name__}: {e}", flush=True)
    try:
        dev = rerank.device()
        RUNTIME["rerank_device"] = dev
        RUNTIME["warm"] = True
        if dev == "cuda":
            print("[ok] rerank on cuda", flush=True)
        else:
            print(
                f"[ERROR] rerank 落在 {dev}（未用 GPU）：单次问答约多耗 2 s。\n"
                f"        排查：nvidia-smi 查空闲显存（reranker 需 ≥800 MiB）；"
                f"若无余量，可下调 vLLM 的 gpu-memory-utilization，"
                f"或显式设 RERANK_DEVICE=cpu 接受这个代价。",
                flush=True,
            )
    except Exception as e:
        print(f"[ERROR] rerank 预热失败: {type(e).__name__}: {e}", flush=True)


@asynccontextmanager
async def lifespan(_app):
    _warmup()
    yield


app = FastAPI(title="MES 工艺知识 Agent", version="1.0", lifespan=lifespan)


class ChatIn(BaseModel):
    question: str
    user_id: str = "anonymous"
    role: str = "process"


def audit(user_id, role, question, result):
    try:
        with db.connect(register=False) as conn:
            conn.execute(
                """INSERT INTO audit_log (user_id, role, question, tools, doc_ids, answer, citations, refused, latency_ms)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (user_id, role, question, "search_docs,query_mes",
                 [c["doc_id"] for c in result["citations"]],
                 result["answer"], json.dumps(result["citations"], ensure_ascii=False),
                 result["refused"], result["latency_ms"]),
            )
            conn.commit()
    except Exception as e:  # 审计失败不阻断主流程
        print("audit failed:", e)


@app.get("/healthz")
def health():
    ok = {"app": "ok", "llm": None, "db": None, "rerank": RUNTIME["rerank_device"] or "unknown"}
    import httpx
    try:
        r = httpx.get(f"{config.LLM_BASE}/models", timeout=5)
        ok["llm"] = "ok" if r.status_code == 200 else f"http {r.status_code}"
    except Exception as e:
        ok["llm"] = f"down: {type(e).__name__}"
    try:
        with db.connect(register=False) as conn:
            conn.execute("SELECT 1")
        ok["db"] = "ok"
    except Exception as e:
        ok["db"] = f"down: {type(e).__name__}"
    return ok


@app.post("/chat")
def chat(body: ChatIn):
    if not body.question.strip():
        raise HTTPException(400, "question 不能为空")
    t0 = time.time()
    try:
        result = agent.ask(body.question)
    except Exception as e:
        raise HTTPException(500, f"agent error: {e}")
    audit(body.user_id, body.role, body.question, result)
    result.pop("raw", None)
    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    return result


@app.get("/tools")
def list_tools():
    return tools.tool_specs()


@app.get("/")
def index():
    """每次都从磁盘重读，换前端文件即刻生效，不需要重启服务。

    但浏览器会按启发式缓存 HTML，导致「改了却看不到」，所以显式禁缓存。
    """
    html = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        html,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )
