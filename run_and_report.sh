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

# ===== 3. 起/保活静态 HTTP 服务 (launchctl 托管 + TCC 安全目录) =====
# 为什么不用 allure serve / nohup:
#   1) allure serve 冷启动慢且每次换端口 = 浏览器多标签;
#   2) 由 Agent/CI 的 Shell 启动的后台进程, 会随命令结束被整体回收,
#      即使 nohup/disown/双 fork 也逃不掉, 表现为"报告刚打开就 ERR_CONNECTION_REFUSED";
#      改用 launchctl 提交给 launchd 托管, 进程不再隶属于当前 Shell, 可长期存活.
#   3) launchd 进程默认没有"桌面/文稿"目录访问权限 (TCC), 直接托管项目目录会 404;
#      因此把快照同步到 ~/Library/Caches/mimiron-reports 再托管.
CACHE_ROOT="$HOME/Library/Caches/mimiron-reports"
CACHE_MARKER=".mimiron-report-server"
LAUNCHD_LABEL="mimiron-report-${STATIC_PORT}"

ensure_static_server() {
    local code old_pid
    mkdir -p "$CACHE_ROOT/reports"
    printf 'mimiron report server %s\n' "$(date '+%F %T')" > "$CACHE_ROOT/$CACHE_MARKER"

    # === 已有 launchd 服务优先复用 (用标记文件确认根目录正确) ===
    if curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${STATIC_PORT}/${CACHE_MARKER}" 2>/dev/null | grep -qE "^(200|302)$"; then
        echo "[static_server] 已在运行 port=$STATIC_PORT (launchd 托管), 复用"
        return 0
    fi

    # === 清理旧 job / 僵尸监听 ===
    launchctl remove "$LAUNCHD_LABEL" 2>/dev/null || true
    old_pid="$(lsof -t -iTCP:"${STATIC_PORT}" -sTCP:LISTEN 2>/dev/null | head -1)"
    if [[ -n "$old_pid" ]]; then
        echo "[static_server] 清理旧进程 pid=$old_pid"
        kill "$old_pid" 2>/dev/null; sleep 1; kill -9 "$old_pid" 2>/dev/null || true
    fi

    # === 交给 launchd 托管 (服务进程由 launchd 拉起, 不随脚本退出而终止) ===
    if command -v launchctl >/dev/null 2>&1; then
        launchctl submit -l "$LAUNCHD_LABEL" -- /bin/sh -c \
            "exec /usr/bin/python3 -m http.server ${STATIC_PORT} --bind 127.0.0.1 --directory '$CACHE_ROOT'" \
            >/dev/null 2>&1 || true
    fi

    # === 非 macOS / launchctl 不可用时, 退回双 fork 守护进程 ===
    if ! lsof -iTCP:"${STATIC_PORT}" -sTCP:LISTEN -t >/dev/null 2>&1; then
        venv/bin/python tools/report_server.py --port "$STATIC_PORT" --dir "$CACHE_ROOT" \
            --pid-file "/tmp/allure-static-${STATIC_PORT}.pid" \
            --log "/tmp/allure-static-${STATIC_PORT}.log" || true
    fi

    for i in $(seq 1 20); do
        code="$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${STATIC_PORT}/${CACHE_MARKER}" 2>/dev/null)"
        if [[ "$code" =~ ^(200|302)$ ]]; then
            echo "[static_server] ✅ 已就绪 port=$STATIC_PORT (launchd + HTTP 双重校验)"
            return 0
        fi
        sleep 1
    done
    echo "[static_server] ❌ 启动失败, 日志:" >&2
    tail -10 "/tmp/allure-static-${STATIC_PORT}.log" >&2 || true
    return 1
}

sync_snapshot_to_cache() {
    local dest name d
    [[ -z "$LATEST_SNAPSHOT" || ! -d "$LATEST_SNAPSHOT" ]] && return 0
    name="$(basename "${LATEST_SNAPSHOT%/}")"
    dest="$CACHE_ROOT/reports/$name"
    mkdir -p "$CACHE_ROOT/reports"
    if [[ -d "$dest" ]]; then
        rm -rf -- "$dest"
    fi
    # 注意: 源路径不能带结尾斜杠, 否则 cp -R 会把快照内容平铺到 reports/ 下
    cp -R "${LATEST_SNAPSHOT%/}" "$CACHE_ROOT/reports/" || return 1
    echo "[static_server] 快照已同步: reports/$name"
    # 在线快照只保留最近 3 份, 防止 Caches 目录膨胀
    ls -1dt "$CACHE_ROOT"/reports/*/ 2>/dev/null | tail -n +4 | while read -r d; do
        case "$d" in
            "$CACHE_ROOT"/reports/*) rm -rf -- "$d" ;;
        esac
    done
}

echo ""
echo "========================================"
echo "保活静态 HTTP 服务 (port $STATIC_PORT)..."
echo "========================================"
sync_snapshot_to_cache || true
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
        # 快照已同步到 TCC 安全目录: http://127.0.0.1:8765/reports/test_XXX-时间戳/index.html
        REL_NAME="$(basename "${LATEST_SNAPSHOT%/}")"
        URL="http://127.0.0.1:${STATIC_PORT}/reports/${REL_NAME}/index.html"
        echo "→ 快照: $URL"
    elif [[ "$PERMANENT" == "1" ]]; then
        URL="http://127.0.0.1:59884/"
        echo "→ 常驻 serve: $URL"
    fi

    if [[ -n "$URL" ]]; then
        # 打开前先确认报告地址真实可访问, 避免用户看到 ERR_CONNECTION_REFUSED 页面
        READY=0
        for i in $(seq 1 10); do
            if curl -s -o /dev/null -w "%{http_code}" "$URL" 2>/dev/null | grep -qE "^(200|302)$"; then
                READY=1
                break
            fi
            sleep 1
        done
        if [[ "$READY" == "1" ]]; then
            # 避免多标签: 如果已有同路径的 tab, macOS open 会复用
            open "$URL"
            echo "✅ 已打开: $URL"
        else
            echo "❌ 报告地址暂不可访问: $URL" >&2
            echo "   请检查静态服务: launchctl list | grep mimiron-report" >&2
        fi
    fi
fi

exit $TEST_EXIT_CODE
