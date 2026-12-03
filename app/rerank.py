"""重排：bge-reranker-base 交叉编码，把 RRF 召回的候选重新打分。

显存紧张时（vLLM 已占满 GPU）自动退到 CPU —— 宁可慢，也不能静默跳过重排：
一旦不重排，证据就退回原始召回分，跨文档题只能捞到一半来源，且低分闸门会失效。
可用 RERANK_DEVICE=cpu 强制走 CPU（评测时避免与推理服务抢显存）。
"""
import os

from . import config

_model = None
_device = None
_FORCE = os.environ.get("RERANK_DEVICE", "").strip() or None


def _load(device):
    from sentence_transformers import CrossEncoder
    return CrossEncoder(config.RERANK_MODEL, device=device)


def get_model():
    """首次加载；cuda 不可用则落 cpu，之后一直复用。"""
    global _model, _device
    if _model is None:
        for dev in ([_FORCE] if _FORCE else ["cuda", "cpu"]):
            try:
                _model = _load(dev)
                _device = dev
                break
            except Exception as e:
                print(f"rerank: load on {dev} failed: {type(e).__name__}: {e}", flush=True)
    return _model


def device():
    """当前重排设备（会触发首次加载）。

    'cuda' 表示在 GPU 上；'cpu' 表示已降级——降级后不会自动升回 GPU，
    因此服务启动时应读一次并对外暴露，而不是等用户察觉变慢。
    """
    get_model()
    return _device or "unavailable"


def _predict(pairs):
    """推理失败（多为 torch 的运行时 OOM）时切 CPU 重试一次，并记住新设备。"""
    global _model, _device
    m = get_model()
    if m is None:
        return None
    try:
        return m.predict(pairs, batch_size=8, show_progress_bar=False)
    except Exception as e:
        print(f"rerank: predict on {_device} failed ({type(e).__name__}), retry on cpu", flush=True)
        try:
            _model = _load("cpu")
            _device = "cpu"
            return _model.predict(pairs, batch_size=8, show_progress_bar=False)
        except Exception as e2:
            print(f"rerank: cpu retry failed: {e2}", flush=True)
            return None


def rerank(query, hits, top_k=6):
    if not hits or not getattr(config, "USE_RERANK", False):
        return hits[:top_k]
    pairs = [(query, h["text"][:800]) for h in hits]
    scores = _predict(pairs)
    if scores is None:
        return hits[:top_k]
    for h, s in zip(hits, scores):
        h["rerank"] = round(float(s), 4)
        h["score"] = float(s)
    return sorted(hits, key=lambda x: -x["rerank"])[:top_k]
