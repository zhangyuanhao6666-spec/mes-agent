"""问答编排：实体识别 → 多路检索 → 确定性查询/兜底 SQL → 带引用回答 → 数值校验。"""
import json
import re
import time

import httpx

from . import config, mes_sql, rerank, tools

SYSTEM = "你是工厂工艺与质量助手，只依据给定资料回答，资料不足就明确说未覆盖。"

SQL_PROMPT = """你是 PostgreSQL 专家。根据表结构写一条只读 SELECT，只输出 SQL，不要解释。

表结构：
{schema}

注意：
- 日期字段是 TEXT，格式 'YYYY-MM-DD HH:MM'，比较时用 detected_ts::timestamp 或 start_ts::timestamp
- 日期字面量写成 DATE '2026-10-01'
- 产品号：A100→P-A100、B100→P-B100、C300→P-C300、D400→P-D400、E500→P-E500
- 划痕的不良代码是 VIS-001
- 统计“不良件数”只能用 defects.qty

示例：
问：2026-10 各产品的报废总数是多少
SELECT w.product_id, SUM(r.qty_scrap) FROM production_records r JOIN work_orders w ON r.wo_id = w.wo_id
WHERE r.start_ts::timestamp >= DATE '2026-10-01' AND r.start_ts::timestamp < DATE '2026-11-01'
GROUP BY w.product_id ORDER BY 2 DESC

问：{question}
SQL:"""

ANSWER_PROMPT = """只依据下面资料回答问题，不得使用资料以外的常识。

资料：
{evidence}

问题：{question}

要求：
1. 先直接回答问题。若问题含多个问点（"和/分别/一致吗/差多少/哪些/什么…什么"），必须逐项答全，一个问点一句，不得只答其中一个；
2. 与问题直接相关的数值、单位、生效日期、依据文件编号要写全，不要只挑一个数字；
3. 若资料覆盖多个对象（不同型号/不同文件），必须分别给出每一方的结论；
4. 若同时出现设计值与检验上下限（如 SOP 写 2.5±0.1、检验标准写 2.4~2.6），优先报设计值并注明检验范围；
5. 最后用一句说明适用范围（型号、工序或工位、文件版本）；
6. 若资料里有 [Q1] 查询结果且不为空，必须直接用它作答；
7. 资料确实不够时，answer 写“文档未覆盖：<缺少什么>”，refused 设为 true；
8. 只输出 JSON：{{"answer":"...","refs":[1,2],"refused":false}}，不要加代码块
"""


_THINK_KW = {"enabled": True}


def llm(messages, temperature=0.1, max_tokens=420):
    payload = {"model": config.LLM_MODEL, "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    if getattr(config, "DISABLE_THINKING", True) and _THINK_KW["enabled"]:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    with httpx.Client(timeout=config.LLM_TIMEOUT) as c:
        r = c.post(f"{config.LLM_BASE}/chat/completions", json=payload)
        if r.status_code == 400 and "chat_template_kwargs" in payload:
            _THINK_KW["enabled"] = False  # 服务端不支持该参数，后续不再带
            payload.pop("chat_template_kwargs")
            r = c.post(f"{config.LLM_BASE}/chat/completions", json=payload)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def extract_entities(q):
    pids = []
    for model in sorted(config.MODEL_TO_PRODUCT, key=len, reverse=True):
        if re.search(re.escape(model) + r"(?![0-9A-Za-z])", q, re.I):
            pids.append(config.MODEL_TO_PRODUCT[model])
    if not pids:
        for name, code in sorted(config.NAME_TO_PRODUCT.items(), key=lambda x: -len(x[0])):
            if name in q:
                pids.append(code)
    pids = list(dict.fromkeys(pids)) or None
    wc = None
    for center, words in config.WORKCENTER_HINTS.items():
        if any(w in q for w in words):
            wc = center
            break
    dts = None
    for dt, words in config.DOC_TYPE_HINTS.items():
        if any(w in q.lower() for w in words):
            dts = [dt]
            break
    return pids, wc, dts


def _doc_type(doc_id):
    """从编号反推文档类型，与 config.DOC_TYPE_HINTS 的键保持一致。"""
    for mark, name in (("-SOP-", "SOP"), ("-INSP-", "INSPECTION"), ("-DWG-", "DRAWING"),
                       ("-8D-", "8D"), ("-ECN-", "ECN"), ("-MAN-", "MANUAL")):
        if mark in doc_id:
            return name
    return None


def _merge_hits(*lists):
    """按 (doc_id, version, page, section) 合并多路结果，同名保留高分。"""
    merged = {}
    for lst in lists:
        for h in lst:
            key = (h["doc_id"], h["version"], h["page"], h["section"])
            if key not in merged or h["score"] > merged[key]["score"]:
                merged[key] = h
    return sorted(merged.values(), key=lambda x: -x["score"])


def retrieve(q, pids, wc, dts, top_k):
    pool = max(top_k * 4, 24)
    # 多型号：分别检索再合并，保证对比题两方都进证据
    if pids and len(pids) > 1:
        merged = {}
        per = max(4, top_k // len(pids))
        for pid in pids:
            for h in tools.search_docs(q, product_id=[pid], work_center=wc, doc_types=dts, top_k=per):
                key = (h["doc_id"], h["version"], h["page"], h["section"])
                if key not in merged or h["score"] > merged[key]["score"]:
                    merged[key] = h
        raw = sorted(merged.values(), key=lambda x: -x["score"])[:pool]
    else:
        # 双路检索：doc_types 是硬过滤，而跨文档题需要的往往正是"问题里没提到的那份文件"
        # （问"检验标准里的保压时间"，8D 的根因就被过滤掉了）。窄路保类型偏好，宽路保覆盖。
        narrow = tools.search_docs(q, product_id=pids, work_center=wc, doc_types=dts, top_k=pool // 2)
        broad = tools.search_docs(q, product_id=pids, doc_types=None, top_k=pool) if dts else []
        raw = _merge_hits(narrow, broad)

    # 不做按页去重：同一页常按 section 切成多段，各自装着不同内容
    # （8D 的 p2 里「D4 根本原因」与「D3 临时遏制」是两个 chunk，删一个就丢了根因）。
    # chunk 级唯一性已由 _merge_hits 保证，这里直接把候选交给重排。
    hits = rerank.rerank(q, raw, top_k * 2)

    # 类型只做温和加权（不做过滤）：命中所问类型优先，但不挤掉其他来源
    if dts:
        for h in hits:
            if _doc_type(h["doc_id"]) in dts:
                h["score"] = h["rerank"] = round(h["rerank"] + 0.04, 4)

    # 问“现在是多少”时，版本变更记录表容易把旧值带进来，降权
    if not re.search(r"上一版|旧版|历史|作废|之前|以前|版本差异|下调|上调", q):
        for h in hits:
            if re.search(r"版本变更|版本记录|修订记录", h["section"] or ""):
                h["score"] *= 0.6

    hits.sort(key=lambda x: -x["score"])
    return hits[:top_k]


QUANT = re.compile(r"多少件|多少次|多少条|几次|几条|统计|排名|最多|占比|良率|数量|合计|汇总|平均|趋势|分布")
NOT_QUANT = re.compile(r"标准|规格|参数|规定|条款|扭矩|转速|温度|压力|尺寸|厚度|直径|深度|怎么|如何|是什么|原因|处置|步骤")


def is_quantitative(q):
    return bool(QUANT.search(q)) and not bool(NOT_QUANT.search(q))


def gen_sql(question):
    try:
        out = llm([{"role": "user", "content": SQL_PROMPT.format(schema=tools.MES_SCHEMA, question=question)}],
                  temperature=0.0, max_tokens=250)
    except Exception as e:
        return None, f"LLM 调用失败: {e}"
    m = re.search(r"(select|with)\b.*", out, re.I | re.S)
    sql = m.group(0) if m else out
    return sql.split("```")[0].strip().rstrip(";"), None


def run_structured(q):
    try:
        r = mes_sql.run(q)
        if r:
            return r, None, f"template:{r['template']}"
        err = None
    except Exception as e:
        err = f"模板执行失败: {e}"
    sql, e2 = gen_sql(q)
    if not sql:
        return None, e2 or err, "none"
    try:
        return tools.query_mes(sql), None, "llm_sql"
    except Exception as e:
        return None, str(e)[:300], "llm_sql"


def build_evidence(hits, sql_result=None, snippet=600):
    lines = []
    for i, h in enumerate(hits, start=1):
        lines.append(f"[E{i}] {h['doc_id']} v{h['version']} 第{h['page']}页 {h['section']}")
        lines.append(h["text"][:snippet])
        lines.append("")
    if sql_result:
        head = " | ".join(sql_result["columns"])
        body = "\n".join(" | ".join(str(c) for c in r) for r in sql_result["rows"][:20])
        lines.append(f"[Q1] 数据库查询结果（{head}）")
        lines.append(body or "(空)")
    return "\n".join(lines)


NUM = re.compile(r"\d+(?:\.\d+)?")


def _derived(value, pool_text):
    try:
        v = float(value)
    except ValueError:
        return False
    vals = []
    for x in NUM.findall(pool_text)[:200]:
        try:
            vals.append(float(x))
        except ValueError:
            continue
    tol = max(0.011, 0.01 * abs(v))
    for i, x in enumerate(vals):
        for y in vals[i + 1:]:
            if abs(abs(x - y) - v) <= tol or abs(x + y - v) <= tol:
                return True
    return False



def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        raw = m.group(0).replace('\\"', '"')
        for cand in (raw, raw.replace("'", '"'), re.sub(r",\s*([}\]])", r"\1", raw)):
            try:
                return json.loads(cand)
            except Exception:
                continue
    return {"answer": t, "refs": [], "refused": False}


def extract_quote(text, answer="", limit=140):
    """从 chunk 里抽一段可读的引用：去掉表头/分隔行/标题前缀，优先含答案数值的行。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if lines and lines[0].startswith("《"):
        lines = lines[1:]

    def is_sep(s):
        return bool(re.fullmatch(r"\|?[\s:|-]*-{2,}[\s:|-]*\|?", s)) and s.count("-") >= 2

    cleaned, i = [], 0
    while i < len(lines):
        cur = lines[i]
        if is_sep(cur):
            i += 1
            continue
        if i + 1 < len(lines) and is_sep(lines[i + 1]) and cur.startswith("|"):
            i += 2  # 跳过表头 + 分隔行
            continue
        cleaned.append(cur)
        i += 1

    nums = [n for n in NUM.findall(answer) if len(n) >= 2]
    hot = [l for l in cleaned if any(n in l for n in nums)]
    # 命中数值越多的行越靠前，避免引到版本记录表这类无关行
    hot.sort(key=lambda l: -sum(1 for n in nums if n in l))
    pick = hot[:2] or cleaned[:2]
    quote = "；".join(l.strip("| ").replace(" | ", " · ") for l in pick)
    quote = re.sub(r"\s+", " ", quote)
    if len(quote) > limit:
        cut = max(quote.rfind("。", 0, limit), quote.rfind("；", 0, limit))
        quote = quote[: cut + 1] if cut > 40 else quote[:limit] + "…"
    return quote


def pick_citations(answer, hits, limit=None):
    limit = limit or getattr(config, "CITATION_LIMIT", 2)
    nums = [n for n in NUM.findall(answer) if len(n) >= 2]
    ranked = sorted(
        ((sum(1 for n in nums if n in h["text"]), -idx, idx, h) for idx, h in enumerate(hits, start=1)),
        reverse=True,
    )
    chosen, covered, seen_doc = [], set(), set()
    for score, _, idx, h in ranked:
        hit_nums = {n for n in nums if n in h["text"]}
        if not hit_nums:
            continue
        if h["doc_id"] in seen_doc:
            continue
        if chosen and hit_nums <= covered:
            continue
        chosen.append(h)
        covered |= hit_nums
        seen_doc.add(h["doc_id"])
        if len(chosen) >= limit:
            break
    if not chosen and hits:
        chosen = [hits[0]]
    cits = [{"kind": "doc", "doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
             "section": h["section"], "quote": extract_quote(h["text"], answer)} for h in chosen]
    return cits, [h["text"] for h in chosen]


def _docs_group(hits, max_docs=3, per_doc=2):
    groups = {}
    for h in hits:
        groups.setdefault(h["doc_id"], []).append(h)
    order = sorted(groups, key=lambda d: -max(x["score"] for x in groups[d]))[:max_docs]
    return [(d, groups[d][:per_doc]) for d in order]


EXTRACT_PROMPT = """下面是《{doc}》中的片段：

{text}

问题：{question}

只从上面片段里摘出能回答问题的原文事实（保留数值、单位、版本号），一行一条，最多 3 条，不要解释。
如果片段里同时出现新旧版本数值，只摘现行版本的数值（例如 v1.2 的 2.5，而不是 v1.1 的 2.8），除非问题明确问历史版本。
如果片段与问题无关，只输出：NONE"""

COMPOSE_PROMPT = """以下是从各份文件中摘出的事实：

{facts}

问题：{question}

要求：
1. 逐条利用这些事实作答，每一方的数值都要给全，并标注来源编号 [D1]；
2. 如果不同文件结论不一致或存在版本差异，直接指出；
3. 事实不足以回答时，answer 写“文档未覆盖：<缺什么>”，refused 设为 true；
4. 只输出 JSON：{{"answer":"...","refs":["D1","D2"],"refused":false}}，不要加代码块
"""


def _prod_mentioned(pid, text):
    for model, code in config.MODEL_TO_PRODUCT.items():
        if code == pid and model.lower() in text.lower():
            return True
    for name, code in config.NAME_TO_PRODUCT.items():
        if code == pid and name in text:
            return True
    return pid in text


def needs_synthesis(question, pids, hits, answer, refused):
    if not getattr(config, "ENABLE_SYNTHESIS", True):
        return False
    docs = {h["doc_id"] for h in hits}
    if len(docs) < 2:
        return False
    if refused:
        return True
    if pids and len(pids) > 1 and any(not _prod_mentioned(p, answer) for p in pids):
        return True
    return False


def synthesize(question, hits):
    """两段式：按文件抽事实 → 合成答案。用于跨文档/对比题。"""
    groups = _docs_group(hits)
    facts, labels = [], {}
    for i, (doc, chunks) in enumerate(groups, start=1):
        text = "\n".join(c["text"][:700] for c in chunks)
        try:
            out = llm([{"role": "user", "content": EXTRACT_PROMPT.format(doc=doc, text=text, question=question)}],
                      temperature=0.0, max_tokens=220).strip()
        except Exception:
            continue
        if not out or out.upper().startswith("NONE") or len(out) < 4:
            continue
        labels[f"D{i}"] = chunks[0]
        facts.append(f"[D{i}] {doc}：{out}")
    if len(facts) < 2:
        return None

    raw = llm([{"role": "system", "content": SYSTEM},
               {"role": "user", "content": COMPOSE_PROMPT.format(facts="\n".join(facts), question=question)}])
    data = parse_json(raw)
    answer = str(data.get("answer", "")).strip()
    refused = bool(data.get("refused")) or bool(re.match(r"^(文档未覆盖|未覆盖|未找到|无法确定|资料不足)", answer))

    cits = []
    for r in data.get("refs") or []:
        key = str(r).strip()
        if not key.startswith("D"):
            key = "D" + re.sub(r"\D", "", key)
        h = labels.get(key)
        if h:
            cits.append({"kind": "doc", "doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
                         "section": h["section"], "quote": extract_quote(h["text"], answer)})
    return {"answer": answer, "refused": refused, "citations": [] if refused else cits,
            "facts": facts}


def _single(question, pids, wc, dts, use_sql, top_k):
    """单次问答（不做对比拆解），对比题的兜底也走这里。"""
    hits = retrieve(question, pids, wc, dts, top_k)
    reranked = any("rerank" in h for h in hits)
    top_score = max((h.get("rerank", 0.0) for h in hits), default=0.0) if reranked else None

    # 低相关度闸门：仅在重排成功时生效（重排失败时分数不可比，不能拿来拒答）
    if (getattr(config, "ENABLE_SCORE_GATE", False) and hits and not use_sql
            and reranked and top_score < getattr(config, "MIN_SCORE", -100)):
        return {
            "answer": f"文档未覆盖：检索到的资料相关度过低（最高分 {top_score:.2f}），无法给出可靠依据。",
            "refused": True, "citations": [], "top_score": top_score, "synthesis": False,
            "evidence": [{"doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
                          "section": h["section"], "score": h["score"]} for h in hits],
            "sql": None, "sql_rows": None, "sql_source": None, "sql_error": None,
            "unsupported_numbers": [], "raw": "gate",
        }

    sql_result, sql_err, sql_source = (None, None, None)
    if use_sql:
        sql_result, sql_err, sql_source = run_structured(question)

    # 模板命中：直接用带口径的确定性答案，不再让模型改写（避免只回一个数字）
    if sql_result and sql_result.get("hint") and str(sql_source).startswith("template:"):
        cite = [{"kind": "sql", "doc_id": "MES 数据库", "version": "—", "page": 0,
                 "section": sql_result.get("source_table", ""),
                 "quote": sql_result["sql"][:400]}]
        return {
            "answer": sql_result["hint"], "refused": False, "citations": cite,
            "evidence": [{"doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
                          "section": h["section"], "score": h["score"]} for h in hits],
            "sql": sql_result["sql"], "sql_rows": sql_result["rows"][:5],
            "sql_source": sql_source, "sql_error": None,
            "unsupported_numbers": [], "raw": "template",
        }

    evidence = build_evidence(hits, sql_result)
    raw = llm([{"role": "system", "content": SYSTEM},
               {"role": "user", "content": ANSWER_PROMPT.format(evidence=evidence or "(无检索结果)", question=question)}])
    data = parse_json(raw)
    answer = str(data.get("answer", "")).strip()
    refused = bool(data.get("refused")) or bool(re.match(r"^(文档未覆盖|未覆盖|未找到|无法确定|资料不足)", answer))

    if refused and sql_result and sql_result["rows"]:
        retry = f"数据库查询结果：{sql_result['columns']} {sql_result['rows'][:20]}\n问题：{question}\n只输出一句话答案。"
        answer = llm([{"role": "user", "content": retry}], temperature=0.0, max_tokens=120).strip()
        refused = bool(re.match(r"^(文档未覆盖|未覆盖|未找到|无法确定|资料不足)", answer))

    citations, full_texts = ([], []) if refused else pick_citations(answer, hits)

    # 跨文档/对比题：走两段式（按文件抽事实 → 合成），必要时替换首轮结果
    synth_used = False
    if needs_synthesis(question, pids, hits, answer, refused):
        try:
            s = synthesize(question, hits)
        except Exception as e:
            s = None
            print("synthesis failed:", e)
        if s and not s["refused"] and len(s["citations"]) >= 2:
            answer, refused, citations = s["answer"], s["refused"], s["citations"]
            full_texts = [c["quote"] for c in citations]
            synth_used = True

    missing = []
    if not refused:
        pool = " ".join(h["text"] for h in hits)
        if sql_result:
            pool += " " + " ".join(" ".join(str(c) for c in row) for row in sql_result["rows"])
        missing = sorted({n for n in NUM.findall(answer) if n not in pool and not _derived(n, pool)})

    return {
        "answer": answer, "refused": refused, "citations": citations,
        "synthesis": synth_used,
        "evidence": [{"doc_id": h["doc_id"], "version": h["version"], "page": h["page"],
                      "section": h["section"], "score": h["score"]} for h in hits],
        "sql": sql_result["sql"] if sql_result else None,
        "sql_rows": sql_result["rows"][:5] if sql_result else None,
        "sql_source": sql_source, "sql_error": sql_err,
        "unsupported_numbers": missing, "raw": raw, "top_score": top_score,
    }


def _strip_other_products(question, keep, pids):
    q = question
    for other in pids:
        if other == keep:
            continue
        for model, code in config.MODEL_TO_PRODUCT.items():
            if code == other:
                q = re.sub(re.escape(model) + r"(?![0-9A-Za-z])", " ", q)
        for name, code in config.NAME_TO_PRODUCT.items():
            if code == other:
                q = q.replace(name, " ")
    q = re.sub(r"^\s*[和与、]\s*", "", q)
    return re.sub(r"\s+", " ", q).strip()


def ask(question, use_sql=None, top_k=None, _pids=None):
    t0 = time.time()
    pids, wc, dts = extract_entities(question)
    if _pids is not None:
        pids = _pids
    want_sql = is_quantitative(question) if use_sql is None else use_sql

    comparison = bool(getattr(config, "ENABLE_COMPARISON", False) and pids and len(pids) > 1 and re.search(r"一样|对比|分别|差异|哪个|和|与|差多少", question))
    if comparison:
        subs = []
        for pid in pids:
            sub_q = _strip_other_products(question, pid, pids)
            subs.append((pid, _single(sub_q, [pid], wc, dts, False, 4)))
        if any(r["refused"] for _, r in subs):
            merged = _single(question, pids, wc, dts, False, 10)
            if not merged["refused"]:
                merged.update({"question": question,
                               "entities": {"product_ids": pids, "work_center": wc, "doc_types": dts},
                               "latency_ms": int((time.time() - t0) * 1000)})
                return merged
        answer = "；".join(f"{pid}：{r['answer']}" for pid, r in subs if not r["refused"]) or "文档未覆盖"
        refused = all(r["refused"] for _, r in subs)
        cites, seen, evidence = [], set(), []
        for _, r in subs:
            for c in r["citations"]:
                key = (c["doc_id"], c["page"])
                if key not in seen:
                    seen.add(key)
                    cites.append(c)
            evidence += r["evidence"]
        return {"question": question, "answer": answer, "refused": refused,
                "citations": [] if refused else cites, "evidence": evidence,
                "sql": None, "sql_rows": None, "sql_source": None, "sql_error": None,
                "unsupported_numbers": [],
                "entities": {"product_ids": pids, "work_center": wc, "doc_types": dts},
                "latency_ms": int((time.time() - t0) * 1000), "raw": ""}

    r = _single(question, pids, wc, dts, want_sql, top_k or config.TOPK_FINAL)
    r.update({"question": question,
              "entities": {"product_ids": pids, "work_center": wc, "doc_types": dts},
              "latency_ms": int((time.time() - t0) * 1000)})
    return r


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "A型壳体 OP20 精铣工序的主轴转速是多少"
    r = ask(q)
    print("ANSWER:", r["answer"])
    print("REFUSED:", r["refused"], "| CIT:", [(c["doc_id"], c["page"]) for c in r["citations"]])
    print("TOP:", [(e["doc_id"], e["page"]) for e in r["evidence"]][:6])
    print("SQL:", (r["sql"] or "")[:90], "| src:", r["sql_source"], "| rows:", r["sql_rows"])
    print("UNSUP:", r["unsupported_numbers"], "|", r["latency_ms"], "ms")
