"""评测：Recall@K / 答案命中（数值+文本）/ 引用正确 / 拒答准确 / 延迟。"""
import csv
import json
import re
import statistics
import sys
import time
from pathlib import Path

import jieba

from . import agent, config

NUM = re.compile(r"\d+(?:\.\d+)?")
# 文档号 / 日期 / 版本号 里的数字不是“实质数值”，比对前先剔除，避免误判
NOISE = re.compile(
    r"DOC-[A-Z0-9\-]+|8D-\d{4}-\d{3}|ECN-\d{4}-\d{3}|ALM-\d{4}|LOT-\d{4}-\d{4}|RC-\d{2}"
    r"|\bv\d+(?:\.\d+)?|\b20\d{2}[-/年]\d{1,2}(?:[-/月]\d{1,2})?"
)
STOP = set("的 了 是 在 和 与 及 或 对 中 上 下 为 以 按 从 到 之 其 这 那 有 无 不 要 应 可 需 于 请 问 什么 多少 如何 怎么".split())


def load_cases():
    path = config.DATA / "03_eval" / "eval_questions.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def parse_sources(src):
    out = set()
    for part in [p.strip() for p in (src or "").split(";") if p.strip()]:
        if part.upper().startswith("SQL:") or "#p" not in part:
            continue
        left, pg = part.rsplit("#p", 1)
        doc = left.split("@")[0]
        try:
            out.add((doc, int(pg)))
        except ValueError:
            continue
    return out


def numbers(text):
    cleaned = NOISE.sub(" ", text or "")
    return set(NUM.findall(cleaned))


def spans(text):
    """把“2.4 至 2.6 / 2.4~2.6 / 2.4-2.6”解析成区间，区间命中即视为数值命中。"""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:至|到|~|～|-|—)\s*(\d+(?:\.\d+)?)", text or ""):
        try:
            a, b = float(m.group(1)), float(m.group(2))
        except ValueError:
            continue
        if b > a:
            out.append((a, b))
    return out


def _as_num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def num_hit_ratio(expected_text, answer_text):
    """期望数值被答案覆盖的比例。

    按数值比较而非字符串：`30.0` 与 `30` 是同一个量，早期按字符串比对会把它们判成
    不相等，属于判分器缺陷（答案写 30.0、标准答案写 30 时被误判为漏答）。
    """
    exp = numbers(expected_text)
    if not exp:
        return None
    got = numbers(answer_text)
    got_f = {v for v in (_as_num(g) for g in got) if v is not None}
    rs = spans(answer_text)
    hit = 0
    for e in exp:
        if e in got:                      # 字符串精确命中
            hit += 1
            continue
        ev = _as_num(e)
        if ev is None:
            continue
        if ev in got_f:                   # 数值等价命中（30.0 == 30）
            hit += 1
            continue
        if any(a <= ev <= b for a, b in rs):   # 落在答案给出的区间内
            hit += 1
    return hit / len(exp)


def toks(text):
    return {t for t in jieba.lcut(text or "") if t.strip() and t not in STOP and not re.fullmatch(r"[\W_]+", t)}


def text_overlap(expected, actual):
    e, a = toks(expected), toks(actual)
    if not e:
        return None
    return len(e & a) / len(e)


def evaluate(limit=None, k=8):
    cases = load_cases()
    if limit:
        cases = cases[:limit]
    results, t0 = [], time.time()

    for c in cases:
        qid, q, qtype = c["qid"], c["question"], c["qtype"]
        try:
            r = agent.ask(q, use_sql=(qtype == "doc_db"))
        except Exception as e:
            results.append({"qid": qid, "qtype": qtype, "error": str(e)[:300]})
            print(f"{qid} ERROR {e}")
            continue

        exp_docs = parse_sources(c["expected_source"])
        got = {(e["doc_id"], e["page"]) for e in r["evidence"][:k]}
        hit = bool(exp_docs & got) if exp_docs else None

        exp_nums = numbers(c["expected_answer"])
        num_hit = num_hit_ratio(c["expected_answer"], r["answer"])
        ov = text_overlap(c["expected_answer"], r["answer"])

        cited = {(x["doc_id"], x["page"]) for x in r["citations"]}
        cite_ok = bool(cited & exp_docs) if (exp_docs and not r["refused"]) else None

        if qtype == "reject":
            correct = r["refused"]
        else:
            # 数值命中与文本重合取较优者：cross_doc 的期望答案常含文档号/日期等辅助数字
            cands = [v for v in (num_hit, ov) if v is not None]
            score = max(cands) if cands else None
            correct = (not r["refused"]) and score is not None and score >= 0.5

        results.append({
            "qid": qid, "qtype": qtype, "question": q, "answer": r["answer"],
            "refused": r["refused"], "recall_hit": hit, "num_hit": num_hit, "text_overlap": ov,
            "citation_ok": cite_ok, "correct": correct,
            "latency_ms": r["latency_ms"], "unsupported": r["unsupported_numbers"],
            "sql": (r["sql"] or "")[:300], "sql_error": r["sql_error"],
            "expected": c["expected_answer"], "expected_source": c["expected_source"],
            "cited": sorted(cited), "top_score": r.get("top_score"), "evidence": [(e["doc_id"], e["page"]) for e in r["evidence"][:k]],
        })
        print(f"{qid} {qtype:<9} correct={correct} recall={hit} num={num_hit} ov={ov and round(ov,2)} {r['latency_ms']}ms")

    def rate(key, subset=None):
        rows = [r for r in results if "error" not in r and (subset is None or r["qtype"] == subset)]
        vals = [r[key] for r in rows if r.get(key) is not None]
        return round(sum(1 for v in vals if v is True) / len(vals), 3) if vals else None

    reject_rows = [r for r in results if "error" not in r and r["qtype"] == "reject"]
    summary = {
        "n": len(results),
        "errors": sum(1 for r in results if "error" in r),
        "recall_at_k": rate("recall_hit"),
        "citation_correct": rate("citation_ok"),
        "refusal_accuracy": round(sum(1 for r in reject_rows if r["refused"]) / len(reject_rows), 3) if reject_rows else None,
        "answer_accuracy": round(
            sum(1 for r in results if "error" not in r and r["qtype"] != "reject" and r["correct"]) /
            max(1, sum(1 for r in results if "error" not in r and r["qtype"] != "reject")), 3),
        "overall_correct": rate("correct"),
        "by_type": {t: rate("correct", t) for t in ["direct", "cross_doc", "doc_db", "reject"]},
        "latency_p50_ms": int(statistics.median([r["latency_ms"] for r in results if "latency_ms" in r])),
        "latency_p95_ms": (lambda xs: xs[min(len(xs) - 1, max(0, int(0.95 * len(xs))))] if xs else 0)(sorted(r["latency_ms"] for r in results if "latency_ms" in r)),
        "elapsed_s": round(time.time() - t0, 1),
        "k": k,
    }
    # ---- 细分指标 ----
    answered = [r for r in results if "error" not in r and r["qtype"] != "reject"]
    refused_rows = [r for r in results if "error" not in r and r["refused"]]
    summary["model"] = config.LLM_MODEL
    summary["refusal_precision"] = (round(sum(1 for r in refused_rows if r["qtype"] == "reject") / len(refused_rows), 3)
                                    if refused_rows else None)
    cp, cr = [], []
    for r in answered:
        exp = parse_sources(r["expected_source"])
        if not exp:
            continue
        cited = set(r["cited"])
        if cited:
            cp.append(len(cited & exp) / len(cited))
        cr.append(len(cited & exp) / len(exp))
    summary["citation_precision"] = round(sum(cp) / len(cp), 3) if cp else None
    summary["citation_recall"] = round(sum(cr) / len(cr), 3) if cr else None
    summary["unsupported_rate"] = round(
        sum(1 for r in answered if r.get("unsupported")) / max(1, len(answered)), 3)
    summary["avg_answer_chars"] = int(sum(len(r.get("answer", "")) for r in answered) / max(1, len(answered)))

    return summary, results


def write_report(summary, results):
    out_dir = Path(config.ROOT) / "reports"
    out_dir.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    (out_dir / f"eval_{stamp}.json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")

    fails = [r for r in results if "error" not in r and not r["correct"]]
    md = [f"# 评测报告 {stamp}", "", "## 汇总", ""]
    for k, v in summary.items():
        md.append(f"- **{k}**: {v}")
    md += ["", f"## 失败样本（{len(fails)} 条）", ""]
    for r in fails[:25]:
        md.append(f"### {r['qid']} [{r['qtype']}] {r['question']}")
        md.append(f"- 期望：{r['expected']}")
        md.append(f"- 实际：{r['answer'][:200]}")
        md.append(f"- 期望来源：{r['expected_source']} | 实际引用：{r['cited']}")
        md.append("")
    path = out_dir / f"eval_{stamp}.md"
    path.write_text("\n".join(md), encoding="utf-8")
    return path


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    s, rs = evaluate(limit=lim)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    print("report:", write_report(s, rs))
