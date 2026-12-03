#!/usr/bin/env bash
# 停止全部服务（[v]llm 写法防止匹配到调用者自身）
set -uo pipefail
pkill -f '[v]llm serve' && echo "[stop] vLLM 已停止" || echo "[ok] vLLM 未在运行"
service postgresql stop >/dev/null 2>&1 && echo "[stop] PostgreSQL 已停止" || true
sleep 1
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
