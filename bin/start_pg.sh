#!/usr/bin/env bash
# 启动 PostgreSQL 并确保 mesagent 库 + vector 扩展就绪
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"

if pg_isready -h "$PGHOST" -p "$PGPORT" >/dev/null 2>&1; then
  echo "[ok] PostgreSQL 已在运行"
else
  service postgresql start >/dev/null 2>&1 || pg_ctlcluster 14 main start
  for i in $(seq 1 20); do
    pg_isready -h "$PGHOST" -p "$PGPORT" >/dev/null 2>&1 && break
    sleep 1
  done
  echo "[start] PostgreSQL 已启动"
fi

exists=$(su postgres -c "cd /tmp && psql -tAc \"SELECT 1 FROM pg_database WHERE datname='$PGDATABASE'\"" 2>/dev/null)
[ "$exists" = "1" ] || su postgres -c "cd /tmp && createdb $PGDATABASE"
su postgres -c "cd /tmp && psql -d $PGDATABASE -c 'CREATE EXTENSION IF NOT EXISTS vector;'" >/dev/null 2>&1
ver=$(su postgres -c "cd /tmp && psql -d $PGDATABASE -tAc \"select extversion from pg_extension where extname='vector'\"" 2>/dev/null)
echo "[ok] 库 $PGDATABASE / 扩展 vector ${ver:-未安装} 就绪"
