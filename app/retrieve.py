"""混合检索：BM25(jieba) + 向量(pgvector) + RRF 融合 + 版本/元数据过滤。"""
import math
import re
from collections import Counter
from datetime import date

import jieba
import numpy as np
from sentence_transformers import SentenceTransformer

from . import config, db

STOP = set("的 了 是 在 和 与 及 或 对 中 上 下 为 以 按 从 到 之 其 这 那 有 无 不 要 应 可 需 于 请 问 什么 多少 如何 怎么 哪些 一个 我们".split())
_model = None
_cache = {"rows": None, "bm25": None}


def get_model():
    global _model
    if _model is None:
        _model = SentenceTransformer(config.EMBED_MODEL, device="cuda")
    return _model


def tokenize(text: str):
    toks = []
    for t in jieba.lcut(text.lower()):
        t = t.strip()
        if not t or t in STOP or re.fullmatch(r"[\W_]+", t):
            continue
        toks.append(t)
    return toks


class BM25:
    def __init__(self, docs_tokens, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.docs = docs_tokens
        self.N = len(docs_tokens)
        self.avgdl = sum(len(d) for d in docs_tokens) / max(1, self.N)
        self.df = Counter()
        for d in docs_tokens:
            for t in set(d):
                self.df[t] += 1
        self.tf = [Counter(d) for d in docs_tokens]
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in self.df.items()}

    def scores(self, q_tokens):
        s = np.zeros(self.N)
        for t in q_tokens:
            if t not in self.idf:
                continue
            idf = self.idf[t]
            for i, tf in enumerate(self.tf):
                f = tf.get(t, 0)
                if not f:
                    continue
                dl = len(self.docs[i])
                s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / max(1, self.avgdl)))
        return s


def load_index(force=False):
    if _cache["rows"] is not None and not force:
        return _cache["rows"], _cache["bm25"]
    with db.connect(register=False) as conn:
        rows = conn.execute(
            """SELECT chunk_id, doc_id, version, title, doc_type, product_id, work_center,
                      effective_from, effective_to, page, section, content
               FROM doc_chunk"""
        ).fetchall()
    keys = ["chunk_id", "doc_id", "version", "title", "doc_type", "product_id",
            "work_center", "effective_from", "effective_to", "page", "section", "content"]
    rows = [dict(zip(keys, r)) for r in rows]
    tok = [tokenize(r["content"]) for r in rows]
    _cache["rows"] = rows
    _cache["bm25"] = BM25(tok)
    return rows, _cache["bm25"]


def wants_history(q: str) -> bool:
    return bool(re.search(r"上一版|旧版|历史|作废|之前|以前|v1\.\d|版本差异|下调|上调", q))


def effective_ok(row, include_expired: bool):
    if include_expired:
        return True
    today = date.today()
    ef, et = row["effective_from"], row["effective_to"]
    if ef and ef > today:
        return False
    if et and et < today:
        return False
    return True


def match_filters(row, product_ids, work_center, doc_types):
    if product_ids:
        if row["product_id"] and row["product_id"] not in product_ids:
            return False
    # 工位不做硬过滤：同一参数常出现在跨工位文件里（如装配扭矩写在机加 SOP 的 CTQ 段）
    if doc_types and row["doc_type"] not in doc_types:
        return False
    return True


def search(query, product_id=None, work_center=None, doc_types=None,
           top_k=config.TOPK_FINAL, include_expired=None):
    rows, bm25 = load_index()
    if include_expired is None:
        include_expired = wants_history(query)
    pids = None
    if product_id:
        pids = set(product_id) if isinstance(product_id, (list, tuple, set)) else {product_id}

    allowed = [i for i, r in enumerate(rows)
               if effective_ok(r, include_expired) and match_filters(r, pids, work_center, doc_types)]
    if not allowed:
        return []

    q_tokens = tokenize(query)
    lex = bm25.scores(q_tokens)
    lex_rank = [i for i in sorted(allowed, key=lambda i: -lex[i])[: config.TOPK_RECALL] if lex[i] > 0]

    qv = get_model().encode([query], normalize_embeddings=True)[0].astype("float32").tolist()
    with db.connect() as conn:
        vec_rows = conn.execute(
            "SELECT chunk_id, 1 - (embedding <=> %s::vector) AS sim FROM doc_chunk ORDER BY embedding <=> %s::vector LIMIT %s",
            (qv, qv, config.TOPK_RECALL),
        ).fetchall()
    id2idx = {r["chunk_id"]: i for i, r in enumerate(rows)}
    vec_rank = [id2idx[cid] for cid, _ in vec_rows if cid in id2idx]

    rrf = {}
    for lst, w in ((lex_rank, 1.0), (vec_rank, 1.0)):
        for rank, i in enumerate(lst):
            if i not in allowed:
                continue
            rrf[i] = rrf.get(i, 0.0) + w / (config.RRF_K + rank + 1)

    out = []
    for i, score in sorted(rrf.items(), key=lambda kv: -kv[1])[:top_k]:
        r = dict(rows[i])
        r["score"] = round(float(score), 5)
        r["lex"] = round(float(lex[i]), 3)
        out.append(r)
    return out


if __name__ == "__main__":
    for q in ["A型壳体 OP20 精铣主轴转速", "划痕不良根因", "ALM-3012 怎么处理"]:
        print("Q:", q)
        for h in search(q, top_k=3):
            print(f"  {h['score']:.4f} {h['doc_id']}v{h['version']} p{h['page']} {h['section'][:20]} | {h['content'][:60]}")
