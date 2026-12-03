#!/usr/bin/env bash
# 启动 FastAPI（幂等）
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"

if pgrep -f '[u]vicorn app.api' >/dev/null; then
  echo "[ok] API 已在运行（pid $(pgrep -f '[u]vicorn app.api' | head -1)）"
  exit 0
fi

cd "$MES_ROOT"
nohup "$VENV/bin/uvicorn" app.api:app --host 0.0.0.0 --port "$API_PORT" --workers 1 \
  > "$LOGS/api.log" 2>&1 < /dev/null &
echo "[start] api pid=$!  port=$API_PORT"

for i in $(seq 1 30); do
  sleep 2
  if curl -s -m 2 "http://127.0.0.1:$API_PORT/healthz" >/dev/null 2>&1; then
    echo "[ok] API 就绪"
    curl -s "http://127.0.0.1:$API_PORT/healthz"
    echo
    echo "  本机：http://127.0.0.1:$API_PORT/"
    echo "  AutoDL：控制台 → 自定义服务（6006 端口）"
    exit 0
  fi
done
echo "[fail] API 未就绪，日志："
tail -n 20 "$LOGS/api.log"
exit 1
