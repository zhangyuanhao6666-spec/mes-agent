#!/usr/bin/env bash
# 切换生成模型：use_model.sh 7b|14b|q3
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"

case "${1:-}" in
  7b)  TARGET="$VLLM_MODEL_QWEN25_7B";  NAME=qwen2.5-7b;  UTIL=0.68 ;;
  14b) TARGET="$VLLM_MODEL_QWEN25_14B"; NAME=qwen2.5-14b; UTIL=0.85 ;;
  q3)  TARGET="$VLLM_MODEL_QWEN3_14B";  NAME=qwen3-14b;   UTIL=0.70 ;;
  *)   echo "用法: $0 7b|14b|q3"; exit 2 ;;
esac
[ -d "$TARGET" ] || { echo "[fail] 模型不存在: $TARGET"; exit 1; }

sed -i "s|^export VLLM_MODEL=.*|export VLLM_MODEL=\"$TARGET\"|" "$BIN/env.sh"
sed -i "s|^export VLLM_SERVED_NAME=.*|export VLLM_SERVED_NAME=$NAME|" "$BIN/env.sh"
sed -i "s|^export VLLM_GPU_UTIL=.*|export VLLM_GPU_UTIL=\"\${VLLM_GPU_UTIL:-$UTIL}\"|" "$BIN/env.sh"

pkill -f '[v]llm serve' 2>/dev/null
for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -f '[v]llm serve' >/dev/null || break; sleep 2; done
bash "$BIN/start_llm.sh"
sed -i "s|LLM_MODEL\", \"qwen[^\"]*\"|LLM_MODEL\", \"$NAME\"|" "$MES_ROOT/app/config.py" 2>/dev/null || true
pkill -f '[u]vicorn app.api' 2>/dev/null; sleep 1
bash "$BIN/start_api.sh" | tail -2
echo "[ok] 已切换到 $NAME（gpu-util=$UTIL）"
