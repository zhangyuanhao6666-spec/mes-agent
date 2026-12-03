"""并发压测：登录 + 混合问句，统计成功率与延迟分位。"""
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://127.0.0.1:6006"
QUESTIONS = [
    "A型壳体 OP20 精铣工序的主轴转速是多少",
    "M3×8 螺钉的拧紧力矩是多少",
    "8D-2026-007 划痕不良的根本原因是什么",
    "白班和夜班的良率分别是多少",
    "ALM-1021 报警怎么处理",
    "D型法兰的密封面粗糙度要求是多少",
    "从未产生过任何报警的设备有几台",
    "不良数量超过 1000 件的工位有几个",
]


def login():
    req = urllib.request.Request(
        BASE + "/login",
        data=json.dumps({"username": "process01", "password": "pe123"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["token"]


def ask(args):
    token, q = args
    t0 = time.time()
    req = urllib.request.Request(
        BASE + "/chat",
        data=json.dumps({"question": q}).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            body = json.load(r)
        return time.time() - t0, r.status == 200 and bool(body.get("answer")), None
    except urllib.error.HTTPError as e:
        return time.time() - t0, False, f"HTTP {e.code}"
    except Exception as e:
        return time.time() - t0, False, type(e).__name__


def main():
    concurrency = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    token = login()
    tasks = [(token, QUESTIONS[i % len(QUESTIONS)]) for i in range(concurrency * rounds)]

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        results = list(ex.map(ask, tasks))
    wall = time.time() - t0

    lat = sorted(r[0] for r in results)
    ok = sum(1 for r in results if r[1])
    errs = [r[2] for r in results if r[2]]
    p50 = statistics.median(lat)
    p95 = lat[min(len(lat) - 1, int(len(lat) * 0.95))]

    print(f"并发 {concurrency} × {rounds} 轮 = {len(tasks)} 请求，墙钟 {wall:.1f}s")
    print(f"成功 {ok}/{len(tasks)}（{ok/len(tasks)*100:.1f}%），QPS {len(tasks)/wall:.2f}")
    print(f"延迟 P50 {p50*1000:.0f}ms  P95 {p95*1000:.0f}ms  max {lat[-1]*1000:.0f}ms")
    if errs:
        print("错误：", {e: errs.count(e) for e in set(errs)})


if __name__ == "__main__":
    main()
