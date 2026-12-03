"""从评测结果里扫「低相关度闸门」阈值：只用 top_score 就能判该不该拒答的程度。

用法：python -m app.calibrate reports/eval_xxx.json
输出：不同阈值下的 拒答召回 / 误拒率 / 综合准确率，以及推荐阈值。
"""
import json
import sys
from pathlib import Path


def main(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = [r for r in data["results"] if "error" not in r and r.get("top_score") is not None]
    rej = [r for r in rows if r["qtype"] == "reject"]
    ans = [r for r in rows if r["qtype"] != "reject"]
    print(f"样本 {len(rows)}（reject {len(rej)} / answerable {len(ans)}）")

    scores = sorted({round(float(r["top_score"]), 2) for r in rows})
    if not scores:
        print("没有 top_score 字段，先用新版 eval 跑一次")
        return
    lo, hi = scores[0], scores[-1]
    print(f"top_score 范围 {lo} ~ {hi}")

    best = None
    print(f"{'阈值':>8} {'拒答召回':>8} {'误拒率':>8} {'综合':>6}")
    step = (hi - lo) / 40 if hi > lo else 1
    t = lo
    while t <= hi + 1e-9:
        rr = sum(1 for r in rej if r["top_score"] < t or r["refused"]) / max(1, len(rej))
        fr = sum(1 for r in ans if r["top_score"] < t and not r["refused"]) / max(1, len(ans))
        combined = rr - fr
        if best is None or combined > best[1]:
            best = (t, combined, rr, fr)
        print(f"{t:>8.2f} {rr:>8.3f} {fr:>8.3f} {combined:>6.3f}")
        t += step

    print(f"\n推荐阈值 {best[0]:.2f}：拒答召回 {best[2]:.3f}，误拒率 {best[3]:.3f}，净收益 {best[1]:.3f}")
    print("把该值写进 app/config.py 的 MIN_SCORE，并把 ENABLE_SCORE_GATE 设为 True")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "reports/latest.json")
