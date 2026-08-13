#!/usr/bin/env bash
# stop_all.sh — stop every Saksham service started by start_all.sh
cd "$(dirname "$0")"
for svc in frontend gateway litellm intelligence_api; do
  f="logs/$svc.pid"
  if [ -f "$f" ]; then
    pid=$(cat "$f")
    if kill -0 "$pid" 2>/dev/null; then
      # kill the whole process group (npm spawns children)
      pkill -P "$pid" 2>/dev/null || true
      kill "$pid" 2>/dev/null || true
      echo "stopped $svc (pid $pid)"
    fi
    rm -f "$f"
  fi
done
# safety net for anything orphaned
pkill -f "next-server" 2>/dev/null || true
echo "done"
