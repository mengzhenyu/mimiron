#!/bin/bash
# ============================================================
# Allure 启停脚本 — 常驻 serve + 快照 serve 管理
# 用法:
#   bash scripts/restart_allure.sh                    # 重启常驻 (59884)
#   bash scripts/restart_allure.sh --stop             # 停止常驻
#   bash scripts/restart_allure.sh --start            # 启动常驻 (已运行则不重启)
#   bash scripts/restart_allure.sh --stop-snapshots   # 停掉所有快照 serve
#   bash scripts/restart_allure.sh --serve-stop <dir> # 停指定快照的 serve
# ============================================================

cd "$(dirname "$0")/.." || exit 1

TOOLS_DIR="$(pwd)/tools"
JDK_HOME="$(find "$TOOLS_DIR" -maxdepth 4 -type d -path '*/Contents/Home' 2>/dev/null | sort | head -n1)"
ALLURE_BIN_DIR="$(find "$TOOLS_DIR" -maxdepth 3 -type d -name bin -path '*/allure-*/bin' 2>/dev/null | head -n1)"

if [[ -z "$JDK_HOME" || ! -f "$JDK_HOME/bin/java" ]]; then
    echo "[restart_allure] ❌ 未找到 JDK (tools/ 下), 请先安装"
    exit 1
fi
if [[ -z "$ALLURE_BIN_DIR" || ! -f "$ALLURE_BIN_DIR/allure" ]]; then
    echo "[restart_allure] ❌ 未找到 Allure CLI (tools/ 下), 请先安装"
    exit 1
fi

export JAVA_HOME
export PATH="$JDK_HOME/bin:$ALLURE_BIN_DIR:/usr/bin:/bin"

PORT="59884"
RESULTS_DIR="$(pwd)/allure-results"
REPORT_URL="http://127.0.0.1:${PORT}"
PID_FILE="/tmp/allure-mimiron.pid"
LOG_FILE="/tmp/allure-mimiron.log"

allure_alive() {
    curl -s -o /dev/null -w "%{http_code}" "${REPORT_URL}/" 2>/dev/null | grep -qE "^(200|302)$"
}

do_stop_snapshot_dir() {
    # 停指定快照目录的 serve: dir 或 pid 文件路径
    local target="$1"
    local pid_file=""
    local pid=""
    if [[ -f "$target" ]]; then
        pid_file="$target"
        pid="$(cat "$pid_file")"
    elif [[ -d "$target" ]]; then
        pid_file="$(find "$target" -maxdepth 1 -name '.serve-*.pid' 2>/dev/null | head -1)"
        [[ -n "$pid_file" ]] && pid="$(cat "$pid_file")"
    fi
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
        echo "[restart_allure] 停止快照 serve (pid=$pid, file=$pid_file)"
        kill "$pid" 2>/dev/null
        sleep 1
        kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$pid_file"
}

do_stop_snapshots() {
    # 停掉所有快照 serve (reports/*/.serve-*.pid)
    local count=0
    while IFS= read -r pf; do
        [[ -z "$pf" ]] && continue
        local port pid
        port="$(basename "$pf" | sed -E 's/.*\.serve-([0-9]+)\.pid/\1/')"
        pid="$(cat "$pf" 2>/dev/null || true)"
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            echo "[restart_allure] 停止快照 serve port=$port pid=$pid"
            kill "$pid" 2>/dev/null; sleep 1; kill -9 "$pid" 2>/dev/null || true
            count=$((count + 1))
        fi
        rm -f "$pf"
        pkill -f "allure.*serve.*${port}" 2>/dev/null || true
    done < <(find "$(pwd)/reports" -maxdepth 2 -name '.serve-*.pid' 2>/dev/null)
    echo "[restart_allure] 已停止 $count 个快照 serve"
}

do_stop() {
    if [[ -f "$PID_FILE" ]]; then
        local pid
        pid="$(cat "$PID_FILE")"
        if kill -0 "$pid" 2>/dev/null; then
            echo "[restart_allure] 停止服务 (pid=$pid)..."
            kill "$pid" 2>/dev/null
            sleep 1
        fi
    fi
    pkill -f "allure.*serve.*${PORT}" 2>/dev/null
    rm -f "$PID_FILE"
}

do_start() {
    if allure_alive; then
        echo "[restart_allure] 服务已在运行: ${REPORT_URL}"
        return 0
    fi
    echo "[restart_allure] 启动 allure serve (JAVA_HOME=$JDK_HOME, PORT=$PORT)..."
    echo "[restart_allure] Results = $RESULTS_DIR"
    nohup allure serve "$RESULTS_DIR" --port "$PORT" > "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"

    local ready=false
    for i in $(seq 1 20); do
        if allure_alive; then
            ready=true; break
        fi
        sleep 1
    done

    if $ready; then
        echo "[restart_allure] ✅ 服务已就绪: ${REPORT_URL}"
    else
        echo "[restart_allure] ❌ 启动超时, 日志:"
        tail -15 "$LOG_FILE"
        exit 1
    fi
}

# 解析参数
ACTION="restart"
SERVE_STOP_TARGET=""
for a in "$@"; do
    case "$a" in
        --stop)             ACTION="stop" ;;
        --start)            ACTION="start" ;;
        --stop-snapshots)   ACTION="stop_snapshots" ;;
        --serve-stop)       ACTION="serve_stop" ;;
        --help|-h)
            sed -n '2,12p' "$0"; exit 0 ;;
        *)
            [[ "$ACTION" == "serve_stop" ]] && SERVE_STOP_TARGET="$a" ;;
    esac
done

case "$ACTION" in
    stop)            do_stop ;;
    start)           do_start ;;
    restart)         do_stop; sleep 1; do_start ;;
    stop_snapshots)  do_stop_snapshots ;;
    serve_stop)
        if [[ -z "$SERVE_STOP_TARGET" ]]; then
            echo "[restart_allure] --serve-stop 需要指定快照目录或 .serve-*.pid 文件路径" >&2
            exit 1
        fi
        do_stop_snapshot_dir "$SERVE_STOP_TARGET" ;;
esac
