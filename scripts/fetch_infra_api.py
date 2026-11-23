# -*- coding: utf-8 -*-
"""
观星系统 - 登录后获取「1号楼 / 数据机房-IT201 / 三相交流rPDU」基础设施列表
================================================================
真实接口定位结论:
  用户提供的后端路径 GET /infra/mi/{buildingGuid}/infra 在 8443 Web 前端上
  不存在 (Next/Remix 返回 "No route matches URL")。该前端的业务数据统一由
  Remix 资源路由代理:
      GET /r/equipment-list?...&_routes=routes%2Fresources%2Fany-resources
  其中 equipment-list 资源映射到后端:
      GET {backend}/infra/mi/{meta.buildingGuid}/infra
  证据: 未传 meta[buildingGuid] 时后端返回
      {"detail":["No static resource infra/mi/infra."]}
  说明 buildingGuid 是后端路径段, 由 meta[buildingGuid] 注入。

对应关系:
  前端 filters[roomGuid eq ...]   -> 后端 roomGuid
  前端 filters[categoryId eq ...] -> 后端 categoryId
  前端 current/pageSize/mode     -> 后端分页 (等价于 _start=0&_end=100)
  前端 sorters                   -> 后端 _sort/_order

运行: venv/bin/python scripts/fetch_infra_api.py
================================================================
"""

import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 目标参数 (用户给定)
BUILDING_GUID = "64c413bd-54e1-41f7-868e-970aa1c717b1"  # 1号楼
ROOM_GUID = "dd48829c-0b32-4b47-8aa3-353ee9a9ca72"      # 数据机房-IT201
CATEGORY_ID = "292"                                      # 三相交流rPDU
PAGE_SIZE = 100                                          # 对应 _start=0 & _end=100

OUTPUT_FILE = (
    PROJECT_ROOT / "output" / "infra_64c413bd_room_dd48829c_292.json"
)


def _load_dotenv(env_path: Path) -> None:
    """加载 .env (与 conftest.py 规则一致, 不覆盖已有环境变量)"""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv(PROJECT_ROOT / ".env")

BASE_URL = os.getenv("GONGZUOTAI_BASE_URL", "https://stargazer-test.mimiron.cn:8443")
LOGIN_URL = os.getenv("GONGZUOTAI_LOGIN_URL", f"{BASE_URL}/login")
LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

# 资源路由 + 查询参数 (等价于用户给出的后端 GET)
RESOURCE_PATH = (
    "/r/equipment-list"
    "?current=1&pageSize=100&mode=server"
    f"&meta%5BbuildingGuid%5D={BUILDING_GUID}"
    "&filters%5B0%5D%5Bfield%5D=roomGuid"
    "&filters%5B0%5D%5Boperator%5D=eq"
    f"&filters%5B0%5D%5Bvalue%5D={ROOM_GUID}"
    "&filters%5B1%5D%5Bfield%5D=categoryId"
    "&filters%5B1%5D%5Boperator%5D=eq"
    f"&filters%5B1%5D%5Bvalue%5D={CATEGORY_ID}"
    "&sorters%5B0%5D%5Bfield%5D=name&sorters%5B0%5D%5Border%5D=asc"
    "&sorters%5B1%5D%5Bfield%5D=guid&sorters%5B1%5D%5Border%5D=asc"
    "&_routes=routes%2Fresources%2Fany-resources"
)


def login(page) -> None:
    """复用项目已有登录流程"""
    page.goto(LOGIN_URL, wait_until="networkidle", timeout=60000)
    expect(page.locator("#login")).to_be_visible(timeout=20000)
    expect(page.locator("#login")).to_be_editable(timeout=20000)

    page.locator("#login").click()
    page.locator("#login").fill(LOGIN_USERNAME)
    page.locator("#password").click()
    page.locator("#password").fill(LOGIN_PASSWORD)
    page.get_by_role("button", name=re.compile(r"登\s*录")).click()

    expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=30000)
    page.wait_for_load_state("networkidle", timeout=30000)


def main() -> int:
    if not LOGIN_PASSWORD:
        print("[ERROR] 未读取到 LOGIN_PASSWORD, 请检查 .env")
        return 2

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=HEADLESS,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = browser.new_context(ignore_https_errors=True, locale="zh-CN")
        page = context.new_page()
        page.set_default_timeout(20000)

        try:
            print(f"[1/3] 登录 {LOGIN_URL} (用户: {LOGIN_USERNAME}) ...")
            login(page)
            print(f"[OK] 登录成功, 当前页面: {page.url}")

            cookies = context.cookies()
            print(f"[INFO] 登录态 Cookie: {[c['name'] for c in cookies]}")

            url = BASE_URL + RESOURCE_PATH
            print(f"[2/3] 发起 GET {url}")
            response = context.request.get(
                url,
                headers={
                    "Accept": "application/json, text/plain, */*",
                    "Referer": f"{BASE_URL}/equipment",
                },
                fail_on_status_code=False,
                timeout=60000,
            )

            text = response.text()
            print(f"[OK] HTTP 状态码: {response.status}")
            print(f"[INFO] Content-Type: {response.headers.get('content-type')}")

            # 保存完整原始 JSON 响应
            OUTPUT_FILE.write_text(text, encoding="utf-8")
            print(f"[OK] 原始响应已保存: {OUTPUT_FILE}")

            payload = json.loads(text)
            data = payload.get("data") or []
            total = payload.get("total")
            server_total = payload.get("serverTotal")
            print(f"[3/3] 返回条数: {len(data)} | total={total} | serverTotal={server_total}")
            if payload.get("error"):
                print(f"[ERROR] 后端返回错误: {payload['error']}")

            _print_rows(data)
            return 0 if response.status == 200 and not payload.get("error") else 1

        finally:
            context.close()
            browser.close()


def _print_rows(rows) -> None:
    """打印前 10 条核心字段"""
    if not rows:
        print("[WARN] data 为空")
        return
    print("\n===== 前 10 条核心字段 =====")
    for i, item in enumerate(rows[:10], 1):
        cat = item.get("categoryId") or {}
        bld = item.get("buildingGuid") or {}
        room = item.get("roomGuid") or {}
        vendor = item.get("vendorId") or {}
        model = item.get("modelId") or {}
        spec = item.get("specId") or {}
        print(
            f"{i:>2}. {item.get('name')} | guid={item.get('guid')} | "
            f"品类={cat.get('name')}({cat.get('id')}) | "
            f"楼栋={bld.get('name')} | 房间={room.get('name')} | "
            f"厂商={vendor.get('name')} | 型号={model.get('name')} | "
            f"规格={spec.get('name')} | 状态={item.get('status')}"
        )
    print("=" * 30)


if __name__ == "__main__":
    sys.exit(main())
