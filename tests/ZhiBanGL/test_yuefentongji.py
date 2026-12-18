# -*- coding: utf-8 -*-
"""
观星系统 - 考勤统计 > 每月统计 E2E 自动化测试
================================================================
技术栈: Python + Playwright + pytest + allure
被测地址: https://stargazer-test.mimiron.cn:8443/infra-attendance/schedule-attendance/statistics/monthly

页面结构 (基于 Playwright 实测):
  工具栏:
    - 搜索框 input[placeholder="人员姓名"] + 放大镜搜索按钮 + clear 图标
      按 Enter/点击按钮触发服务端 userName contains 过滤
    - 月份范围选择器: 开始月份 / 结束月份 (ant-picker-range, 双年份面板)
      完整选择起止月份后追加 statMonth gte / lte 过滤; clear 图标可清空
    - 导出记录 按钮: 直接下载 月度考勤统计.xlsx (19 列)
    - 图标: reload / column-height(宽松/中等/紧凑) / setting(列设置 Popover) / fullscreen
  表格 16 列:
    姓名 | 考勤组 | 日期 | 班次 | 出勤天数 | 休息天数 | 工作时长(分钟) |
    迟到次数 | 迟到时长(分钟) | 早退次数 | 早退时长(分钟) | 旷工天数 |
    请假 | 请假审批单 | 加班时长 | 加班审批单
    - 日期列月份格式 YYYY-MM, 仅「日期」可排序, 默认 desc; 点击循环 desc -> 无 -> asc -> desc
    - 空值显示 "-"; 审批单列有记录显示 查看 链接
  审批单弹窗:
    - 标题: 请假审批单 / 加班审批单
    - 列: 申请时间 / 申请单号 / 请假时长(加班时长) / 审批状态
    - 取消 / 确定 / X / ESC / 点击遮罩均可关闭
  分页:
    - 第 N-M 条/总共 X 条 + 页码 + 条/页(10/20/50/100)
    - 空态: 暂无数据, 分页隐藏
  列设置 Popover:
    - 列展示总开关 + 重置 + 16 列项(虚拟滚动)
    - 隐藏单列/总开关/重置立即生效; 刷新后不持久化

定位/稳定性注意:
  1. 页面为只读统计页, 除导出下载外无写操作, 用例间通过重新 goto 重置状态;
  2. 列表总数与用户数据条数动态获取, 不硬编码 58/3;
  3. 导出 xlsx 使用 zipfile + ElementTree 解析 sheet1.xml (兼容 inlineStr / sharedStrings);
  4. 已知问题按约定忽略、用例保留执行跳过: TC-YFTJ-015/020/033/034;
     需外部数据或手工环境的用例 (权限/接口异常/数据一致性/拖拽) 使用 skip 标注。
================================================================
"""

import os
import re
import time
import zipfile
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET

import pytest
import allure
from playwright.sync_api import sync_playwright, expect, Page


# ==================== 测试配置 ====================

BASE_URL = os.getenv("YUEFENTONGJI_BASE_URL", "https://stargazer-test.mimiron.cn:8443")
MONTHLY_PATH = "/infra-attendance/schedule-attendance/statistics/monthly"
MONTHLY_URL = (
    f"{BASE_URL}{MONTHLY_PATH}"
    "?current=1&pageSize=10&sorters[0][field]=statMonth&sorters[0][order]=desc"
)
DAILY_PATH = "/infra-attendance/schedule-attendance/statistics/daily"
LOGIN_URL = f"{BASE_URL}/login"
LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")  # conftest.py 自动加载 .env
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

TARGET_USER = "孟震宇"

# 页面 16 列表头 (顺序固定)
PAGE_COLUMNS = [
    "姓名", "考勤组", "日期", "班次", "出勤天数", "休息天数",
    "工作时长(分钟)", "迟到次数", "迟到时长(分钟)", "早退次数",
    "早退时长(分钟)", "旷工天数", "请假", "请假审批单", "加班时长", "加班审批单",
]

# 导出 xlsx 19 列表头 (实测)
EXPORT_COLUMNS = [
    "姓名", "考勤组", "班次GUID", "班次", "月份", "出勤天数", "休息天数",
    "工作时长(分钟)", "迟到次数", "迟到时长(分钟)", "早退次数", "早退时长(分钟)",
    "上班缺卡", "下班缺卡", "请假时长", "请假审批单", "加班时长", "加班审批单",
    "旷工天数",
]

# 页面列索引
COL_NAME = 0
COL_GROUP = 1
COL_DATE = 2
COL_SHIFT = 3
COL_WORK_DAYS = 4
COL_REST_DAYS = 5
COL_WORK_MIN = 6
COL_LATE_CNT = 7
COL_LATE_MIN = 8
COL_EARLY_CNT = 9
COL_EARLY_MIN = 10
COL_ABSENT = 11
COL_LEAVE = 12
COL_LEAVE_APPROVAL = 13
COL_OT = 14
COL_OT_APPROVAL = 15

# 导出列索引
EXP_NAME = 0
EXP_MONTH = 4
EXP_WORK_DAYS = 5
EXP_LEAVE = 14
EXP_LEAVE_APPROVAL = 15
EXP_OT = 16
EXP_OT_APPROVAL = 17


# ==================== 元素定位器 ====================

def search_input(page: Page):
    return page.locator("main input[placeholder='人员姓名']").first


def search_button(page: Page):
    return page.locator("main button.ant-input-search-button").first


def clear_icon(page: Page):
    return page.locator("main .ant-input-clear-icon").first


def export_button(page: Page):
    return page.get_by_role("button", name="导出记录")


def table_headers(page: Page):
    return [h.strip() for h in
            page.locator("main .ant-table-thead th").all_inner_texts()
            if h.strip()]


def table_rows(page: Page):
    return page.locator(".ant-table-tbody > tr.ant-table-row")


def pagination(page: Page):
    return page.locator("main .ant-pagination").first


def pagination_text(page: Page) -> str:
    return pagination(page).inner_text().replace("\n", " ")


def empty_state(page: Page):
    return page.locator("main .ant-table-placeholder")


def current_modal(page: Page):
    return page.locator(".ant-modal-content:visible").last


def reload_icon(page: Page):
    return page.locator("main span[aria-label='reload']").first


def column_height_icon(page: Page):
    return page.locator("main span[aria-label='column-height']").first


def setting_icon(page: Page):
    return page.locator("main span[aria-label='setting']").first


def fullscreen_icon(page: Page):
    return page.locator("main span[aria-label='fullscreen']").first


def fullscreen_exit_icon(page: Page):
    return page.locator("main span[aria-label='fullscreen-exit']").first


def column_setting_popover(page: Page):
    return page.locator(".ant-popover-inner:visible").last


def month_picker(page: Page):
    return page.locator("main .ant-picker").first


def start_month_input(page: Page):
    return page.locator("input[placeholder='开始月份']").first


def end_month_input(page: Page):
    return page.locator("input[placeholder='结束月份']").first


def month_panel(page: Page):
    return page.locator(".ant-picker-dropdown:visible").last


# ==================== 辅助函数 ====================

def wait_pagination(page: Page, pattern: str, timeout: int = 25000):
    """轮询分页文案, 等待异步加载完成"""
    deadline = time.time() + timeout / 1000
    last = ""
    while time.time() < deadline:
        try:
            last = pagination_text(page)
            if re.search(pattern, last):
                return
        except Exception:
            pass
        page.wait_for_timeout(400)
    raise AssertionError(f"分页文案未匹配 {pattern}, 实际: {last}")


def pagination_info(page: Page):
    """返回 (start, end, total)"""
    txt = pagination_text(page)
    m = re.search(r"第\s*(\d+)-(\d+)\s*条/总共\s*(\d+)\s*条", txt)
    assert m, f"分页文案解析失败: {txt}"
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def wait_total(page: Page, total: int, timeout: int = 25000):
    deadline = time.time() + timeout / 1000
    last = ""
    while time.time() < deadline:
        try:
            last = pagination_text(page)
            m = re.search(r"总共\s*(\d+)\s*条", last)
            if m and int(m.group(1)) == total:
                return
        except Exception:
            pass
        page.wait_for_timeout(400)
    raise AssertionError(f"分页总数未变为 {total}, 实际: {last}")


def _ensure_logged_in(page: Page):
    if "login" in page.url and page.locator("#login").count():
        page.locator("#login").fill(LOGIN_USERNAME)
        page.locator("#password").fill(LOGIN_PASSWORD)
        page.get_by_role("button", name=re.compile(r"登\s*录")).click()
        expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=25000)


def _goto_with_retry(page: Page, url: str, attempts: int = 3):
    """goto 遇到测试环境偶发 502/网络抖动时重试"""
    last_err = None
    for _ in range(attempts):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return
        except Exception as e:
            last_err = e
            page.wait_for_timeout(2000)
    raise last_err


def goto_monthly_page(page: Page, url: str = MONTHLY_URL):
    """导航到每月统计页 (含 Cookie 失效重登, 偶发 502/接口异常时自动重试)"""
    last_err = None
    for _ in range(3):
        try:
            _goto_with_retry(page, url)
            page.wait_for_timeout(2200)

            if "login" in page.url:
                _ensure_logged_in(page)
                _goto_with_retry(page, url)
                page.wait_for_timeout(2200)

            expect(search_input(page)).to_be_visible(timeout=12000)
            expect(export_button(page)).to_be_visible(timeout=12000)
            expect(table_rows(page).first).to_be_visible(timeout=12000)
            return
        except Exception as e:
            last_err = e
            page.wait_for_timeout(2000)
    raise last_err


def _monthly_response(response) -> bool:
    return "statistics/monthly.data" in response.url


def do_search(page: Page, keyword: str, trigger: str = "enter"):
    """输入关键字后触发搜索, 等待列表接口返回"""
    si = search_input(page)
    si.click()
    si.fill(keyword)
    with page.expect_response(_monthly_response, timeout=25000):
        if trigger == "enter":
            si.press("Enter")
        else:
            search_button(page).click()
    page.wait_for_timeout(900)


def row_cells(row):
    return [t.strip() for t in row.locator("td").all_inner_texts()]


def find_row_with_cell(page: Page, col_index: int, value: str):
    rows = table_rows(page)
    for i in range(rows.count()):
        tds = rows.nth(i).locator("td")
        if tds.count() > col_index:
            if tds.nth(col_index).inner_text().strip() == value:
                return rows.nth(i)
    return None


def find_row_with_link(page: Page, col_index: int):
    return find_row_with_cell(page, col_index, "查看")


def find_row_by_name_and_date(page: Page, name: str, month: str):
    rows = table_rows(page)
    for i in range(rows.count()):
        cells = row_cells(rows.nth(i))
        if len(cells) > COL_DATE and cells[COL_NAME] == name and cells[COL_DATE] == month:
            return rows.nth(i)
    return None


def click_date_sort(page: Page):
    """点击日期列排序, 等待列表接口返回"""
    th = page.locator("main .ant-table-thead th").nth(COL_DATE)
    with page.expect_response(_monthly_response, timeout=25000):
        th.click()
    page.wait_for_timeout(800)


def goto_page_number(page: Page, page_no: int):
    with page.expect_response(_monthly_response, timeout=25000):
        page.locator("main .ant-pagination-item",
                     has_text=re.compile(rf"^{page_no}$")).first.click()
    page.wait_for_timeout(900)


def _pick_month_cell(page: Page, month: str, wait_response: bool = False):
    panel = month_panel(page)
    cell = panel.locator(f"td[title='{month}']").first
    expect(cell).to_be_visible(timeout=8000)
    if wait_response:
        with page.expect_response(_monthly_response, timeout=25000):
            cell.click()
    else:
        cell.click()
    page.wait_for_timeout(500)


def select_month_range(page: Page, start: str, end: str):
    """通过月份范围选择器选择起止月份, 等待接口返回"""
    start_month_input(page).click()
    page.wait_for_timeout(600)
    _pick_month_cell(page, start)
    _pick_month_cell(page, end, wait_response=True)
    page.wait_for_timeout(900)


def clear_month_filter(page: Page):
    picker = month_picker(page)
    picker.hover()
    page.wait_for_timeout(400)
    clear = picker.locator(".ant-picker-clear")
    expect(clear).to_be_visible(timeout=5000)
    try:
        with page.expect_response(_monthly_response, timeout=15000):
            clear.click()
    except AssertionError:
        clear.click()
    page.wait_for_timeout(1000)


def select_page_size(page: Page, label: str):
    """切换分页条/页"""
    pagination(page).locator(".ant-select").first.click()
    page.wait_for_timeout(600)
    with page.expect_response(_monthly_response, timeout=25000):
        page.locator(".ant-select-dropdown:visible .ant-select-item-option",
                     has_text=label).first.click()
    page.wait_for_timeout(900)


def open_column_setting(page: Page):
    setting_icon(page).click()
    pop = column_setting_popover(page)
    expect(pop).to_be_visible(timeout=8000)
    page.wait_for_timeout(400)
    return pop


def column_setting_node(pop, name: str):
    nodes = pop.locator(".ant-tree-treenode")
    for i in range(nodes.count()):
        node = nodes.nth(i)
        if node.inner_text().strip() == name:
            return node
    raise AssertionError(f"列设置中未找到列: {name}")


def hide_column(page: Page, name: str):
    pop = open_column_setting(page)
    node = column_setting_node(pop, name)
    node.locator(".ant-tree-checkbox").click()
    page.wait_for_timeout(600)
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)


def open_approval_modal(page: Page, col_index: int):
    row = find_row_with_link(page, col_index)
    assert row is not None, f"未找到第 {col_index} 列为「查看」的记录"
    row.locator("td").nth(col_index).get_by_text("查看", exact=True).click()
    modal = current_modal(page)
    expect(modal).to_be_visible(timeout=10000)
    expect(modal.locator(".ant-table-tbody tr.ant-table-row").first).to_be_visible(timeout=10000)
    page.wait_for_timeout(200)
    return modal


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n


def parse_xlsx(path):
    """解析 xlsx 第一个 sheet, 返回二维列表 (含表头行), 兼容 inlineStr/sharedStrings/数值"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    result = []
    for row in root.findall(".//m:sheetData/m:row", ns):
        cells = {}
        max_idx = 0
        for c in row.findall("m:c", ns):
            ref = c.get("r") or ""
            m = re.match(r"([A-Z]+)", ref)
            if not m:
                continue
            idx = _col_index(m.group(1))
            max_idx = max(max_idx, idx)
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.findall(".//m:t", ns))
            elif t == "s":
                v = c.find("m:v", ns)
                val = shared[int(v.text)] if v is not None and v.text is not None else ""
            else:
                v = c.find("m:v", ns)
                val = v.text if v is not None and v.text is not None else ""
            cells[idx] = val
        result.append([cells.get(i, "") for i in range(1, max_idx + 1)])
    return result


def export_file(page: Page, tmp_path, name: str = "export.xlsx"):
    """点击导出记录并保存文件, 返回 (path, suggested_filename)"""
    with page.expect_download(timeout=60000) as dl_info:
        export_button(page).click()
    dl = dl_info.value
    path = tmp_path / name
    dl.save_as(str(path))
    return path, dl.suggested_filename


def _all_dates(rows):
    return [row_cells(rows.nth(i))[COL_DATE] for i in range(rows.count())]


def _assert_non_increasing(dates):
    assert dates == sorted(dates, reverse=True), f"月份未降序: {dates}"


def _assert_non_decreasing(dates):
    assert dates == sorted(dates), f"月份未升序: {dates}"


def _assert_month_format(dates):
    for d in dates:
        assert re.match(r"^\d{4}-\d{2}$", d), f"日期列格式非 YYYY-MM: '{d}'"


# ==================== pytest fixture ====================

@pytest.fixture(scope="session")
def playwright():
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright):
    args = ["--no-sandbox", "--disable-dev-shm-usage",
            "--disable-gpu", "--disable-setuid-sandbox"]
    b = playwright.chromium.launch(headless=HEADLESS, args=args)
    yield b
    b.close()


@pytest.fixture(scope="session")
def context(browser):
    ctx = browser.new_context(
        ignore_https_errors=True, locale="zh-CN", accept_downloads=True,
        viewport={"width": 1800, "height": 1300})
    yield ctx
    ctx.close()


@pytest.fixture(scope="session")
def logged_in_page(context):
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(LOGIN_URL, wait_until="networkidle")
    for attempt in range(2):
        page.locator("#login").fill(LOGIN_USERNAME)
        page.locator("#password").fill(LOGIN_PASSWORD)
        page.get_by_role("button", name=re.compile(r"登\s*录")).click()
        try:
            expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=30000)
            break
        except AssertionError:
            if attempt == 1:
                raise
            page.wait_for_timeout(2000)
    yield page
    page.close()


@pytest.fixture(autouse=True)
def reset_to_monthly_page(logged_in_page: Page):
    """每个用例前关闭多余页面并回到每月统计默认列表页"""
    for pg in list(logged_in_page.context.pages):
        if pg != logged_in_page and not pg.is_closed():
            try:
                pg.close()
            except Exception:
                pass
    logged_in_page.bring_to_front()
    goto_monthly_page(logged_in_page)
    yield


# ==================== 测试用例 ====================


@allure.feature("考勤统计-每月统计")
@allure.label("owner", "自动化测试")
@allure.link(LOGIN_URL, name="被测系统登录页")
class TestYueFenTongJi:
    """观星系统 - 考勤统计 > 每月统计 E2E 测试"""

    # ---------- 表 1 页面加载与列表展示 ----------

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-001 菜单进入每月统计页")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_menu_entry_monthly_page(self, logged_in_page: Page):
        page = logged_in_page
        page.goto(f"{BASE_URL}/dashboard", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)

        with allure.step("展开考勤统计菜单并进入每月统计"):
            monthly_menu = page.get_by_text("每月统计", exact=True)
            if monthly_menu.count() == 0 or not monthly_menu.first.is_visible():
                page.get_by_text("考勤统计", exact=True).first.click()
                page.wait_for_timeout(1200)
            monthly_menu.first.click()
            expect(page).to_have_url(re.compile(r"/statistics/monthly"), timeout=20000)
            page.wait_for_timeout(2000)

        with allure.step("验证默认 URL 参数与页面核心元素"):
            assert "current=1" in page.url and "pageSize=10" in page.url
            assert "sorters[0][field]=statMonth" in page.url
            assert "sorters[0][order]=desc" in page.url
            expect(search_input(page)).to_be_visible()
            expect(export_button(page)).to_be_visible()
            assert table_headers(page) == PAGE_COLUMNS

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-002 表头 16 列及列序正确")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_table_headers(self, logged_in_page: Page):
        assert table_headers(logged_in_page) == PAGE_COLUMNS

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-003 默认按日期（月份）降序与日期格式正确")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_default_date_desc_sort_and_format(self, logged_in_page: Page):
        page = logged_in_page
        assert "sorters[0][field]=statMonth" in page.url
        assert "sorters[0][order]=desc" in page.url
        th = page.locator("main .ant-table-thead th").nth(COL_DATE)
        expect(th).to_have_attribute("aria-sort", "descending")
        dates = _all_dates(table_rows(page))
        assert len(dates) == 10
        _assert_non_increasing(dates)
        _assert_month_format(dates)

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-004 多班次与单班次展示")
    @allure.severity(allure.severity_level.NORMAL)
    def test_multi_and_single_shift_display(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)

        with allure.step("2026-10 / 2026-09 双班次展示"):
            for month in ("2026-10", "2026-09"):
                row = find_row_by_name_and_date(page, TARGET_USER, month)
                assert row is not None, f"未找到 {TARGET_USER} {month} 记录"
                shift = row_cells(row)[COL_SHIFT]
                assert shift == "早班--AAA,晚班--BBB", f"{month} 班次展示异常: {shift}"

        with allure.step("2026-08 单班次展示"):
            row = find_row_by_name_and_date(page, TARGET_USER, "2026-08")
            assert row is not None, f"未找到 {TARGET_USER} 2026-08 记录"
            shift = row_cells(row)[COL_SHIFT]
            assert shift == "早班--AAA", f"单班次展示异常: {shift}"

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-005 空值与数值列展示正确")
    @allure.severity(allure.severity_level.NORMAL)
    def test_empty_and_numeric_columns(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)

        with allure.step("无审批单显示 '-' 且不出现 null/undefined"):
            rows = table_rows(page)
            found_dash = False
            for i in range(rows.count()):
                cells = row_cells(rows.nth(i))
                for c in cells:
                    assert "null" not in c.lower() and "undefined" not in c.lower(), (
                        f"存在异常空值文案: {cells}")
                if cells[COL_LEAVE_APPROVAL] == "-" and cells[COL_OT_APPROVAL] == "-":
                    found_dash = True
            assert found_dash, "未找到审批单列均为 '-' 的记录"

        with allure.step("数字 0 原样展示且数值列格式正确"):
            num_cols = [COL_WORK_DAYS, COL_REST_DAYS, COL_WORK_MIN, COL_LATE_CNT,
                        COL_LATE_MIN, COL_EARLY_CNT, COL_EARLY_MIN, COL_ABSENT,
                        COL_LEAVE, COL_OT]
            row_08 = find_row_by_name_and_date(page, TARGET_USER, "2026-08")
            assert row_08 is not None
            cells_08 = row_cells(row_08)
            assert cells_08[COL_WORK_DAYS] == "1"
            assert cells_08[COL_REST_DAYS] == "0", "数字 0 应原样展示而非 '-'"
            assert cells_08[COL_LEAVE] == "0"
            for i in range(rows.count()):
                cells = row_cells(rows.nth(i))
                for idx in num_cols:
                    val = cells[idx]
                    assert val == "-" or re.match(r"^\d+(\.\d+)?$", val), (
                        f"数值列 {PAGE_COLUMNS[idx]} 展示异常: '{val}'")

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-006 审批单链接按记录展示")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_approval_link_display(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)

        with allure.step("有审批单时展示可点击的 查看 链接"):
            row_10 = find_row_by_name_and_date(page, TARGET_USER, "2026-10")
            assert row_10 is not None
            for col in (COL_LEAVE_APPROVAL, COL_OT_APPROVAL):
                cell = row_10.locator("td").nth(col)
                expect(cell).to_contain_text("查看")
                link = cell.locator("a").first
                expect(link).to_be_visible()
                assert "ant-typography" in (link.get_attribute("class") or "")

        with allure.step("无审批单时展示 '-' 且无可点击链接"):
            row_08 = find_row_by_name_and_date(page, TARGET_USER, "2026-08")
            assert row_08 is not None
            for col in (COL_LEAVE_APPROVAL, COL_OT_APPROVAL):
                cell = row_08.locator("td").nth(col)
                expect(cell).to_have_text("-")
                assert cell.locator("a").count() == 0
            # 点击 '-' 不触发弹窗
            row_08.locator("td").nth(COL_LEAVE_APPROVAL).click()
            page.wait_for_timeout(500)
            assert page.locator(".ant-modal-content:visible").count() == 0

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-007 默认分页统计与总数正确")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_default_pagination_info(self, logged_in_page: Page):
        page = logged_in_page
        expect(pagination(page)).to_be_visible()
        start, end, total = pagination_info(page)
        assert (start, end) == (1, 10)
        assert total >= 10
        expect(table_rows(page)).to_have_count(10)
        expected_pages = (total + 9) // 10
        last_page_label = page.locator("main .ant-pagination-item").last.inner_text().strip()
        assert last_page_label == str(expected_pages), (
            f"末页页码 {last_page_label} != 预期 {expected_pages}")

    @allure.story("页面加载与列表展示")
    @allure.title("TC-YFTJ-008 页面无写操作入口")
    @allure.severity(allure.severity_level.NORMAL)
    def test_no_write_operation_entry(self, logged_in_page: Page):
        page = logged_in_page
        forbidden = ("新增", "编辑", "删除", "导入", "批量")
        buttons = page.locator("main button")
        for i in range(buttons.count()):
            text = buttons.nth(i).inner_text().strip()
            for word in forbidden:
                assert word not in text, f"发现不应存在的写操作按钮: '{text}'"
        assert page.locator("main .ant-table-tbody button").count() == 0
        assert page.locator("main .ant-btn-dangerous").count() == 0

    # ---------- 表 2 人员姓名搜索 ----------

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-009 完整姓名与关键字模糊搜索命中")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_search_full_and_partial_name(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("完整姓名搜索命中"):
            do_search(page, TARGET_USER)
            rows = table_rows(page)
            expect(rows.first).to_be_visible()
            full_count = rows.count()
            assert full_count >= 1
            for i in range(rows.count()):
                assert row_cells(rows.nth(i))[COL_NAME] == TARGET_USER
            start, end, total = pagination_info(page)
            assert start == 1 and end == total == full_count

        with allure.step("关键字模糊搜索命中"):
            do_search(page, "震宇")
            rows = table_rows(page)
            expect(rows.first).to_be_visible()
            assert rows.count() >= 1
            for i in range(rows.count()):
                assert "震宇" in row_cells(rows.nth(i))[COL_NAME]
            _, _, total_partial = pagination_info(page)
            assert total_partial >= full_count

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-010 搜索不存在姓名/英文输入空态")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_no_match_and_english(self, logged_in_page: Page):
        page = logged_in_page
        for keyword in ("不存在XYZ", "meng"):
            do_search(page, keyword)
            assert table_rows(page).count() == 0, f"{keyword} 应无匹配记录"
            expect(empty_state(page)).to_contain_text("暂无数据")
            assert page.locator("main .ant-pagination").count() == 0

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-011 Enter 与搜索按钮一致且搜索后页码重置为 1")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_trigger_and_page_reset(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("第 2 页点击搜索按钮搜索"):
            goto_page_number(page, 2)
            expect(page).to_have_url(re.compile(r"current=2"), timeout=10000)
            si = search_input(page)
            si.click()
            si.fill(TARGET_USER)
            with page.expect_response(_monthly_response, timeout=25000) as resp1:
                search_button(page).click()
            page.wait_for_timeout(1000)
            url1 = resp1.value.url
            assert "current=1" in page.url
            assert "filters%5B0%5D%5Bfield%5D=userName" in url1 or \
                "filters[0][field]=userName" in url1
            total1 = pagination_info(page)[2]
            assert total1 >= 1

        with allure.step("重新进入第 2 页后按 Enter 搜索"):
            goto_monthly_page(page)
            goto_page_number(page, 2)
            si = search_input(page)
            si.click()
            si.fill(TARGET_USER)
            with page.expect_response(_monthly_response, timeout=25000) as resp2:
                si.press("Enter")
            page.wait_for_timeout(1000)
            url2 = resp2.value.url
            assert "current=1" in page.url
            assert "filters%5B0%5D%5Bfield%5D=userName" in url2 or \
                "filters[0][field]=userName" in url2
            total2 = pagination_info(page)[2]
            start, _, _ = pagination_info(page)
            assert start == 1
            assert total1 == total2

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-012 清空图标恢复全量")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_clear_icon_restore(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total_all = pagination_info(page)
        do_search(page, TARGET_USER)
        assert table_rows(page).count() >= 1

        icon = clear_icon(page)
        expect(icon).not_to_have_class(re.compile("ant-input-clear-icon-hidden"))
        try:
            with page.expect_response(_monthly_response, timeout=15000):
                icon.click()
        except AssertionError:
            icon.click()
        page.wait_for_timeout(1000)
        wait_total(page, total_all)
        assert search_input(page).input_value() == ""
        assert "filters" not in page.url

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-013 纯空格输入不参与筛选")
    @allure.severity(allure.severity_level.MINOR)
    def test_search_pure_spaces(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total_all = pagination_info(page)
        si = search_input(page)
        si.click()
        si.fill("  ")
        si.press("Enter")
        page.wait_for_timeout(1800)
        assert "filters" not in page.url
        wait_total(page, total_all)

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-014 特殊字符与 XSS 安全输入")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_xss_safe(self, logged_in_page: Page):
        page = logged_in_page
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        do_search(page, "<img src=x onerror=alert(1)>")
        assert not dialogs, f"触发了脚本弹窗: {dialogs}"
        assert table_rows(page).count() == 0
        expect(empty_state(page)).to_contain_text("暂无数据")

    @allure.story("人员姓名搜索")
    @allure.title("TC-YFTJ-015 带姓名筛选参数 URL 直接访问（执行跳过）")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="已知问题忽略: 深链筛选条件不回显, 用例保留、执行跳过")
    def test_deeplink_name_filter_skip(self):
        pass

    # ---------- 表 3 月份范围筛选 ----------

    @allure.story("月份范围筛选")
    @allure.title("TC-YFTJ-016 起止月份筛选生效与清除（含单月边界）")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_month_range_filter_single_and_clear(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total_all = pagination_info(page)

        with allure.step("选择 2026-09 ~ 2026-10 区间筛选"):
            select_month_range(page, "2026-09", "2026-10")
            url = unquote(page.url)
            assert "filters[0][field]=statMonth" in url
            assert "operator]=gte" in url and "value]=2026-09" in url
            assert "operator]=lte" in url and "value]=2026-10" in url
            start, end, total = pagination_info(page)
            assert start == 1
            assert 0 < total < total_all
            assert end == min(10, total)
            dates = _all_dates(table_rows(page))
            assert all("2026-09" <= d <= "2026-10" for d in dates), dates

        with allure.step("改为单月 2026-10 ~ 2026-10 筛选"):
            goto_monthly_page(page)
            select_month_range(page, "2026-10", "2026-10")
            url = unquote(page.url)
            assert "value]=2026-10" in url
            assert "operator]=gte" in url and "operator]=lte" in url
            dates = _all_dates(table_rows(page))
            assert len(dates) > 0
            assert all(d == "2026-10" for d in dates), dates

        with allure.step("点击 clear 图标清除月份筛选恢复全量"):
            clear_month_filter(page)
            assert start_month_input(page).input_value() == ""
            assert end_month_input(page).input_value() == ""
            assert "filters" not in unquote(page.url)
            wait_total(page, total_all)

    @allure.story("月份范围筛选")
    @allure.title("TC-YFTJ-017 姓名与月份组合筛选及页码重置")
    @allure.severity(allure.severity_level.NORMAL)
    def test_name_and_month_combined_with_page_reset(self, logged_in_page: Page):
        page = logged_in_page
        goto_page_number(page, 2)
        expect(page).to_have_url(re.compile(r"current=2"), timeout=10000)

        do_search(page, TARGET_USER)
        select_month_range(page, "2026-09", "2026-10")

        url = unquote(page.url)
        assert "current=1" in url
        assert "filters[0][field]=userName" in url
        assert "filters[1][field]=statMonth" in url
        assert "filters[2][field]=statMonth" in url
        assert "value]=2026-09" in url and "value]=2026-10" in url

        rows = table_rows(page)
        assert rows.count() >= 1
        for i in range(rows.count()):
            cells = row_cells(rows.nth(i))
            assert cells[COL_NAME] == TARGET_USER
            assert "2026-09" <= cells[COL_DATE] <= "2026-10", cells[COL_DATE]
        start, end, total = pagination_info(page)
        assert start == 1 and end == total == rows.count()

    @allure.story("月份范围筛选")
    @allure.title("TC-YFTJ-018 月份边界选择（倒序、跨年与年份切换）")
    @allure.severity(allure.severity_level.NORMAL)
    def test_month_boundary_reverse_crossyear_and_year_switch(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("倒序选择 start=2026-09, end=2026-08 自动规范化"):
            select_month_range(page, "2026-09", "2026-08")
            url = unquote(page.url)
            assert "operator]=gte" in url and "value]=2026-08" in url
            assert "operator]=lte" in url and "value]=2026-09" in url
            dates = _all_dates(table_rows(page))
            assert len(dates) > 0
            assert all("2026-08" <= d <= "2026-09" for d in dates), dates

        with allure.step("跨年选择 2026-12 ~ 2027-01"):
            goto_monthly_page(page)
            select_month_range(page, "2026-12", "2027-01")
            url = unquote(page.url)
            assert "value]=2026-12" in url and "value]=2027-01" in url
            rows = table_rows(page)
            if rows.count() == 0:
                expect(empty_state(page)).to_contain_text("暂无数据")
            else:
                dates = _all_dates(rows)
                assert all("2026-12" <= d <= "2027-01" for d in dates), dates

        with allure.step("月份面板年份切换并选择非当前年月份"):
            goto_monthly_page(page)
            start_month_input(page).click()
            page.wait_for_timeout(600)
            panel = month_panel(page)
            before = {panel.locator("td.ant-picker-cell").nth(i).get_attribute("title")
                      for i in range(panel.locator("td.ant-picker-cell").count())}
            assert "2026-01" in before and "2027-12" in before
            prev = panel.locator(".ant-picker-header-prev-btn, .ant-picker-header-super-prev-btn").first
            if prev.count() == 0 or not prev.is_visible():
                prev = panel.locator(".ant-picker-header button").first
            expect(prev).to_be_visible(timeout=5000)
            prev.click()
            page.wait_for_timeout(600)
            after = {panel.locator("td.ant-picker-cell").nth(i).get_attribute("title")
                     for i in range(panel.locator("td.ant-picker-cell").count())}
            assert after != before, "点击年份切换按钮后月份面板未变化"
            old_month = sorted(t for t in after if t.startswith("2025-"))[0]
            next_month = sorted(t for t in after if t.startswith("2025-"))[1]
            _pick_month_cell(page, old_month)
            _pick_month_cell(page, next_month, wait_response=True)
            page.wait_for_timeout(900)
            url = unquote(page.url)
            assert f"value]={old_month}" in url and f"value]={next_month}" in url

    @allure.story("月份范围筛选")
    @allure.title("TC-YFTJ-019 月份单端选择与无数据范围")
    @allure.severity(allure.severity_level.MINOR)
    def test_month_single_end_and_no_data(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("仅选开始月后点击面板外: 输入清空且不筛选"):
            goto_monthly_page(page)
            _, _, total_all = pagination_info(page)
            start_month_input(page).click()
            page.wait_for_timeout(600)
            _pick_month_cell(page, "2026-09")
            page.locator("h1, .ant-page-header-heading-title, main").first.click(
                position={"x": 10, "y": 10})
            page.wait_for_timeout(1800)
            assert start_month_input(page).input_value() == ""
            assert end_month_input(page).input_value() == ""
            assert "filters" not in unquote(page.url)
            wait_total(page, total_all)

        with allure.step("仅选结束月后 Esc: 保留显示值但不筛选"):
            goto_monthly_page(page)
            end_month_input(page).click()
            page.wait_for_timeout(600)
            _pick_month_cell(page, "2026-09")
            page.keyboard.press("Escape")
            page.wait_for_timeout(1800)
            assert end_month_input(page).input_value() == "2026-09"
            assert "filters" not in unquote(page.url)
            wait_total(page, total_all)

        with allure.step("无数据月份范围显示空态并移除分页"):
            goto_monthly_page(page)
            select_month_range(page, "2027-01", "2027-01")
            expect(empty_state(page)).to_contain_text("暂无数据")
            assert page.locator("main .ant-pagination").count() == 0
            assert start_month_input(page).input_value() == "2027-01"

    @allure.story("月份范围筛选")
    @allure.title("TC-YFTJ-020 带月份筛选参数 URL 直接访问（执行跳过）")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="已知问题忽略: 深链筛选条件不回显, 用例保留、执行跳过")
    def test_deeplink_month_filter_skip(self):
        pass

    # ---------- 表 4 排序、分页与刷新 ----------

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-021 排序状态循环切换")
    @allure.severity(allure.severity_level.NORMAL)
    def test_date_sort_cycle(self, logged_in_page: Page):
        page = logged_in_page
        th = page.locator("main .ant-table-thead th").nth(COL_DATE)

        with allure.step("第 1 次点击: 降序 -> 无序"):
            click_date_sort(page)
            assert "sorters" not in page.url
            assert th.get_attribute("aria-sort") is None

        with allure.step("第 2 次点击: 无序 -> 升序"):
            click_date_sort(page)
            assert "sorters[0][order]=asc" in page.url
            expect(th).to_have_attribute("aria-sort", "ascending")
            _assert_non_decreasing(_all_dates(table_rows(page)))

        with allure.step("第 3 次点击: 升序 -> 降序"):
            click_date_sort(page)
            assert "sorters[0][order]=desc" in page.url
            expect(th).to_have_attribute("aria-sort", "descending")
            _assert_non_increasing(_all_dates(table_rows(page)))

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-022 排序与筛选/翻页组合保持")
    @allure.severity(allure.severity_level.MINOR)
    def test_sort_combined_with_filter_and_pagination(self, logged_in_page: Page):
        page = logged_in_page
        click_date_sort(page)  # desc -> 无序
        click_date_sort(page)  # 无序 -> asc
        assert "sorters[0][order]=asc" in page.url

        with allure.step("升序 + 姓名筛选"):
            do_search(page, TARGET_USER)
            assert "filters[0][field]=userName" in page.url
            assert "sorters[0][order]=asc" in page.url
            rows = table_rows(page)
            assert rows.count() >= 1
            for i in range(rows.count()):
                assert row_cells(rows.nth(i))[COL_NAME] == TARGET_USER
            _assert_non_decreasing(_all_dates(rows))

        with allure.step("清空筛选后翻页仍保持升序"):
            icon = clear_icon(page)
            expect(icon).not_to_have_class(re.compile("ant-input-clear-icon-hidden"))
            try:
                with page.expect_response(_monthly_response, timeout=15000):
                    icon.click()
            except AssertionError:
                icon.click()
            page.wait_for_timeout(1200)
            assert "sorters[0][order]=asc" in page.url
            goto_page_number(page, 2)
            assert "current=2" in page.url
            assert "sorters[0][order]=asc" in page.url
            _assert_non_decreasing(_all_dates(table_rows(page)))

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-023 翻页切换数据")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination_page2(self, logged_in_page: Page):
        page = logged_in_page
        goto_page_number(page, 2)
        expect(page).to_have_url(re.compile(r"current=2"), timeout=10000)
        start, end, total = pagination_info(page)
        assert (start, end) == (11, min(20, total))
        expect(table_rows(page)).to_have_count(end - start + 1)

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-024 末页展示与切换大条/页回落")
    @allure.severity(allure.severity_level.NORMAL)
    def test_last_page_and_large_pagesize_clamp(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total = pagination_info(page)
        last_page = (total + 9) // 10
        goto_page_number(page, last_page)
        start, end, total2 = pagination_info(page)
        expected_start = (last_page - 1) * 10 + 1
        assert total2 == total
        assert (start, end) == (expected_start, total)
        expect(table_rows(page)).to_have_count(total - expected_start + 1)

        select_page_size(page, "100 条/页")
        expected_page = (total + 99) // 100
        assert f"current={expected_page}" in page.url, page.url
        start, end, total3 = pagination_info(page)
        assert total3 == total
        assert end == total
        assert start == (expected_page - 1) * 100 + 1
        expect(table_rows(page)).to_have_count(total - start + 1, timeout=25000)

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-025 条/页切换：选项、行数与当前页保留")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagesize_options_and_keep_page(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total = pagination_info(page)

        with allure.step("第 2 页切换 20 条/页保留当前页"):
            goto_page_number(page, 2)
            pagination(page).locator(".ant-select").first.click()
            page.wait_for_timeout(600)
            opts = page.locator(".ant-select-dropdown:visible .ant-select-item-option")
            labels = [opts.nth(i).inner_text().strip() for i in range(opts.count())]
            assert labels == ["10 条/页", "20 条/页", "50 条/页", "100 条/页"], labels
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)

            select_page_size(page, "20 条/页")
            assert "current=2" in page.url
            assert "pageSize=20" in page.url
            start, end, total2 = pagination_info(page)
            assert total2 == total
            assert start == 21
            assert end == min(40, total)
            expect(table_rows(page)).to_have_count(end - start + 1, timeout=25000)

        with allure.step("第 1 页验证各条/页选项与行数对应"):
            goto_monthly_page(page)
            for label, size in (("20 条/页", 20), ("50 条/页", 50), ("100 条/页", 100)):
                select_page_size(page, label)
                expect(table_rows(page)).to_have_count(min(size, total), timeout=25000)

    @allure.story("排序、分页与刷新")
    @allure.title("TC-YFTJ-026 刷新图标与浏览器前进后退状态保持")
    @allure.severity(allure.severity_level.MINOR)
    def test_reload_refresh_and_history(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("刷新图标重拉当前查询"):
            do_search(page, TARGET_USER)
            with page.expect_response(_monthly_response, timeout=25000) as resp:
                reload_icon(page).click()
            page.wait_for_timeout(1000)
            assert "filters%5B0%5D%5Bfield%5D=userName" in resp.value.url or \
                "filters[0][field]=userName" in resp.value.url
            rows = table_rows(page)
            for i in range(rows.count()):
                assert row_cells(rows.nth(i))[COL_NAME] == TARGET_USER

        with allure.step("浏览器刷新保持 URL 与筛选结果"):
            page.reload(wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            expect(search_input(page)).to_be_visible()
            expect(table_rows(page).first).to_be_visible()
            assert "filters" in unquote(page.url)
            rows = table_rows(page)
            for i in range(rows.count()):
                assert row_cells(rows.nth(i))[COL_NAME] == TARGET_USER

        with allure.step("浏览器后退/前进后页面与筛选状态恢复"):
            try:
                page.go_back(wait_until="domcontentloaded", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            try:
                page.go_forward(wait_until="domcontentloaded", timeout=15000)
            except Exception:
                pass
            page.wait_for_timeout(2500)
            expect(page).to_have_url(re.compile(r"/statistics/monthly"), timeout=15000)
            expect(search_input(page)).to_be_visible(timeout=12000)
            expect(table_rows(page).first).to_be_visible(timeout=12000)

    # ---------- 表 5 审批单详情弹窗 ----------

    @allure.story("审批单详情弹窗")
    @allure.title("TC-YFTJ-027 查看请假/加班审批单详情（含多条记录与状态）")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_approval_modals_detail_multi_and_status(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)
        row_10 = find_row_by_name_and_date(page, TARGET_USER, "2026-10")
        assert row_10 is not None

        with allure.step("查看请假审批单弹窗"):
            row_10.locator("td").nth(COL_LEAVE_APPROVAL).get_by_text("查看", exact=True).click()
            modal = current_modal(page)
            expect(modal).to_be_visible(timeout=10000)
            expect(modal.locator(".ant-modal-title")).to_contain_text("请假审批单")
            mheaders = [h.strip() for h in modal.locator("th").all_inner_texts() if h.strip()]
            assert mheaders == ["申请时间", "申请单号", "请假时长", "审批状态"], mheaders
            mrows = modal.locator(".ant-table-tbody tr.ant-table-row")
            expect(mrows.first).to_be_visible(timeout=10000)
            assert mrows.count() == 3, f"请假审批单应为 3 条记录, 实际 {mrows.count()}"
            total_hours = 0.0
            for i in range(mrows.count()):
                cells = row_cells(mrows.nth(i))
                assert len(cells) == 4 and all(cells), cells
                assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", cells[0]), cells[0]
                assert cells[1].startswith("APP-"), cells[1]
                m = re.match(r"^([\d.]+)\s*小时$", cells[2])
                assert m, f"请假时长格式异常: {cells[2]}"
                total_hours += float(m.group(1))
                assert "通过" in cells[3]
                badge = mrows.nth(i).locator(".ant-badge, .ant-tag, [class*=status]")
                if badge.count():
                    expect(badge.first).to_be_visible()
            assert total_hours == 24.0, f"请假审批单时长合计 {total_hours} != 24"
            assert modal.locator(".ant-pagination").count() == 0
            box = modal.locator(".ant-modal-body").bounding_box()
            assert box and box["height"] > 0
            modal.locator(".ant-modal-close").click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("查看加班审批单弹窗"):
            row_10.locator("td").nth(COL_OT_APPROVAL).get_by_text("查看", exact=True).click()
            modal = current_modal(page)
            expect(modal).to_be_visible(timeout=10000)
            expect(modal.locator(".ant-modal-title")).to_contain_text("加班审批单")
            mheaders = [h.strip() for h in modal.locator("th").all_inner_texts() if h.strip()]
            assert mheaders == ["申请时间", "申请单号", "加班时长", "审批状态"], mheaders
            mrows = modal.locator(".ant-table-tbody tr.ant-table-row")
            expect(mrows.first).to_be_visible(timeout=10000)
            assert mrows.count() >= 1
            cells = row_cells(mrows.first)
            assert len(cells) == 4 and all(cells), cells
            assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", cells[0]), cells[0]
            assert cells[1].startswith("APP-"), cells[1]
            assert re.match(r"^[\d.]+\s*小时$", cells[2]), cells[2]
            assert "通过" in cells[3]
            modal.locator(".ant-modal-close").click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

    @allure.story("审批单详情弹窗")
    @allure.title("TC-YFTJ-028 弹窗关闭方式")
    @allure.severity(allure.severity_level.NORMAL)
    def test_modal_close_ways(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)

        with allure.step("取消关闭"):
            modal = open_approval_modal(page, COL_LEAVE_APPROVAL)
            modal.get_by_role("button", name=re.compile(r"取\s*消")).click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("确定关闭"):
            modal = open_approval_modal(page, COL_LEAVE_APPROVAL)
            modal.get_by_role("button", name=re.compile(r"确\s*定")).click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("右上角 X 关闭"):
            modal = open_approval_modal(page, COL_LEAVE_APPROVAL)
            modal.locator(".ant-modal-close").click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("ESC 关闭"):
            open_approval_modal(page, COL_LEAVE_APPROVAL)
            page.locator(".ant-modal-wrap:visible").last.press("Escape")
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("点击遮罩关闭"):
            open_approval_modal(page, COL_LEAVE_APPROVAL)
            wrap = page.locator(".ant-modal-wrap:visible").last
            wrap.click(position={"x": 10, "y": 10})
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        assert "statistics/monthly" in page.url
        assert search_input(page).input_value() == TARGET_USER

    @allure.story("审批单详情弹窗")
    @allure.title("TC-YFTJ-029 审批单时长与列表值一致")
    @allure.severity(allure.severity_level.NORMAL)
    def test_approval_duration_matches_list(self, logged_in_page: Page):
        page = logged_in_page
        do_search(page, TARGET_USER)
        row_10 = find_row_by_name_and_date(page, TARGET_USER, "2026-10")
        assert row_10 is not None

        with allure.step("请假列表值与审批单时长合计一致"):
            list_leave = float(row_cells(row_10)[COL_LEAVE])
            row_10.locator("td").nth(COL_LEAVE_APPROVAL).get_by_text("查看", exact=True).click()
            modal = current_modal(page)
            expect(modal).to_be_visible(timeout=10000)
            mrows = modal.locator(".ant-table-tbody tr.ant-table-row")
            expect(mrows.first).to_be_visible(timeout=10000)
            total = 0.0
            for i in range(mrows.count()):
                txt = row_cells(mrows.nth(i))[2]
                total += float(re.match(r"^([\d.]+)", txt).group(1))
            assert total == list_leave, f"列表请假 {list_leave} 与弹窗合计 {total} 不一致"
            modal.locator(".ant-modal-close").click()
            expect(page.locator(".ant-modal-content:visible")).to_have_count(0, timeout=8000)

        with allure.step("加班列表值与审批单时长一致"):
            list_ot = float(row_cells(row_10)[COL_OT])
            row_10.locator("td").nth(COL_OT_APPROVAL).get_by_text("查看", exact=True).click()
            modal = current_modal(page)
            expect(modal).to_be_visible(timeout=10000)
            mrows = modal.locator(".ant-table-tbody tr.ant-table-row")
            expect(mrows.first).to_be_visible(timeout=10000)
            total = 0.0
            for i in range(mrows.count()):
                txt = row_cells(mrows.nth(i))[2]
                total += float(re.match(r"^([\d.]+)", txt).group(1))
            assert total == list_ot, f"列表加班 {list_ot} 与弹窗合计 {total} 不一致"
            modal.locator(".ant-modal-close").click()

    # ---------- 表 6 导出记录 ----------

    @allure.story("导出记录")
    @allure.title("TC-YFTJ-030 默认全量导出下载")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_export_default_full(self, logged_in_page: Page, tmp_path):
        page = logged_in_page
        _, _, total = pagination_info(page)
        path, filename = export_file(page, tmp_path, "full.xlsx")
        assert filename == "月度考勤统计.xlsx", filename
        assert path.stat().st_size > 0

        rows = parse_xlsx(path)
        assert rows[0] == EXPORT_COLUMNS, rows[0]
        assert len(rows) - 1 == total, (
            f"导出数据行数 {len(rows) - 1} != 页面总数 {total}")

    @allure.story("导出记录")
    @allure.title("TC-YFTJ-031 按筛选条件导出并校验内容格式")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_export_filtered_and_format(self, logged_in_page: Page, tmp_path):
        page = logged_in_page

        with allure.step("按姓名筛选后导出"):
            do_search(page, TARGET_USER)
            _, _, total_user = pagination_info(page)
            path, filename = export_file(page, tmp_path, "filtered_name.xlsx")
            assert filename == "月度考勤统计.xlsx"
            rows = parse_xlsx(path)
            assert rows[0] == EXPORT_COLUMNS
            data = rows[1:]
            assert len(data) == total_user, f"导出数据 {len(data)} 行 != 筛选总数 {total_user}"
            for r in data:
                assert r[EXP_NAME] == TARGET_USER, f"导出包含非目标用户: {r[:4]}"
            months = [r[EXP_MONTH] for r in data]
            assert set(months) <= {"2026-08", "2026-09", "2026-10", "2026-11"}
            for r in data:
                assert re.match(r"^\d+(\.\d+)?$", r[EXP_WORK_DAYS]), f"工作时长非数值: {r[:8]}"
                assert re.match(r"^\d+(\.\d+)?$", r[EXP_LEAVE]), f"请假时长非数值: {r[:8]}"
                assert re.match(r"^\d+(\.\d+)?$", r[EXP_OT]), f"加班时长非数值: {r[:8]}"

        with allure.step("空审批单单元格为空, 审批单列为审批单标识"):
            row_08 = [r for r in data if r[EXP_MONTH] == "2026-08" and r[EXP_NAME] == TARGET_USER]
            assert row_08, "导出中未找到 2026-08 孟震宇记录"
            r08 = row_08[0]
            assert r08[EXP_LEAVE_APPROVAL] == ""
            assert r08[EXP_OT_APPROVAL] == ""
            row_10 = [r for r in data if r[EXP_MONTH] == "2026-10" and r[EXP_NAME] == TARGET_USER]
            assert row_10, "导出中未找到 2026-10 孟震宇记录"
            r10 = row_10[0]
            uuid_pat = r"^[0-9a-f-]{36}(,[0-9a-f-]{36})*$"
            assert re.match(uuid_pat, r10[EXP_LEAVE_APPROVAL]), r10[EXP_LEAVE_APPROVAL]
            assert re.match(uuid_pat, r10[EXP_OT_APPROVAL]), r10[EXP_OT_APPROVAL]

        with allure.step("按月份范围筛选后导出"):
            goto_monthly_page(page)
            select_month_range(page, "2026-10", "2026-11")
            _, _, total_month = pagination_info(page)
            path2, filename2 = export_file(page, tmp_path, "filtered_month.xlsx")
            assert filename2 == "月度考勤统计.xlsx"
            rows2 = parse_xlsx(path2)
            assert rows2[0] == EXPORT_COLUMNS
            data2 = rows2[1:]
            assert len(data2) == total_month, (
                f"导出数据 {len(data2)} 行 != 筛选总数 {total_month}")
            assert set(r[EXP_MONTH] for r in data2) <= {"2026-10", "2026-11"}
            for r in data2:
                assert len(r) == len(EXPORT_COLUMNS), f"导出行列数不对齐: {len(r)}"

        with allure.step("数值列按数值型写入 xlsx"):
            with zipfile.ZipFile(path, "r") as zf:
                sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            assert re.search(r'<c r="F2"[^>]*t="n"', sheet), "出勤天数列未按数值型导出"

    @allure.story("导出记录")
    @allure.title("TC-YFTJ-032 空结果筛选后导出")
    @allure.severity(allure.severity_level.MINOR)
    def test_export_empty_result(self, logged_in_page: Page, tmp_path):
        page = logged_in_page
        do_search(page, "不存在XYZ")
        expect(empty_state(page)).to_contain_text("暂无数据")
        path, filename = export_file(page, tmp_path, "empty.xlsx")
        assert filename == "月度考勤统计.xlsx"
        rows = parse_xlsx(path)
        assert rows[0] == EXPORT_COLUMNS
        assert len(rows) == 1, f"空结果导出应仅含表头, 实际 {len(rows)} 行"

    @allure.story("导出记录")
    @allure.title("TC-YFTJ-033 导出列结构与页面列差异（执行跳过）")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="已知问题忽略: 导出文件与页面列不一致, 用例保留、执行跳过")
    def test_export_column_mismatch_skip(self):
        pass

    @allure.story("导出记录")
    @allure.title("TC-YFTJ-034 隐藏列后导出行为（执行跳过）")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="已知问题忽略: 导出文件与页面列不一致, 用例保留、执行跳过")
    def test_hidden_column_export_skip(self):
        pass

    # ---------- 表 7 列设置与工具栏 ----------

    @allure.story("列设置与工具栏")
    @allure.title("TC-YFTJ-035 列设置弹层与列显隐/总开关/重置")
    @allure.severity(allure.severity_level.NORMAL)
    def test_column_setting_hide_master_reset(self, logged_in_page: Page):
        page = logged_in_page
        pop = open_column_setting(page)
        expect(pop).to_contain_text("列展示")
        expect(pop.get_by_text("重置", exact=True)).to_be_visible()

        with allure.step("滚动收集全部 16 个列项"):
            holder = pop.locator(".ant-tree-list-holder").first
            names = set()
            for _ in range(8):
                nodes = pop.locator(".ant-tree-treenode")
                for i in range(nodes.count()):
                    t = nodes.nth(i).inner_text().strip()
                    if t:
                        names.add(t)
                holder.evaluate("e => { e.scrollTop = e.scrollTop + 180; }")
                page.wait_for_timeout(250)
            assert names == set(PAGE_COLUMNS), (
                f"列设置列项不完整, 缺少: {set(PAGE_COLUMNS) - names}, 多出: {names - set(PAGE_COLUMNS)}")
            holder.evaluate("e => { e.scrollTop = 0; }")
            page.wait_for_timeout(500)

        with allure.step("隐藏姓名列后表头变为 15 列"):
            node = column_setting_node(pop, "姓名")
            node.locator(".ant-tree-checkbox").click()
            page.wait_for_timeout(600)
            assert "姓名" not in table_headers(page)
            assert len(table_headers(page)) == 15

        with allure.step("重置恢复 16 列"):
            pop.get_by_text("重置", exact=True).click()
            page.wait_for_timeout(700)
            assert table_headers(page) == PAGE_COLUMNS
            node = column_setting_node(pop, "姓名")
            assert "ant-tree-treenode-checkbox-checked" in (node.get_attribute("class") or "")

        with allure.step("列展示总开关关闭/恢复"):
            master = pop.locator(".ant-pro-table-column-setting-title .ant-checkbox-wrapper")
            master.click()
            page.wait_for_timeout(700)
            assert table_headers(page) == []
            master.click()
            page.wait_for_timeout(700)
            assert table_headers(page) == PAGE_COLUMNS
            page.keyboard.press("Escape")

    @allure.story("列设置与工具栏")
    @allure.title("TC-YFTJ-036 列设置不持久化")
    @allure.severity(allure.severity_level.MINOR)
    def test_column_setting_not_persisted(self, logged_in_page: Page):
        page = logged_in_page
        hide_column(page, "姓名")
        assert "姓名" not in table_headers(page)

        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        expect(table_rows(page).first).to_be_visible()
        # 实测行为: 刷新后恢复默认 16 列(不持久化); 若需求要求记住用户偏好则判为缺陷
        assert table_headers(page) == PAGE_COLUMNS

    @allure.story("列设置与工具栏")
    @allure.title("TC-YFTJ-037 列拖拽排序与置顶置底")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="拖拽排序/置顶置底在自动化环境不稳定且需求未明确, 手工执行")
    def test_column_drag_and_pin(self):
        pass

    @allure.story("列设置与工具栏")
    @allure.title("TC-YFTJ-038 表格行高与全屏切换")
    @allure.severity(allure.severity_level.MINOR)
    def test_row_height_and_fullscreen(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("行高下拉选项与切换"):
            column_height_icon(page).click()
            page.wait_for_timeout(700)
            dd = page.locator(".ant-dropdown:visible").last
            expect(dd).to_be_visible()
            items = dd.locator(".ant-dropdown-menu-item")
            texts = [items.nth(i).inner_text().strip() for i in range(items.count())]
            assert texts == ["宽松", "中等", "紧凑"], texts
            items.filter(has_text="紧凑").first.click()
            page.wait_for_timeout(700)
            assert page.locator(".ant-dropdown:visible").count() == 0

        with allure.step("全屏/退出全屏切换"):
            for _ in range(3):
                fullscreen_icon(page).click()
                try:
                    expect(fullscreen_exit_icon(page)).to_be_visible(timeout=3000)
                    break
                except AssertionError:
                    page.wait_for_timeout(500)
            expect(fullscreen_exit_icon(page)).to_be_visible(timeout=3000)
            # 全屏下表格与分页仍可操作
            expect(pagination(page)).to_be_visible()
            for _ in range(3):
                fullscreen_exit_icon(page).click()
                try:
                    expect(fullscreen_icon(page)).to_be_visible(timeout=3000)
                    break
                except AssertionError:
                    page.wait_for_timeout(500)
            expect(fullscreen_icon(page)).to_be_visible(timeout=3000)
            expect(table_rows(page).first).to_be_visible()

    # ---------- 表 8 异常、权限与兼容 ----------

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-039 会话过期访问")
    @allure.severity(allure.severity_level.MINOR)
    def test_session_expired_redirect_login(self, browser):
        ctx = browser.new_context(ignore_https_errors=True, locale="zh-CN",
                                  viewport={"width": 1800, "height": 1300})
        page = ctx.new_page()
        try:
            _goto_with_retry(page, MONTHLY_URL)
            page.wait_for_timeout(2500)
            assert "/login" in page.url, f"未登录访问应跳转登录页, 当前: {page.url}"
            expect(page.locator("#login")).to_be_visible(timeout=10000)
        finally:
            ctx.close()

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-040 无权限账号访问")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="需普通员工账号, 手工执行")
    def test_permission_ordinary_user(self):
        pass

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-041 接口异常或超时")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="需 mock 接口返回 500/超时, 错误态 UI 未明确, 手工执行")
    def test_api_error_handling(self):
        pass

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-042 大数据量分页加载")
    @allure.severity(allure.severity_level.MINOR)
    def test_large_data_pagination_navigation(self, logged_in_page: Page):
        page = logged_in_page
        _, _, total = pagination_info(page)

        with allure.step("跳转第 2 页"):
            goto_page_number(page, 2)
            wait_pagination(page, r"第\s*11-20\s*条")
            expect(table_rows(page)).to_have_count(10)

        with allure.step("跳转第 3 页"):
            goto_page_number(page, 3)
            wait_pagination(page, r"第\s*21-30\s*条")
            expect(table_rows(page)).to_have_count(10)

        with allure.step("跳转末页"):
            last_page = (total + 9) // 10
            goto_page_number(page, last_page)
            wait_pagination(page, rf"第\s*\d+-{total}\s*条/总共\s*{total}\s*条")
            assert table_rows(page).count() >= 1

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-043 小屏横向滚动展示")
    @allure.severity(allure.severity_level.MINOR)
    def test_small_viewport_horizontal_scroll(self, logged_in_page: Page):
        page = logged_in_page
        page.set_viewport_size({"width": 1280, "height": 800})
        try:
            goto_monthly_page(page)
            content = page.locator("main .ant-table-body").first
            size = content.evaluate("e => ({sw: e.scrollWidth, cw: e.clientWidth})")
            assert size["sw"] > size["cw"], (
                f"1280 宽度下 16 列表格应可横向滚动: {size}")

            do_search(page, TARGET_USER)
            link = page.locator(".ant-table-tbody").get_by_text("查看", exact=True).first
            expect(link).to_be_attached()
            link.scroll_into_view_if_needed()
            expect(link).to_be_visible()
        finally:
            page.set_viewport_size({"width": 1800, "height": 1300})

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-044 统计结果与考勤数据一致性")
    @allure.severity(allure.severity_level.MINOR)
    @pytest.mark.skip(reason="需构造考勤数据变更(打卡/请假/加班)后校验, 手工执行")
    def test_stats_consistency_with_attendance(self):
        pass

    @allure.story("异常、权限与兼容")
    @allure.title("TC-YFTJ-045 每日统计与每月统计菜单切换")
    @allure.severity(allure.severity_level.MINOR)
    def test_menu_switch_between_daily_and_monthly(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("切换到每日统计"):
            daily_menu = page.get_by_text("每日统计", exact=True)
            if daily_menu.count() == 0 or not daily_menu.first.is_visible():
                page.get_by_text("考勤统计", exact=True).first.click()
                page.wait_for_timeout(1200)
            daily_menu.first.click()
            expect(page).to_have_url(re.compile(r"/statistics/daily"), timeout=15000)
            page.wait_for_timeout(2000)
            expect(search_input(page)).to_be_visible(timeout=12000)
            expect(table_rows(page).first).to_be_visible(timeout=12000)

        with allure.step("切回每月统计"):
            monthly_menu = page.get_by_text("每月统计", exact=True)
            if monthly_menu.count() == 0 or not monthly_menu.first.is_visible():
                page.get_by_text("考勤统计", exact=True).first.click()
                page.wait_for_timeout(1200)
            monthly_menu.first.click()
            expect(page).to_have_url(re.compile(r"/statistics/monthly"), timeout=15000)
            page.wait_for_timeout(2000)
            expect(search_input(page)).to_be_visible(timeout=12000)
            assert table_headers(page) == PAGE_COLUMNS
            expect(table_rows(page).first).to_be_visible(timeout=12000)
