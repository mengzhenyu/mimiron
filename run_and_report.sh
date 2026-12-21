#!/usr/bin/env bash
# ============================================================
# 观星系统 E2E 测试 - 一键运行 + 自动刷新 Allure 报告 + 生成时间戳快照 + 清理 + 打开
#
# 设计要点 (解决多标签页 / file:// 加载不中的坑):
#   1. 只用 8765 端口的 python http.server 托管 reports/ 目录 (固定端口, 永不重复起)
#   2. allure serve 不用来打开 —— 冷启动 7s + 占内存 + 每次换端口 = 慢 + 多标签
#   3. 最终只 open 一次, 用 python http.server 的 URL (SPA fetch 通过 HTTP, 不会 file:// CORS 拦截)
#
# 用法:
#   bash run_and_report.sh                              # 跑全部测试
#   bash run_and_report.sh tests/ZhiBanGL/test_Team_Settings.py  # 指定单个测试文件
#   bash run_and_report.sh tests/ZhiBanGL/              # 指定测试目录
# 环境变量:
#   HEADLESS=false/true     浏览器有/无头 (默认 false)
#   SNAPSHOT=1/0            是否生成独立快照 (默认 1)
#   SNAPSHOT_PREFIX=xxx     快照目录前缀, 默认根据测试目标推断
#   CLEANUP=1/0             是否清理历史快照, 保留 KEEP_COUNT 个 (默认 1)
#   KEEP_COUNT=3            清理时保留最近几个 (默认 3)
#   AUTO_OPEN=1/0           跑完是否自动在浏览器打开快照 (默认 1, 只开一个标签)
#   STATIC_PORT=8765        python http.server 端口 (默认 8765, 固定)
#   PERMANENT=1/0           是否刷新常驻 allure serve (默认 1, 端口 59884, 不自动 open)
# ============================================================

cd "$(dirname "$0")" || exit 1

export HEADLESS="${HEADLESS:-false}"
export SNAPSHOT="${SNAPSHOT:-1}"
export CLEANUP="${CLEANUP:-1}"
export KEEP_COUNT="${KEEP_COUNT:-3}"
export AUTO_OPEN="${AUTO_OPEN:-1}"
export STATIC_PORT="${STATIC_PORT:-8765}"
export PERMANENT="${PERMANENT:-1}"

# 激活 Allure + Java 环境 (tools/ 下安装, 不污染系统)
# shellcheck disable=SC1091
source "$(dirname "$0")/tools/setup_allure.sh"

# 测试目标: 命令行传入, 或默认跑全部
TEST_TARGET="${*:-tests/}"

# 快照前缀: 取 pytest 参数里第一个非 flag 路径段的 basename, 也可环境变量强制覆盖
if [[ -z "${SNAPSHOT_PREFIX:-}" ]]; then
  SNAPSHOT_PREFIX="all"
  for a in "$@"; do
    [[ "$a" == -* ]] && continue
    [[ "$a" == "--" ]] && continue
    if [[ -f "$a" || -d "$a" || "$a" =~ \.py$ || "$a" =~ /$ ]]; then
      base="$(basename "${a%/}")"
      SNAPSHOT_PREFIX="${base%.py}"
      break
    fi
  done
fi

echo "========================================"
echo "运行测试目标: $TEST_TARGET"
echo "HEADLESS=$HEADLESS   SNAPSHOT=$SNAPSHOT   PREFIX=$SNAPSHOT_PREFIX"
echo "CLEANUP=$CLEANUP (KEEP=$KEEP_COUNT)   AUTO_OPEN=$AUTO_OPEN   STATIC_PORT=$STATIC_PORT"
echo "========================================"

# ===== 1. 运行测试 =====
venv/bin/python -m pytest $TEST_TARGET -v \
    --alluredir=./allure-results \
    --clean-alluredir

TEST_EXIT_CODE=$?
if [ $TEST_EXIT_CODE -ne 0 ]; then
    echo "========================================"
    echo "⚠️  测试存在失败用例 (exit code: $TEST_EXIT_CODE)"
    echo "========================================"
fi

# ===== 2. 生成带时间戳的独立快照 =====
# 不再 --serve / --open: 直接生成本地目录, 后面用 python http.server 统一托管
LATEST_SNAPSHOT=""
if [[ "$SNAPSHOT" == "1" ]]; then
    echo ""
    echo "========================================"
    echo "生成独立快照 (prefix=$SNAPSHOT_PREFIX, serve=0, open=0)..."
    echo "========================================"

    bash tools/allure_snapshot.sh --prefix="$SNAPSHOT_PREFIX" 2>&1 || true

    # 拿最新快照路径 (生成好的那个)
    LATEST_SNAPSHOT="$(ls -dt reports/*/ 2>/dev/null | head -1)"
fi

# ===== 2.5 清理历史快照 (只保留最近 KEEP_COUNT 次) =====
if [[ "$CLEANUP" == "1" && "$SNAPSHOT" == "1" && -f tools/cleanup_reports.sh ]]; then
    echo ""
    echo "========================================"
    echo "清理历史报告 (KEEP=$KEEP_COUNT)..."
    echo "========================================"
    KEEP="$KEEP_COUNT" bash tools/cleanup_reports.sh 2>&1 || true
fi

# ===== 3. 起/保活 python http.server (固定端口, 托管整个 mimiron 目录) =====
# 为什么不用 allure serve:
#   - allure serve 冷启动 5~7s (java build temp 目录)
#   - 每次换端口 = 浏览器多标签
#   - python http.server 秒起, 静态 Allure 报告 (index.html + data/*.json) 直接能 fetch
STATIC_SERVER_PID="/tmp/allure-static-${STATIC_PORT}.pid"
ensure_static_server() {
    local pid dir
    dir="$(pwd)"

    # === 双重验证: PID 文件 + lsof 端口监听 ===
    #   单靠 PID 文件不可靠 —— 脚本退出后 nohup 进程可能被杀, PID 文件仍留僵尸 PID
    pid=""
    if [[ -f "$STATIC_SERVER_PID" ]]; then
        pid="$(cat "$STATIC_SERVER_PID" 2>/dev/null | tr -d '[:space:]')"
    fi

    local pid_alive=false
    local port_alive=false

    # 1) PID 是否还活着
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
        pid_alive=true
    fi
    # 2) 端口是否真的在监听（比 PID 更可信）
    if lsof -iTCP:"${STATIC_PORT}" -sTCP:LISTEN -t 2>/dev/null | grep -q .; then
        port_alive=true
    fi

    if $port_alive && $pid_alive; then
        echo "[static_server] 已在运行 pid=$pid port=$STATIC_PORT (双重校验通过)"
        return 0
    fi

    # 端口被其他进程占用但 PID 不匹配 —— 杀掉
    if $port_alive; then
        local old_pid
        old_pid="$(lsof -iTCP:"${STATIC_PORT}" -sTCP:LISTEN -t 2>/dev/null | head -1)"
        echo "[static_server] 端口 $STATIC_PORT 被旧进程 $old_pid 占用, 清理..."
        kill "$old_pid" 2>/dev/null; sleep 1; kill -9 "$old_pid" 2>/dev/null
    fi

    # === 起新的 —— 三重保险彻底脱离 shell ===
    #   问题: 纯 nohup 在脚本退出时仍被沙箱/终端清理
    #   方案: nohup + </dev/null + disown + 子 shell 包裹, macOS/Linux 通用
    rm -f "$STATIC_SERVER_PID"
    (
        nohup python3 -m http.server "$STATIC_PORT" --directory "$dir" \
            </dev/null > "/tmp/allure-static-${STATIC_PORT}.log" 2>&1 &
        disown
        echo $! > "$STATIC_SERVER_PID"
    )

    # 等就绪 (最多 15s)
    for i in $(seq 1 15); do
        if curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${STATIC_PORT}/" 2>/dev/null | grep -qE "^(200|302)$"; then
            local new_pid
            new_pid="$(cat "$STATIC_SERVER_PID" 2>/dev/null)"
            # 再做一次端口校验确认进程真的监听了
            if lsof -iTCP:"${STATIC_PORT}" -sTCP:LISTEN -t 2>/dev/null | grep -q .; then
                echo "[static_server] ✅ 已启动 pid=$new_pid port=$STATIC_PORT (setsid + 端口双重校验)"
                return 0
            fi
        fi
        sleep 1
    done
    echo "[static_server] ❌ 启动超时, 日志:" >&2
    tail -10 "/tmp/allure-static-${STATIC_PORT}.log" >&2
    return 1
}

echo ""
echo "========================================"
echo "保活静态 HTTP 服务 (port $STATIC_PORT)..."
echo "========================================"
ensure_static_server || true

# ===== 4. 常驻 allure serve (可选, 监听 allure-results) =====
# 只刷新, 不自动 open —— 避免多标签
if [[ "$PERMANENT" == "1" && -f scripts/restart_allure.sh ]]; then
    echo ""
    echo "========================================"
    echo "刷新常驻 Allure serve (port 59884, 不自动 open)..."
    echo "========================================"
    bash scripts/restart_allure.sh || true
fi

# ===== 5. 最终只 open 一次 (快照优先, 用 python http.server URL) =====
if [[ "$AUTO_OPEN" == "1" ]] && command -v open >/dev/null 2>&1; then
    echo ""
    echo "========================================"
    echo "打开报告 (只开一个标签)..."
    echo "========================================"

    URL=""
    if [[ -n "$LATEST_SNAPSHOT" && -d "$LATEST_SNAPSHOT" ]]; then
        # 快照 URL: http://127.0.0.1:8765/reports/test_Leave_Balances-20261123-162722/index.html
        REL="${LATEST_SNAPSHOT#$(pwd)/}"
        URL="http://127.0.0.1:${STATIC_PORT}/${REL}index.html"
        echo "→ 快照: $URL"
    elif [[ "$PERMANENT" == "1" ]]; then
        URL="http://127.0.0.1:59884/"
        echo "→ 常驻 serve: $URL"
    fi

    if [[ -n "$URL" ]]; then
        # 避免多标签: 如果已有同路径的 tab, macOS open 会复用
        open "$URL"
        echo "✅ 已触发 open (若浏览器已有相同标签, 会自动复用, 不会重复开)"
    fi
fi

exit $TEST_EXIT_CODE
