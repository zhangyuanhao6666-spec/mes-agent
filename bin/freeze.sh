#!/usr/bin/env bash
# 固化当前版本，防止后续 pip install 把环境带偏
set -uo pipefail
BIN="$(cd "$(dirname "$0")" && pwd)"
source "$BIN/env.sh"
"$PY" -m pip freeze --exclude-editable > "$MES_ROOT/requirements.lock.txt"
cat > "$MES_ROOT/requirements.constraints.txt" <<'E'
# 关键版本钉子：升级前先想清楚
torch==2.13.0
vllm==0.31.0
transformers==5.17.0
sentence-transformers==6.3.0
docling==2.153.0
psycopg==3.3.9
pgvector==0.7.4
E
wc -l "$MES_ROOT/requirements.lock.txt"
echo "[ok] 已写入 requirements.lock.txt / requirements.constraints.txt"
