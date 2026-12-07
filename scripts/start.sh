#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_DIR="$ROOT_DIR/.pids"
LOG_DIR="$ROOT_DIR/.logs"
mkdir -p "$PID_DIR" "$LOG_DIR"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT_DIR/.env"
  set +a
fi

PID_FILE="$PID_DIR/backend.pid"
LOG_FILE="$LOG_DIR/backend.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "BlackLive 已在运行 (PID: $(cat "$PID_FILE"))。"
  echo "工作台地址: http://localhost:5180  (备用: http://localhost:8080)"
  exit 0
fi

if command -v lsof >/dev/null 2>&1; then
  for port in 8080 5180; do
    occ_pid="$(lsof -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | head -n 1 || true)"
    if [ -n "$occ_pid" ]; then
      echo "错误: 端口 :$port 已被进程 (PID: $occ_pid) 占用，请先运行 scripts/stop.sh 释放端口。" >&2
      exit 1
    fi
  done
fi

if [ ! -f "$ROOT_DIR/frontend/dist/index.html" ]; then
  echo "=== 构建前端生产静态包 (frontend/dist) ==="
  (cd "$ROOT_DIR/frontend" && npm run build)
fi

BACKEND_PYTHON="$ROOT_DIR/backend/.venv/bin/python"
if [ ! -x "$BACKEND_PYTHON" ]; then
  BACKEND_PYTHON="python3"
fi

echo "=== 启动 BlackLive 统一服务 (:5180 & :8080) ==="
nohup bash -c "cd '$ROOT_DIR/backend' && exec '$BACKEND_PYTHON' main.py" </dev/null >"$LOG_FILE" 2>&1 &
SVC_PID=$!
echo "$SVC_PID" >"$PID_FILE"

wait_for_http() {
  local name="$1"
  local url="$2"
  local max_wait="${3:-30}"
  local elapsed=0
  while ! curl --noproxy '*' -sf "$url" >/dev/null 2>&1; do
    if ! kill -0 "$SVC_PID" 2>/dev/null; then
      echo "错误: $name 进程已退出，请查看日志: $LOG_FILE" >&2
      tail -n 30 "$LOG_FILE" >&2 || true
      exit 1
    fi
    sleep 1
    elapsed=$((elapsed + 1))
    if [ "$elapsed" -ge "$max_wait" ]; then
      echo "错误: $name ($url) 在 ${max_wait}s 内未就绪，请检查日志: $LOG_FILE" >&2
      exit 1
    fi
  done
  echo "$name ($url) 已就绪。"
}

wait_for_http "API (:8080)" "http://127.0.0.1:8080/api/health" 30
wait_for_http "Workbench (:5180)" "http://127.0.0.1:5180/" 30

sleep 2
if ! kill -0 "$SVC_PID" 2>/dev/null; then
  echo "错误: 服务在自检后意外退出，请检查日志: $LOG_FILE" >&2
  exit 1
fi

echo ""
echo "=== BlackLive 启动成功 (PID: $SVC_PID) ==="
echo "工作台地址: http://localhost:5180"
echo "同源备用页: http://localhost:8080"
echo "日志路径:   $LOG_FILE"
