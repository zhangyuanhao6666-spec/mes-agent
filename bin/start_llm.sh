#!/usr/bin/env bash
# 启动 vLLM（幂等）。进程匹配用 [v]llm 写法，避免匹配到调用者自身。
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"

if pgrep -f '[v]llm serve' >/dev/null; then
  echo "[ok] vLLM 已在运行（pid $(pgrep -f '[v]llm serve' | head -1)）"
  exit 0
fi

"$PY" "$BIN/patch_vllm.py" --apply || echo "[warn] 补丁检查跳过"

nohup "$VENV/bin/vllm" serve "$VLLM_MODEL" \
  --served-model-name "$VLLM_SERVED_NAME" \
  --port "$VLLM_PORT" \
  --max-model-len 8192 \
  --gpu-memory-utilization "$VLLM_GPU_UTIL" \
  --dtype float16 \
  --quantization awq \
  --enforce-eager \
  > "$LOGS/vllm_serve.log" 2>&1 < /dev/null &
echo "[start] pid=$!  model=$(basename "$VLLM_MODEL")  log=$LOGS/vllm_serve.log"

for i in $(seq 1 90); do
  sleep 5
  if curl -s -m 2 "http://127.0.0.1:$VLLM_PORT/health" >/dev/null 2>&1; then
    echo "[ok] vLLM 就绪，用时 $((i * 5))s"
    exit 0
  fi
  pgrep -f '[v]llm serve' >/dev/null || { echo "[fail] 进程退出，日志尾部："; tail -n 15 "$LOGS/vllm_serve.log"; exit 1; }
done

echo "[fail] 超时未就绪"
tail -n 15 "$LOGS/vllm_serve.log"
exit 1
