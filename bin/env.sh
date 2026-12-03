#!/usr/bin/env bash
# 统一环境变量，所有脚本 source 它
# 仓库根目录：优先用外部 MES_ROOT，否则按本脚本位置推断（bin/ 的上一级）
export MES_ROOT="${MES_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
export VENV="$MES_ROOT/.venv"
export PY="$VENV/bin/python"
export HF_HOME="$MES_ROOT/models/hf"
export PIP_CACHE_DIR="$MES_ROOT/.pip-cache"
export TMPDIR="${TMPDIR:-$MES_ROOT/.tmp}"

# 当前模型（可用 bin/use_model.sh 切换）
export VLLM_MODEL="${VLLM_MODEL:-$MES_ROOT/models/qwen3-14b-awq}"
export VLLM_SERVED_NAME=qwen3-14b
export VLLM_GPU_UTIL="${VLLM_GPU_UTIL:-0.70}"

export VLLM_MODEL_QWEN25_14B="$MES_ROOT/models/qwen2.5-14b-awq"
export VLLM_MODEL_QWEN25_7B="$MES_ROOT/models/qwen2.5-7b-awq"
export VLLM_MODEL_QWEN3_14B="$MES_ROOT/models/qwen3-14b-awq"

export VLLM_PORT=8000
export API_PORT="${API_PORT:-6006}"
export PGDATABASE=mesagent
export PGUSER=postgres
export PGPASSWORD=mesagent
export PGHOST=127.0.0.1
export PGPORT=5432
export LOGS="$MES_ROOT/logs"
mkdir -p "$LOGS" "$TMPDIR" "$PIP_CACHE_DIR" 2>/dev/null
