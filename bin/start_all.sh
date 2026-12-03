#!/usr/bin/env bash
# 启动全部：PG + vLLM + API + 体检
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
bash "$BIN/start_pg.sh"
bash "$BIN/start_llm.sh"
bash "$BIN/start_api.sh"
echo
bash "$BIN/doctor.sh"
