# -*- coding: utf-8 -*-
"""
观星系统 - 值班管理 > 假期余额 E2E 自动化测试
================================================================
技术栈: Python + Playwright + pytest + allure
被测地址: https://stargazer-test.mimiron.cn:8443/infra-attendance/schedule-attendance/leave-balances

页面结构 (基于 Playwright 快照实测):
  列表页:
    - 工具栏: 导 出 (直接下载 假期余额.xlsx) / 导 入 (隐藏 input[type=file], accept=.xlsx,.xls)
    - 搜索: input[placeholder="输入姓名搜索"], 按 Enter 触发服务端 userName contains 过滤
    - 固定列: 姓名 | 所属楼栋 | 入职日期 | 首次参加工作日期
    - 动态列: 每条已启用假期规则一列, 表头 "规则名(天)"
    - 单元格: 数字 / "不限制余额" / "-", 均为可点击 <a class="ant-typography">
    - 分页: "第 N-M 条/总共 X 条" + 页码 + 条/页(10/20/50/100)
    - 空态: "暂无数据", 分页隐藏

  假期使用记录抽屉 (点击单元格):
    - 标题: "{姓名}的假期使用记录"
    - 规则说明: "{规则名}规则：按已配置规则计算余额" / "...：不限制余额"
    - 当前余额: "当前{规则名}余额：{N}天"
    - Tab: 事假 | 调休 | 病假 | 年假 | 产假 | 陪产假
    - 无对应规则: "暂无{假期}余额信息" / "当前{假期}余额：-" / "暂无使用记录", 修改余额按钮禁用

  修改余额弹窗:
    - 标题: "修改{假期名称}余额"
    - 修改方式 select #changeType: 增加(默认) / 扣减
    - 修改值 input-number #changeValue (必须 > 0)
    - 理由 textarea #remark (必填)
    - 校验: 请输入修改值 / 请输入大于 0 的修改值 / 请输入理由
    - 成功 Toast: "假期余额调整成功", 抽屉与列表余额同步刷新

  导入:
    - 隐藏 input[name=file] 选择文件后 POST /r/.../leave-balances/import.data
    - 空/非法文件返回 statusCode=500, errCode=EX_0615, 页面 Toast 提示「文件内容不能为空」
================================================================
"""

import os
import re
import time
import zipfile

import pytest
import allure
from playwright.sync_api import sync_playwright, expect, Page


# ==================== 测试配置 ====================

BASE_URL = os.getenv("JIAQI_BASE_URL", "https://stargazer-test.mimiron.cn:8443")
BALANCE_URL = f"{BASE_URL}/infra-attendance/schedule-attendance/leave-balances"
LOGIN_URL = f"{BASE_URL}/login"
LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")  # conftest.py 自动加载 .env
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

TARGET_USER = "孟震宇"          # 测试账号本人, 修改余额后必须还原
RULE_YEAR = "年假"              # 有调整记录的规则
RULE_LABOR = "五一劳动节"       # 无调整记录的规则
TAB_LIST = ["事假", "调休", "病假", "年假", "产假", "陪产假"]


# ==================== 元素定位器 ====================

def export_btn(page: Page):
    return page.get_by_role("button", name=re.compile(r"导\s*出"))


def import_btn(page: Page):
    return page.get_by_role("button", name=re.compile(r"导\s*入"))


def file_input(page: Page):
    """导入组件的隐藏 file input"""
    return page.locator("input[type=file][name=file]").first


def search_input(page: Page):
    return page.locator("input[placeholder='输入姓名搜索']").first


def table_headers(page: Page):
    return [h.strip() for h in page.locator(".ant-table-thead th").all_inner_texts()
            if h.strip()]


def table_rows(page: Page):
    return page.locator(".ant-table-tbody > tr.ant-table-row")


def pagination(page: Page):
    return page.locator(".ant-pagination").first


def pagination_text(page: Page) -> str:
    return pagination(page).inner_text().replace("\n", " ")


def wait_pagination(page: Page, pattern: str, timeout: int = 20000):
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
        page.wait_for_timeout(500)
    raise AssertionError(f"分页文案未匹配 {pattern}, 实际: {last}")


def empty_state(page: Page):
    return page.locator(".ant-table-tbody .ant-empty-description")


def drawer(page: Page):
    """当前可见的 Drawer 内容区"""
    return page.locator(".ant-drawer-content:visible").last


def drawer_title(page: Page):
    return page.locator(".ant-drawer-title").last


def drawer_tabs(page: Page):
    return page.locator(".ant-drawer .ant-tabs-tab")


def modify_balance_btn(page: Page):
    return drawer(page).get_by_text("修改余额", exact=True).first


def current_modal(page: Page):
    return page.locator(".ant-modal:visible").last


def form_errors(page: Page):
    return [t.strip() for t in
            page.locator(".ant-form-item-explain-error").all_inner_texts()
            if t.strip()]


def message_toast(page: Page):
    return page.locator(".ant-message-notice")


# ==================== 辅助函数 ====================

def _is_logged_in_url(url: str) -> bool:
    return "/dashboard" in url or "/event" in url


def goto_balance_page(page: Page):
    """导航到假期余额页 (含 Cookie 失效重登)"""
    page.goto(f"{BALANCE_URL}?current=1&pageSize=100",
              wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2500)

    if "login" in page.url:
        page.locator("#login").fill(LOGIN_USERNAME)
        page.locator("#password").fill(LOGIN_PASSWORD)
        page.get_by_role("button", name=re.compile(r"登\s*录")).click()
        expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=25000)
        page.goto(f"{BALANCE_URL}?current=1&pageSize=100",
                  wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)

    try:
        expect(export_btn(page)).to_be_visible(timeout=15000)
        expect(table_rows(page).first).to_be_visible(timeout=15000)
    except AssertionError:
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        expect(export_btn(page)).to_be_visible(timeout=20000)


def column_index(page: Page, rule_prefix: str) -> int:
    """按表头前缀取列索引, 如 '年假' -> 匹配 '年假(天)'"""
    headers = table_headers(page)
    for i, h in enumerate(headers):
        if h.startswith(f"{rule_prefix}("):
            return i
    raise AssertionError(f"未找到假期列 '{rule_prefix}', 当前表头: {headers}")


def get_row_by_name(page: Page, name: str):
    rows = table_rows(page)
    for i in range(rows.count()):
        row = rows.nth(i)
        try:
            if row.locator("td").nth(0).inner_text().strip() == name:
                return row
        except Exception:
            continue
    return None


def cell_text(page: Page, user: str, rule: str) -> str:
    row = get_row_by_name(page, user)
    assert row is not None, f"列表中未找到员工 '{user}'"
    return row.locator("td").nth(column_index(page, rule)).inner_text().strip()


def balance_value(text: str):
    """'9.5' -> 9.5; '不限制余额'/'-' -> None"""
    try:
        return float(text)
    except ValueError:
        return None


def do_search(page: Page, keyword: str):
    """输入关键字后按 Enter, 等待列表请求返回"""
    si = search_input(page)
    si.click()
    si.fill(keyword)
    with page.expect_response(
            lambda r: "leave-balances.data" in r.url, timeout=25000):
        si.press("Enter")
    page.wait_for_timeout(1800)


def open_drawer(page: Page, user: str, rule: str):
    """点击指定员工/规则单元格, 打开使用记录抽屉"""
    row = get_row_by_name(page, user)
    assert row is not None, f"列表中未找到员工 '{user}'"
    row.locator("td").nth(column_index(page, rule)).locator("a").first.click()
    expect(drawer(page)).to_be_visible(timeout=10000)
    expect(drawer_title(page)).to_contain_text(f"{user}的假期使用记录")


def close_drawer(page: Page):
    if page.locator(".ant-drawer-content:visible").count():
        page.locator(".ant-drawer-close:visible").last.click()
        expect(page.locator(".ant-drawer-content:visible")).to_have_count(0, timeout=8000)


def drawer_balance(page: Page, rule: str):
    """从抽屉文案解析 '当前{规则}余额：N天'"""
    txt = drawer(page).inner_text()
    m = re.search(rf"当前{re.escape(rule)}余额：([0-9]+(?:\.[0-9]+)?)天", txt)
    return float(m.group(1)) if m else None


def open_modify_modal(page: Page):
    btn = modify_balance_btn(page)
    expect(btn).to_be_visible(timeout=8000)
    assert btn.is_enabled(), "'修改余额' 按钮应为可用状态"
    btn.click()
    modal = current_modal(page)
    expect(modal).to_be_visible(timeout=8000)
    return modal


def select_change_type(page: Page, modal, direction: str):
    modal.locator(".ant-select").first.click()
    page.wait_for_timeout(600)
    opt = page.locator(
        ".ant-select-dropdown:visible .ant-select-item-option",
        has_text=re.compile(rf"^{direction}$")
    ).first
    opt.click()
    page.wait_for_timeout(400)


def fill_modify_form(page: Page, modal, direction: str, value, reason: str):
    select_change_type(page, modal, direction)
    if value is not None:
        modal.locator("#changeValue").fill(str(value))
    if reason:
        modal.locator("#remark").fill(reason)


def save_modify(page: Page, modal):
    modal.get_by_role("button", name=re.compile(r"保\s*存")).click()


def adjust_balance(page: Page, direction: str, value, reason: str):
    """完整执行一次余额调整, 断言成功 Toast 且弹窗关闭"""
    modal = open_modify_modal(page)
    fill_modify_form(page, modal, direction, value, reason)
    save_modify(page, modal)
    expect(modal).not_to_be_visible(timeout=15000)
    expect(message_toast(page).filter(has_text="假期余额调整成功")).to_be_visible(timeout=6000)


def safe_restore(page: Page, user: str, rule: str, target: float):
    """兜底还原余额 (仅在异常路径调用)"""
    try:
        if page.locator(".ant-modal:visible").count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
        if page.locator(".ant-drawer-content:visible").count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
        goto_balance_page(page)
        open_drawer(page, user, rule)
        cur = drawer_balance(page, rule)
        if cur is None or abs(cur - target) < 1e-6:
            return
        diff = round(cur - target, 2)
        if diff > 0:
            adjust_balance(page, "扣减", diff, "AT自动化-异常还原")
        else:
            adjust_balance(page, "增加", abs(diff), "AT自动化-异常还原")
    except Exception:
        pass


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
    # 测试环境偶发登录响应慢, 最多重试一次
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
def reset_to_balance_page(logged_in_page: Page):
    """每个用例前回到假期余额列表页"""
    goto_balance_page(logged_in_page)
    yield


# ==================== 测试用例 ====================


@allure.feature("值班管理-假期余额")
@allure.label("owner", "自动化测试")
@allure.link(f"{LOGIN_URL}", name="被测系统登录页")
class TestJiaQiYue:
    """观星系统 - 值班管理 > 假期余额 E2E 测试"""

    # ---------- 一、页面加载与展示 ----------

    @allure.story("页面加载")
    @allure.title("进入假期余额页, 工具栏/固定列/动态列/分页正常")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_page_load(self, logged_in_page: Page):
        with allure.step("验证导出/导入按钮可见"):
            expect(export_btn(logged_in_page)).to_be_visible()
            expect(import_btn(logged_in_page)).to_be_visible()

        with allure.step("验证搜索框可见"):
            expect(search_input(logged_in_page)).to_be_visible()

        with allure.step("验证固定列表头"):
            headers = table_headers(logged_in_page)
            assert headers[:4] == [
                "姓名", "所属楼栋", "入职日期", "首次参加工作日期"
            ], f"固定列表头不正确: {headers[:4]}"

        with allure.step("验证动态假期列格式为 '规则名(天)'"):
            dynamic = headers[4:]
            assert dynamic, "动态假期列为空"
            for h in dynamic:
                assert re.search(r".+\(天\)$", h), f"假期列格式异常: {h}"

        with allure.step("验证分页统计文案"):
            expect(pagination(logged_in_page)).to_be_visible()
            assert re.search(
                r"第\s*\d+-\d+\s*条/总共\s*\d+\s*条",
                pagination_text(logged_in_page)), pagination_text(logged_in_page)

    @allure.story("页面加载")
    @allure.title("日期为空时显示 '-' 占位")
    @allure.severity(allure.severity_level.NORMAL)
    def test_empty_date_placeholder(self, logged_in_page: Page):
        row = table_rows(logged_in_page).nth(1)
        cells = row.locator("td")
        for idx in (2, 3):  # 入职日期 / 首次参加工作日期
            text = cells.nth(idx).inner_text().strip()
            if text:
                assert re.match(r"^\d{4}-\d{2}-\d{2}$", text) or text == "-", (
                    f"日期列展示异常: '{text}'")

    # ---------- 二、姓名搜索 ----------

    @allure.story("姓名搜索")
    @allure.title("输入完整姓名搜索, 仅返回匹配记录")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_by_name(self, logged_in_page: Page):
        do_search(logged_in_page, TARGET_USER)
        expect(table_rows(logged_in_page).first).to_be_visible()
        assert table_rows(logged_in_page).count() >= 1
        assert TARGET_USER in table_rows(logged_in_page).first.locator("td").nth(0).inner_text()

    @allure.story("姓名搜索")
    @allure.title("搜索不存在的姓名, 展示空态")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_not_found(self, logged_in_page: Page):
        do_search(logged_in_page, "不存在的用户XYZ123")
        assert table_rows(logged_in_page).count() == 0
        expect(empty_state(logged_in_page).first).to_have_text("暂无数据")
        assert not pagination(logged_in_page).is_visible(), "空态下分页应隐藏"

    @allure.story("姓名搜索")
    @allure.title("清空搜索条件, 恢复全量列表")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_clear_restore(self, logged_in_page: Page):
        do_search(logged_in_page, TARGET_USER)
        assert table_rows(logged_in_page).count() >= 1

        do_search(logged_in_page, "")
        assert table_rows(logged_in_page).count() > 1, "清空搜索后应恢复全量数据"
        expect(empty_state(logged_in_page)).to_have_count(0)

    # ---------- 三、分页 ----------

    @allure.story("分页")
    @allure.title("切换每页 10 条, 行数与分页文案正确")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination_page_size_10(self, logged_in_page: Page):
        pagination(logged_in_page).locator(".ant-select").first.click()
        logged_in_page.wait_for_timeout(700)
        logged_in_page.locator(
            ".ant-select-dropdown:visible .ant-select-item-option",
            has_text="10 条/页").first.click()
        expect(logged_in_page).to_have_url(re.compile(r"pageSize=10"), timeout=15000)

        expect(table_rows(logged_in_page)).to_have_count(10, timeout=25000)
        wait_pagination(logged_in_page, r"第\s*1-10\s*条/总共\s*\d+\s*条")

    @allure.story("分页")
    @allure.title("点击下一页, 分页区间前移 10 条")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination_next_page(self, logged_in_page: Page):
        logged_in_page.goto(f"{BALANCE_URL}?current=1&pageSize=10",
                            wait_until="domcontentloaded", timeout=30000)
        expect(table_rows(logged_in_page)).to_have_count(10, timeout=25000)
        wait_pagination(logged_in_page, r"第\s*1-10\s*条")

        logged_in_page.locator(".ant-pagination-next").click()
        wait_pagination(logged_in_page, r"第\s*11-20\s*条/总共\s*\d+\s*条")
        expect(table_rows(logged_in_page)).to_have_count(10, timeout=20000)

    # ---------- 四、假期使用记录抽屉 ----------

    @allure.story("使用记录抽屉")
    @allure.title("点击年假余额, 打开明细抽屉并展示规则与当前余额")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_open_balance_drawer(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        txt = drawer(logged_in_page).inner_text()
        assert f"{RULE_YEAR}规则：" in txt, txt[:200]
        assert re.search(rf"当前{RULE_YEAR}余额：([0-9.]+)天", txt), txt[:200]
        assert drawer_balance(logged_in_page, RULE_YEAR) is not None

    @allure.story("使用记录抽屉")
    @allure.title("六个假期 Tab 可切换, 无规则时修改余额按钮禁用")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_drawer_tabs_and_disabled_modify(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        with allure.step("验证 6 个假期类型 Tab"):
            assert drawer_tabs(logged_in_page).all_inner_texts() == TAB_LIST

        with allure.step("逐个切换 Tab 无异常"):
            for name in TAB_LIST:
                drawer_tabs(logged_in_page).filter(has_text=re.compile(rf"^{name}$")).first.click()
                logged_in_page.wait_for_timeout(600)
                expect(drawer(logged_in_page)).to_contain_text(f"{name}")

        with allure.step("事假无规则: 展示空态且修改余额禁用"):
            drawer_tabs(logged_in_page).filter(has_text=re.compile(r"^事假$")).first.click()
            logged_in_page.wait_for_timeout(1000)
            txt = drawer(logged_in_page).inner_text()
            assert "暂无事假余额信息" in txt, txt[:300]
            assert "当前事假余额：-" in txt, txt[:300]
            assert "暂无使用记录" in txt, txt[:300]
            assert not modify_balance_btn(logged_in_page).is_enabled(), (
                "无规则时修改余额按钮应禁用")

    @allure.story("使用记录抽屉")
    @allure.title("点击非年假列, 默认展示对应规则信息")
    @allure.severity(allure.severity_level.NORMAL)
    def test_drawer_other_rule(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_LABOR)
        txt = drawer(logged_in_page).inner_text()
        assert f"{RULE_LABOR}规则：" in txt, txt[:300]
        assert re.search(rf"当前{RULE_LABOR}余额：([0-9.]+)天", txt), txt[:300]
        assert "暂无使用记录" in txt, txt[:300]

    @allure.story("使用记录抽屉")
    @allure.title("关闭抽屉后列表状态保持")
    @allure.severity(allure.severity_level.MINOR)
    def test_close_drawer(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        close_drawer(logged_in_page)
        expect(export_btn(logged_in_page)).to_be_visible()
        assert table_rows(logged_in_page).count() > 0

    # ---------- 五、修改余额 ----------

    @allure.story("修改余额")
    @allure.title("空表单保存, 触发表单必填校验")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_modify_empty_validation(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        modal = open_modify_modal(logged_in_page)
        expect(modal.locator(".ant-modal-title")).to_contain_text(f"修改{RULE_YEAR}余额")

        save_modify(logged_in_page, modal)
        expect(current_modal(logged_in_page)).to_be_visible()
        logged_in_page.wait_for_timeout(800)
        errs = form_errors(logged_in_page)
        assert any("请输入修改值" in e for e in errs), f"缺少修改值必填校验: {errs}"
        assert any("大于 0" in e for e in errs), f"缺少大于0校验: {errs}"
        assert any("请输入理由" in e for e in errs), f"缺少理由必填校验: {errs}"

        modal.get_by_role("button", name=re.compile(r"取\s*消")).click()
        close_drawer(logged_in_page)

    @allure.story("修改余额")
    @allure.title("修改值为 0, 校验必须大于 0")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_modify_zero_validation(self, logged_in_page: Page):
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        modal = open_modify_modal(logged_in_page)
        fill_modify_form(logged_in_page, modal, "增加", "0", "AT自动化-校验0")
        save_modify(logged_in_page, modal)
        expect(current_modal(logged_in_page)).to_be_visible()
        logged_in_page.wait_for_timeout(800)
        errs = form_errors(logged_in_page)
        assert any("大于 0" in e for e in errs), f"0 值未被拦截: {errs}"

        modal.get_by_role("button", name=re.compile(r"取\s*消")).click()
        close_drawer(logged_in_page)

    @allure.story("修改余额")
    @allure.title("取消修改, 余额与记录不变")
    @allure.severity(allure.severity_level.NORMAL)
    def test_modify_cancel(self, logged_in_page: Page):
        before = balance_value(cell_text(logged_in_page, TARGET_USER, RULE_YEAR))
        open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
        modal = open_modify_modal(logged_in_page)
        fill_modify_form(logged_in_page, modal, "增加", "1", "AT自动化-取消不保存")
        modal.get_by_role("button", name=re.compile(r"取\s*消")).click()
        expect(current_modal(logged_in_page)).to_have_count(0, timeout=8000)

        assert drawer_balance(logged_in_page, RULE_YEAR) == before
        close_drawer(logged_in_page)
        assert balance_value(cell_text(logged_in_page, TARGET_USER, RULE_YEAR)) == before

    @allure.story("修改余额")
    @allure.title("增加 1 天后扣减 1 天, 余额与记录同步且可还原")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_modify_add_and_restore(self, logged_in_page: Page):
        before = balance_value(cell_text(logged_in_page, TARGET_USER, RULE_YEAR))
        assert before is not None, f"'{RULE_YEAR}' 当前余额非数值, 无法执行调整"
        restored = False
        try:
            with allure.step("打开抽屉并增加 1 天"):
                open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
                assert drawer_balance(logged_in_page, RULE_YEAR) == before
                adjust_balance(logged_in_page, "增加", 1, "AT自动化-增加1天")

            with allure.step("刷新列表, 单元格余额 +1"):
                goto_balance_page(logged_in_page)
                assert balance_value(
                    cell_text(logged_in_page, TARGET_USER, RULE_YEAR)) == before + 1

            with allure.step("再次打开抽屉, 抽屉余额与列表一致"):
                open_drawer(logged_in_page, TARGET_USER, RULE_YEAR)
                assert drawer_balance(logged_in_page, RULE_YEAR) == before + 1

            with allure.step("扣减 1 天并刷新, 余额还原"):
                adjust_balance(logged_in_page, "扣减", 1, "AT自动化-扣减还原")
                goto_balance_page(logged_in_page)
                assert balance_value(
                    cell_text(logged_in_page, TARGET_USER, RULE_YEAR)) == before
                restored = True
        finally:
            if not restored:
                safe_restore(logged_in_page, TARGET_USER, RULE_YEAR, before)

    # ---------- 六、导出 ----------

    @allure.story("导出")
    @allure.title("导出假期余额, 下载 xlsx 且包含固定列")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_export_download_xlsx(self, logged_in_page: Page, tmp_path):
        with logged_in_page.expect_download(timeout=40000) as dl_info:
            export_btn(logged_in_page).click()
        dl = dl_info.value

        assert dl.suggested_filename == "假期余额.xlsx", dl.suggested_filename
        path = tmp_path / dl.suggested_filename
        dl.save_as(str(path))
        assert path.stat().st_size > 0, "导出文件为空"

        with allure.step("校验导出文件表头"):
            with zipfile.ZipFile(path) as zf:
                sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            for head in ("登录名", "姓名", "所属楼栋", "入职日期", "首次参加工作日期"):
                assert f"<t>{head}</t>" in sheet, f"导出文件缺少列: {head}"

    # ---------- 七、导入 ----------

    @allure.story("导入")
    @allure.title("导入组件仅接受 xlsx/xls 文件")
    @allure.severity(allure.severity_level.NORMAL)
    def test_import_accept_attr(self, logged_in_page: Page):
        expect(file_input(logged_in_page)).to_have_attribute("accept", ".xlsx,.xls")

    @allure.story("导入")
    @allure.title("导入空内容文件, 后端返回 EX_0615 且不产生脏数据")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_import_invalid_file(self, logged_in_page: Page, tmp_path):
        bad = tmp_path / "bad.xlsx"
        bad.write_text("not an excel", encoding="utf-8")

        with logged_in_page.expect_response(
                lambda r: "leave-balances/import" in r.url, timeout=40000) as resp_info:
            file_input(logged_in_page).set_input_files(str(bad))
        resp = resp_info.value
        body = resp.text()

        assert resp.status == 200
        assert "EX_0615" in body or "文件内容不能为空" in body, body[:300]
        # 校验失败后列表仍可正常展示, 数据未被破坏
        expect(export_btn(logged_in_page)).to_be_visible(timeout=10000)
        assert table_rows(logged_in_page).count() > 0

    @allure.story("导入")
    @allure.title("导入非法文件, 展示后端错误提示")
    @allure.severity(allure.severity_level.NORMAL)
    def test_import_invalid_shows_message(self, logged_in_page: Page, tmp_path):
        bad = tmp_path / "bad2.xlsx"
        bad.write_text("not an excel", encoding="utf-8")
        with logged_in_page.expect_response(
                lambda r: "leave-balances/import" in r.url, timeout=40000):
            file_input(logged_in_page).set_input_files(str(bad))

        expect(message_toast(logged_in_page).filter(
            has_text="文件内容不能为空")).to_be_visible(timeout=8000)
        expect(export_btn(logged_in_page)).to_be_visible(timeout=10000)


@allure.feature("值班管理-假期余额")
class TestJiaQiYueNotAutomated:
    """无法稳定自动化的场景, 保留占位便于评审与手工执行"""

    @allure.title("扣减超过当前余额")
    @pytest.mark.skip(reason="需求未定义: 是否允许扣成负数/超余额扣减, 待产品确认后补充")
    def test_deduct_over_balance(self):
        pass

    @allure.title("并发修改同一员工余额")
    @pytest.mark.skip(reason="需双会话并发与时序控制, 手工执行 TC-JQYE-054")
    def test_concurrent_modify(self):
        pass

    @allure.title("权限差异")
    @pytest.mark.skip(reason="需普通员工账号, 手工执行 TC-JQYE-053")
    def test_permission(self):
        pass

    @allure.title("导入 5000 行大文件")
    @pytest.mark.skip(reason="大文件构造与耗时不可控, 手工执行 TC-JQYE-051")
    def test_import_large_file(self):
        pass
