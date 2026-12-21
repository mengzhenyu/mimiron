#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# 一键把 allure-results 生成为带时间戳的独立快照, 可选自动 serve + 打开
# 用法:
#   bash tools/allure_snapshot.sh                              # 只生成静态目录
#   bash tools/allure_snapshot.sh --serve                      # 生成后起 allure serve (推荐, 避开 file:// 下 fetch CORS)
#   bash tools/allure_snapshot.sh --serve --open               # serve 完直接在浏览器打开
#   bash tools/allure_snapshot.sh <results_dir> --prefix=tag   # 指定结果目录 + 自定义前缀
# 环境变量:
#   SERVE=1/0        等同于 --serve, 默认 0
#   OPEN=1/0         等同于 --open, 默认 0
#   SERVE_PORT=0     起始端口, 会自动探测空闲 (默认 59885)
#   KEEP_OLD=1/0     启动新 serve 时是否保留同前缀的旧 serve, 默认 0 (自动停旧)
# 生成后目录:
#   reports/test_Leave_Balances-20261123-160000/
#     ├── index.html  data/  widgets/  ...
#     └── _results/                 # 原始 JSON, serve 就是吃这个目录
# 服务管理:
#   bash scripts/restart_allure.sh --stop-snapshots   # 停掉所有快照 serve
#   bash scripts/restart_allure.sh --serve-stop <dir>  # 停指定快照的 serve

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck disable=SC1091
source "$SCRIPT_DIR/setup_allure.sh"

# ---- 解析参数 ----
RESULTS_DIR=""
PREFIX="allure-report"
SERVE="${SERVE:-0}"
OPEN="${OPEN:-0}"
SERVE_PORT_START="${SERVE_PORT:-59885}"
KEEP_OLD="${KEEP_OLD:-0}"

for arg in "$@"; do
    case "$arg" in
        --serve)       SERVE=1 ;;
        --open)        OPEN=1 ;;
        --no-serve)    SERVE=0 ;;
        --no-open)     OPEN=0 ;;
        --prefix=*)    PREFIX="${arg#*=}" ;;
        --prefix)      shift; PREFIX="${1:-allure-report}" ;;
        *)             RESULTS_DIR="$arg" ;;
    esac
done
RESULTS_DIR="${RESULTS_DIR:-$REPO_ROOT/allure-results}"

if [[ ! -d "$RESULTS_DIR" ]] || ! compgen -G "$RESULTS_DIR/*-result.json" > /dev/null; then
  echo "[allure_snapshot] 结果目录为空或不存在: $RESULTS_DIR" >&2
  exit 1
fi

# ---- 目标目录 ----
TS="$(date +%Y%m%d-%H%M%S)"
REPORT_ROOT="$REPO_ROOT/reports"
TARGET="$REPORT_ROOT/${PREFIX}-${TS}"
mkdir -p "$TARGET"

echo "[allure_snapshot] RESULTS = $RESULTS_DIR"
echo "[allure_snapshot] TARGET  = $TARGET"

# ---- 1. 生成独立报告 ----
allure generate "$RESULTS_DIR" -o "$TARGET" --clean 2>&1 | tail -1

# ---- 2. 快照原始 JSON ----
mkdir -p "$TARGET/_results"
cp -R "$RESULTS_DIR"/. "$TARGET/_results/"
echo "[allure_snapshot] ✓ 原始结果已快照到 $TARGET/_results/ ($(ls "$TARGET/_results/"*-result.json 2>/dev/null | wc -l | tr -d ' ') 条)"

# ---- 3. 可选: 停旧 serve (同前缀) ----
if [[ "$SERVE" == "1" && "$KEEP_OLD" != "1" ]]; then
  OLD_PIDS=$(find "$REPORT_ROOT" -maxdepth 2 -name ".serve-*.pid" 2>/dev/null \
    | grep -E "/${PREFIX}-[0-9]{8}-[0-9]{6}\.serve-[0-9]+\.pid$" || true)
  for pf in $OLD_PIDS; do
    port="$(basename "$pf" | sed -E 's/.*\.serve-([0-9]+)\.pid/\1/')"
    pid="$(cat "$pf" 2>/dev/null || true)"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      echo "[allure_snapshot] 停止旧 serve (prefix=$PREFIX, port=$port, pid=$pid)"
      kill "$pid" 2>/dev/null || true
      sleep 1
      kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$pf"
    # 保险: pkill 兜底
    pkill -f "allure.*serve.*${port}" 2>/dev/null || true
  done
fi

# ---- 4. 可选: 启动 serve ----
SERVE_URL=""
if [[ "$SERVE" == "1" ]]; then
  # 找空闲端口 (起始 SERVE_PORT_START, 最多试 20 个)
  PORT="$SERVE_PORT_START"
  for _ in $(seq 1 20); do
    if ! curl -s -o /dev/null "http://127.0.0.1:${PORT}/" 2>/dev/null; then
      break
    fi
    PORT=$((PORT + 1))
  done

  PID_FILE="$TARGET/.serve-${PORT}.pid"
  LOG_FILE="/tmp/allure-snapshot-${PREFIX}-${PORT}.log"

  echo "[allure_snapshot] 启动 allure serve --port=${PORT} ..."
  nohup allure serve "$TARGET/_results" --port "$PORT" > "$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"

  READY=false
  for i in $(seq 1 25); do
    if curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${PORT}/" 2>/dev/null | grep -qE "^(200|302)$"; then
      READY=true; break
    fi
    sleep 1
  done

  if $READY; then
    SERVE_URL="http://127.0.0.1:${PORT}/"
    echo "[allure_snapshot] ✅ serve 就绪: $SERVE_URL  (pid=$(cat "$PID_FILE"))"
  else
    echo "[allure_snapshot] ❌ serve 启动超时, 日志:"
    tail -15 "$LOG_FILE"
    SERVE_URL=""
  fi
fi

# ---- 5. 可选: 打开浏览器 ----
if [[ "$OPEN" == "1" && -n "$SERVE_URL" ]]; then
  if command -v open >/dev/null 2>&1; then
    echo "[allure_snapshot] open $SERVE_URL"
    open "$SERVE_URL"
  else
    echo "[allure_snapshot] 非 macOS 环境, 跳过自动打开. 请手动访问: $SERVE_URL"
  fi
fi

# ---- 最终输出 ----
echo ""
echo "============================================"
echo "✅ 快照已生成: $TARGET"
if [[ -n "$SERVE_URL" ]]; then
  echo "✅ HTTP 访问: $SERVE_URL"
  echo "   (推荐, SPA 需要 HTTP 协议, file:// 下 fetch 会被 CORS 拦截)"
fi
echo ""
echo "其他打开方式:"
echo "  直接打开文件:  open $TARGET/index.html   # ⚠️ 可能卡在 '加载中...'"
echo "  手动起服务:    cd $REPORT_ROOT && python3 -m http.server 8000"
echo "  停此快照 serve: bash scripts/restart_allure.sh --serve-stop $TARGET"
echo "============================================"
