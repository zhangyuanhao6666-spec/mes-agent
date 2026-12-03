#!/usr/bin/env bash
# 一键健康检查：环境、GPU、库、补丁、服务、磁盘
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"
fail=0
ok()   { printf "  \033[32mPASS\033[0m  %s\n" "$1"; }
bad()  { printf "  \033[31mFAIL\033[0m  %s\n" "$1"; fail=$((fail+1)); }

echo "== 磁盘 =="
avail=$(df -Pk "$MES_ROOT" | awk 'NR==2{print int($4/1024)}')
[ "$avail" -gt 3000 ] && ok "数据盘可用 ${avail}MB" || bad "数据盘可用仅 ${avail}MB"

echo "== Python / GPU =="
"$PY" - <<'PY' && ok "torch+GPU" || bad "torch/GPU 异常"
import torch
assert torch.cuda.is_available(), "CUDA 不可用"
x = torch.randn(128, 128, device="cuda"); (x @ x).sum().item()
print("      torch", torch.__version__, "|", torch.cuda.get_device_name(0))
PY

echo "== 关键库 =="
"$PY" - <<'PY'
mods = ["docling", "sentence_transformers", "transformers", "psycopg", "pgvector", "vllm"]
for m in mods:
    try:
        mod = __import__(m)
        print(f"      {m:<22} {getattr(mod,'__version__','?')}")
    except Exception as e:
        print(f"      {m:<22} IMPORT FAIL {e}")
        raise SystemExit(1)
PY
[ $? -eq 0 ] && ok "库导入全部正常" || bad "库导入失败"

echo "== vLLM 补丁 =="
"$PY" "$BIN/patch_vllm.py" --check >/dev/null 2>&1 && ok "补丁在位" || bad "补丁缺失"

echo "== 模型文件 =="
for d in "$VLLM_MODEL" "$MES_ROOT/models/bge-m3"; do
  [ -d "$d" ] && ok "$(basename "$d") $(du -sh "$d" | cut -f1)" || bad "缺模型 $d"
done

echo "== PostgreSQL =="
pg_isready -h "$PGHOST" -p "$PGPORT" >/dev/null 2>&1 && ok "服务运行中" || bad "PostgreSQL 未运行"
su postgres -c "cd /tmp && psql -d $PGDATABASE -tAc \"select extversion from pg_extension where extname='vector'\"" 2>/dev/null | grep -q . \
  && ok "vector 扩展可用" || bad "vector 扩展不可用"
n=$(su postgres -c "cd /tmp && psql -d $PGDATABASE -tAc 'select count(*) from doc_chunk'" 2>/dev/null)
[ "${n:-0}" -gt 0 ] && ok "向量库已入库 ${n} 个块" || bad "向量库为空"

echo "== vLLM 服务 =="
curl -s -m 3 "http://127.0.0.1:$VLLM_PORT/v1/models" | grep -q "$VLLM_SERVED_NAME" \
  && ok "http://127.0.0.1:$VLLM_PORT 可访问（$VLLM_SERVED_NAME）" || bad "vLLM 未响应"

echo "== API 服务 =="
if curl -s -m 8 "http://127.0.0.1:$API_PORT/healthz" | grep -q '"llm":"ok"'; then
  ok "http://127.0.0.1:$API_PORT 可访问"
else
  bad "API 未响应（端口 $API_PORT，跑 bin/start_api.sh）"
fi

echo
[ "$fail" -eq 0 ] && echo "全部通过" || echo "$fail 项失败"
exit "$fail"
