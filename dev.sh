#!/bin/bash
# ============================================================
# AIGC 漫剧创作平台 · 前后端一键启停脚本 (macOS)
#
# 用法:
#   ./dev.sh start    # 启动前后端
#   ./dev.sh stop     # 停止前后端
#   ./dev.sh restart  # 重启
#   ./dev.sh status   # 查看运行状态
# ============================================================

set -u

# 项目根目录 = 脚本所在目录
ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"

BACKEND_PORT=8000
FRONTEND_PORT=5173
BACKEND_PIDFILE="$LOG_DIR/backend.pid"
FRONTEND_PIDFILE="$LOG_DIR/frontend.pid"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"

# 颜色
GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[OK]${NC} $1"; }
err()  { echo -e "${RED}[FAIL]${NC} $1"; }
warn() { echo -e "${YELLOW}[..]${NC} $1"; }

# 取占用某端口的进程 PID（macOS lsof）
port_pids() { lsof -ti tcp:"$1" 2>/dev/null || true; }

is_running() { port_pids "$1" | grep -q .; }

start_backend() {
  if is_running $BACKEND_PORT; then
    ok "后端已在运行 (端口 $BACKEND_PORT)"
    return
  fi
  if [ ! -x "$BACKEND_DIR/.venv/bin/uvicorn" ]; then
    err "未找到 $BACKEND_DIR/.venv/bin/uvicorn，请先创建虚拟环境并安装依赖"
    return 1
  fi
  warn "启动后端 (端口 $BACKEND_PORT)…"
  (cd "$BACKEND_DIR" && nohup .venv/bin/uvicorn app.main:app \
      --host 127.0.0.1 --port $BACKEND_PORT \
      >> "$BACKEND_LOG" 2>&1 & echo $! > "$BACKEND_PIDFILE")
  sleep 2
  if is_running $BACKEND_PORT; then
    ok "后端已启动  日志: $BACKEND_LOG"
  else
    err "后端启动失败，请查看 $BACKEND_LOG"
    tail -5 "$BACKEND_LOG" 2>/dev/null
  fi
}

start_frontend() {
  if is_running $FRONTEND_PORT; then
    ok "前端已在运行 (端口 $FRONTEND_PORT)"
    return
  fi
  if ! command -v pnpm >/dev/null 2>&1; then
    err "未找到 pnpm，请先安装: npm i -g pnpm"
    return 1
  fi
  warn "启动前端 (端口 $FRONTEND_PORT)…"
  (cd "$FRONTEND_DIR" && nohup pnpm dev --host 0.0.0.0 --port $FRONTEND_PORT \
      >> "$FRONTEND_LOG" 2>&1 & echo $! > "$FRONTEND_PIDFILE")
  sleep 3
  if is_running $FRONTEND_PORT; then
    ok "前端已启动  日志: $FRONTEND_LOG"
  else
    err "前端启动失败，请查看 $FRONTEND_LOG"
    tail -5 "$FRONTEND_LOG" 2>/dev/null
  fi
}

stop_port() {
  local name="$1" port="$2" pidfile="$3"
  local pids
  pids="$(port_pids $port)"
  if [ -z "$pids" ]; then
    ok "$name 未在运行"
  else
    warn "停止 $name (PID: $(echo $pids | tr '\n' ' '))…"
    echo "$pids" | xargs kill 2>/dev/null
    sleep 1
    # 仍存活则强杀
    pids="$(port_pids $port)"
    if [ -n "$pids" ]; then
      echo "$pids" | xargs kill -9 2>/dev/null
      sleep 1
    fi
    if is_running $port; then
      err "$name 停止失败"
    else
      ok "$name 已停止"
    fi
  fi
  rm -f "$pidfile"
}

do_status() {
  echo "———— 服务状态 ————"
  if is_running $BACKEND_PORT; then
    ok "后端  http://127.0.0.1:$BACKEND_PORT   (运行中)"
  else
    warn "后端  http://127.0.0.1:$BACKEND_PORT   (未运行)"
  fi
  if is_running $FRONTEND_PORT; then
    ok "前端  http://127.0.0.1:$FRONTEND_PORT   (运行中)"
  else
    warn "前端  http://127.0.0.1:$FRONTEND_PORT   (未运行)"
  fi
}

case "${1:-}" in
  start)
    start_backend
    start_frontend
    echo ""
    do_status
    echo ""
    echo "访问: http://127.0.0.1:$FRONTEND_PORT   (演示账号 demo@aigc.com / demo1234)"
    ;;
  stop)
    stop_port "前端" $FRONTEND_PORT "$FRONTEND_PIDFILE"
    stop_port "后端" $BACKEND_PORT "$BACKEND_PIDFILE"
    ;;
  restart)
    stop_port "前端" $FRONTEND_PORT "$FRONTEND_PIDFILE"
    stop_port "后端" $BACKEND_PORT "$BACKEND_PIDFILE"
    echo ""
    start_backend
    start_frontend
    echo ""
    do_status
    ;;
  status)
    do_status
    ;;
  *)
    echo "用法: $0 {start|stop|restart|status}"
    exit 1
    ;;
esac
