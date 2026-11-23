#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# Allure CLI + Java 环境激活脚本
# 用法 (在当前 shell 生效):
#   cd mimiron && source tools/setup_allure.sh
# 之后即可直接使用 `allure generate` / `allure open` 等命令
#
# 一键生成并打开报告:
#   allure generate allure-results -o allure-report --clean
#   allure open allure-report

# 以脚本所在位置为根, 解析 tools 目录绝对路径 (兼容 bash/zsh)
_SCRIPT_="${BASH_SOURCE[0]:-${(%):-%N}}"
SCRIPT_DIR="$(cd "$(dirname "$_SCRIPT_")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# ---- Java (Adoptium Temurin 17) ----
# macOS x64 Adoptium tar.gz 解压结构: tools/jdk-*/Contents/Home
JDK_HOME="$(find "$SCRIPT_DIR" -maxdepth 4 -type d -path '*/Contents/Home' 2>/dev/null | sort | head -n1)"
if [[ -z "$JDK_HOME" || ! -f "$JDK_HOME/bin/java" ]]; then
  echo "[allure] 未找到 JDK, 请先执行 ./tools/install_allure.sh" >&2
  return 1 2>/dev/null || exit 1
fi
export JAVA_HOME="$JDK_HOME"
export PATH="$JAVA_HOME/bin:$PATH"

# ---- Allure CLI ----
# 解压结构: tools/allure-2.x.y/bin/allure
ALLURE_BIN_DIR="$(find "$SCRIPT_DIR" -maxdepth 3 -type d -name bin -path '*/allure-*/bin' 2>/dev/null | head -n1)"
if [[ -z "$ALLURE_BIN_DIR" || ! -f "$ALLURE_BIN_DIR/allure" ]]; then
  echo "[allure] 未找到 Allure CLI, 请先执行 ./tools/install_allure.sh" >&2
  return 1 2>/dev/null || exit 1
fi
export PATH="$ALLURE_BIN_DIR:$PATH"

# ---- 校验 ----
if ! command -v java >/dev/null 2>&1 || ! command -v allure >/dev/null 2>&1; then
  echo "[allure] PATH 未正确设置, java=$JAVA_HOME allure=$(command -v allure)" >&2
  return 1 2>/dev/null || exit 1
fi

echo "[allure] OK  java=$(java -version 2>&1 | head -1)  allure=$(allure --version 2>&1 | head -1)"
echo "         JAVA_HOME=$JAVA_HOME"
echo "         REPO_ROOT=$REPO_ROOT"
