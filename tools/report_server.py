#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Allure 静态报告 HTTP 服务守护启动器.

为什么需要它:
    在自动化 Agent / CI 的 Shell 里, 直接用 `nohup ... &` 起的后台进程仍属于当前
    命令的进程组/会话, 命令结束时会连同子进程一起被回收, 表现为"报告刚打开就连接失败".
    本脚本通过 两次 fork + setsid 让服务进程脱离当前会话、由 launchd(init) 托管,
    因此命令返回后服务仍持续监听, 报告可稳定刷新.

用法:
    python tools/report_server.py --port 8765 --dir .            # 幂等启动(已在监听则直接复用)
    python tools/report_server.py --port 8765 --stop             # 停止
    python tools/report_server.py --port 8765 --status           # 查看状态
"""

import argparse
import os
import socket
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def is_listening(port: int, host: str = "127.0.0.1") -> bool:
    """端口是否已有 HTTP 服务在监听"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def read_pid(pid_file: str):
    try:
        return int(Path(pid_file).read_text().strip())
    except Exception:
        return None


def pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def daemonize(log_path: str):
    """两次 fork + setsid, 使进程脱离当前终端/进程组, 由系统托管"""
    if os.fork() > 0:
        os._exit(0)
    os.setsid()
    if os.fork() > 0:
        os._exit(0)

    os.umask(0o022)
    sys.stdout.flush()
    sys.stderr.flush()

    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, sys.stdin.fileno())
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(log_fd, sys.stdout.fileno())
    os.dup2(log_fd, sys.stderr.fileno())


def start(port: int, directory: str, pid_file: str, log_path: str) -> int:
    if is_listening(port):
        pid = read_pid(pid_file)
        print(f"[report_server] 端口 {port} 已在监听 (pid={pid or '未知'}), 直接复用")
        return 0

    daemonize(log_path)
    pid = os.getpid()
    Path(pid_file).write_text(str(pid), encoding="utf-8")
    print(f"[report_server] daemon started pid={pid} port={port} root={directory}", flush=True)

    os.chdir(directory)
    os.execv(
        sys.executable,
        [
            sys.executable, "-m", "http.server", str(port),
            "--bind", "127.0.0.1", "--directory", directory,
        ],
    )
    return 0


def stop(port: int, pid_file: str) -> int:
    pid = read_pid(pid_file)
    if not pid_alive(pid):
        print(f"[report_server] 未发现运行中的服务 (pid_file={pid_file})")
        try:
            Path(pid_file).unlink()
        except FileNotFoundError:
            pass
        return 0
    os.kill(pid, 15)
    for _ in range(20):
        if not pid_alive(pid):
            break
        import time
        time.sleep(0.2)
    if pid_alive(pid):
        os.kill(pid, 9)
    try:
        Path(pid_file).unlink()
    except FileNotFoundError:
        pass
    print(f"[report_server] 已停止 pid={pid} port={port}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Allure 静态报告 HTTP 服务")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--dir", default=str(PROJECT_ROOT), help="HTTP 根目录 (默认项目根)")
    parser.add_argument("--pid-file", default=None)
    parser.add_argument("--log", default=None)
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()

    pid_file = args.pid_file or f"/tmp/allure-static-{args.port}.pid"
    log_path = args.log or f"/tmp/allure-static-{args.port}.log"

    if args.stop:
        return stop(args.port, pid_file)
    if args.status:
        pid = read_pid(pid_file)
        listening = is_listening(args.port)
        print(f"[report_server] port={args.port} listening={listening} pid={pid} alive={pid_alive(pid)}")
        return 0 if listening else 1

    return start(args.port, str(Path(args.dir).resolve()), pid_file, log_path)


if __name__ == "__main__":
    sys.exit(main())
