#!/usr/bin/env bash
# 在 ~/.bashrc 末尾追加「交互式登录即拉起服务」（幂等）
# 写入时把仓库绝对路径固定下来，避免 .bashrc 缺少 MES_ROOT 时钩子失效。
set -uo pipefail
MARK="# >>> mes-agent autostart >>>"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RC="${HOME:-/root}/.bashrc"

if grep -qF "$MARK" "$RC" 2>/dev/null; then
  echo "[ok] 已存在"
  exit 0
fi

{
  echo ""
  echo "$MARK"
  echo "MES_ROOT=\"$ROOT\""
  echo 'if [ -x "$MES_ROOT/bin/start_all.sh" ] && ! pgrep -f "[v]llm serve" >/dev/null 2>&1; then'
  echo '  nohup bash "$MES_ROOT/bin/start_all.sh" >> "$MES_ROOT/logs/autostart.log" 2>&1 &'
  echo 'fi'
  echo "# <<< mes-agent autostart <<<"
} >> "$RC"

echo "[ok] 已写入 $RC（MES_ROOT=$ROOT）"
