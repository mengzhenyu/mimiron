#!/usr/bin/env bash
# ============================================================
# 报告清理脚本 — 仅保留最近 N 次快照 + 关联文件清理
# 用法:
#   bash tools/cleanup_reports.sh                   # 默认保留最近 3 次
#   bash tools/cleanup_reports.sh --keep=5          # 保留最近 5 次
#   bash tools/cleanup_reports.sh --dry-run         # 预览, 不实际删除
#   bash tools/cleanup_reports.sh --all             # 清掉所有快照 (危险, 需确认)
# 安全边界:
#   1. 正在被 serve 进程挂载的快照目录不会被删 (自动识别 java -classpath ... 命令行)
#   2. 保留数量默认 3, 可 KEEP=N 环境变量覆盖
#   3. --dry-run 可先看将删哪些
# 清理范围:
#   - reports/<timestamp>/  旧快照目录 (整个删)
#   - reports/.serve-*.pid   孤立 PID 文件
#   - reports/**/.DS_Store   macOS 垃圾
#   - /tmp/allure-snapshot-*.log  快照 serve 日志
#   - 被删快照对应的 serve 进程会先被 kill
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
REPORTS_DIR="$REPO_ROOT/reports"

KEEP="${KEEP:-3}"
DRY_RUN=0
NUKE_ALL=0

for arg in "$@"; do
    case "$arg" in
        --keep=*)   KEEP="${arg#*=}" ;;
        --keep)     shift; KEEP="${1:-3}" ;;
        --dry-run)  DRY_RUN=1 ;;
        --all)      NUKE_ALL=1 ;;
        -h|--help)
            sed -n '2,18p' "$0"; exit 0 ;;
    esac
done

echo "========================================"
echo "报告清理  KEEP=$KEEP  DRY_RUN=$DRY_RUN  NUKE_ALL=$NUKE_ALL"
echo "REPORTS_DIR=$REPORTS_DIR"
echo "========================================"

# ---- 收集被 serve 进程挂载的快照目录 (不可删) ----
# 识别 java -classpath ... io.qameta.allure.CommandLine serve <results_dir> --port <port>
# 只保护 "快照目录下的 _results/", 不保护 allure-results/ (那是常驻 serve, 不在 reports/)
PROTECTED_DIRS=()
while IFS= read -r cmdline; do
    # 精确抓 serve <dir> 中紧跟 "serve " 的那个路径 token
    local_dir="$(echo "$cmdline" | grep -oE 'io\.qameta\.allure\.CommandLine serve [^ ]+' | sed -E 's/.*serve ([^ ]+)/\1/')"
    if [[ -n "$local_dir" && -d "$local_dir" ]]; then
        # 只保留 reports/ 下的 _results 父目录, 其他 (allure-results) 忽略
        parent="$(dirname "$local_dir")"
        case "$parent" in
            "$REPORTS_DIR"/*) PROTECTED_DIRS+=("$parent") ;;
        esac
    fi
done < <(ps -Ao command | grep -i 'allure.*CommandLine serve' | grep -v grep || true)

if [[ ${#PROTECTED_DIRS[@]} -gt 0 ]]; then
    echo ""
    echo "🔒 被 serve 进程保护, 不会删除:"
    printf "    - %s\n" "${PROTECTED_DIRS[@]}"
fi

# ---- 快照目录按时间倒序列 ----
mapfile -t ALL_SNAPSHOTS < <(ls -dt "$REPORTS_DIR"/*/ 2>/dev/null | grep -E 'reports/.+-[0-9]{8}-[0-9]{6}/' || true)
TOTAL=${#ALL_SNAPSHOTS[@]}

if [[ $TOTAL -eq 0 ]]; then
    echo "reports/ 下无时间戳快照, 跳过."
    exit 0
fi

echo ""
echo "📋 现有快照 ($TOTAL 个, 按时间倒序):"
i=1
for d in "${ALL_SNAPSHOTS[@]}"; do
    printf "  [%2d]  %s\n" "$i" "$d"
    i=$((i + 1))
done

# ---- 决定保留列表 ----
if [[ "$NUKE_ALL" == "1" ]]; then
    TO_KEEP=()
else
    # 先拿最新 $KEEP 个
    CANDIDATE=("${ALL_SNAPSHOTS[@]:0:$KEEP}")
    TO_KEEP=()
    for d in "${CANDIDATE[@]}"; do
        # 保护目录强制保留
        protected=0
        for p in "${PROTECTED_DIRS[@]}"; do
            if [[ "$d" == "$p" ]]; then protected=1; break; fi
        done
        [[ $protected -eq 1 ]] && continue
        TO_KEEP+=("$d")
    done
    # 如果最新 $KEEP 中有被保护的导致 TO_KEEP < KEEP, 从余下旧快照里补齐
    REMAINING=("${ALL_SNAPSHOTS[@]:$KEEP}")
    for d in "${REMAINING[@]}"; do
        [[ ${#TO_KEEP[@]} -ge $KEEP ]] && break
        protected=0
        for p in "${PROTECTED_DIRS[@]}"; do
            if [[ "$d" == "$p" ]]; then protected=1; break; fi
        done
        [[ $protected -eq 1 ]] && continue
        TO_KEEP+=("$d")
    done
fi

echo ""
echo "✅ 保留 (${#TO_KEEP[@]} 个):"
if [[ ${#TO_KEEP[@]} -gt 0 ]]; then
    printf "    - %s\n" "${TO_KEEP[@]}"
fi

# ---- 计算删除列表 ----
declare -A KEEP_SET
for d in "${TO_KEEP[@]}"; do KEEP_SET["$d"]=1; done

TO_DELETE=()
for d in "${ALL_SNAPSHOTS[@]}"; do
    [[ -n "${KEEP_SET[$d]:-}" ]] && continue
    # 保护目录不删 (它会自动进入"保留"队列)
    protected=0
    for p in "${PROTECTED_DIRS[@]}"; do
        [[ "$d" == "$p" ]] && protected=1 && break
    done
    [[ $protected -eq 1 ]] && continue
    TO_DELETE+=("$d")
done

echo ""
if [[ ${#TO_DELETE[@]} -eq 0 ]]; then
    echo "🎉 没有需要删除的快照."
else
    echo "🗑️  将删除 (${#TO_DELETE[@]} 个):"
    printf "    - %s\n" "${TO_DELETE[@]}"
fi

# ---- 执行删除 ----
DELETED=0
SKIPPED=0

do_stop_snapshot_serve() {
    # 先停这个快照自己的 serve
    local target="$1"
    local pids pid pf port
    # 找 .serve-*.pid
    while IFS= read -r pf; do
        [[ -z "$pf" ]] && continue
        port="$(basename "$pf" | sed -E 's/.*\.serve-([0-9]+)\.pid/\1/')"
        pid="$(cat "$pf" 2>/dev/null || true)"
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            echo "        ↳ 停 serve port=$port pid=$pid"
            kill "$pid" 2>/dev/null; sleep 1; kill -9 "$pid" 2>/dev/null || true
        fi
        rm -f "$pf"
        pkill -f "allure.*serve.*${port}" 2>/dev/null || true
    done < <(find "$target" -maxdepth 1 -name '.serve-*.pid' 2>/dev/null)
}

if [[ "$DRY_RUN" == "1" ]]; then
    echo ""
    echo "⚠️  --dry-run 模式, 以上操作不会实际执行."
else
    for d in "${TO_DELETE[@]}"; do
        if [[ ! -d "$d" ]]; then SKIPPED=$((SKIPPED + 1)); continue; fi
        echo ""
        echo "删除: $d"
        do_stop_snapshot_serve "$d"
        rm -rf "$d" && DELETED=$((DELETED + 1))
    done

    # ---- 清理 reports/ 下孤立文件 ----
    echo ""
    echo "🧹 清理 reports/ 下孤立 PID 和 .DS_Store..."
    find "$REPORTS_DIR" -maxdepth 2 -name '.serve-*.pid' -size 0 -delete 2>/dev/null || true
    find "$REPORTS_DIR" -name '.DS_Store' -delete 2>/dev/null || true
    find "$REPORTS_DIR" -name '.tmp.*' -delete 2>/dev/null || true

    # ---- 清理 /tmp 里旧 serve 日志 ----
    echo "🧹 清理 /tmp/allure-snapshot-*.log..."
    find /tmp -maxdepth 1 -name 'allure-snapshot-*.log' -mtime +1 -delete 2>/dev/null || true

    echo ""
    echo "========================================"
    echo "✅ 清理完成"
    echo "   删除快照:  $DELETED"
    echo "   跳过(不存在): $SKIPPED"
    echo "   保留快照:  ${#TO_KEEP[@]}"
    echo "========================================"
fi
