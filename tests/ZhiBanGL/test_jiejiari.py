# -*- coding: utf-8 -*-
"""
观星系统 - 值班管理 > 节假日管理 E2E 自动化测试
================================================================
技术栈: Python + Playwright + pytest + allure
被测地址: https://stargazer-test.mimiron.cn:8443/infra-attendance/schedule-attendance/holidays

页面结构 (基于 Playwright 快照实测 2026-11-30):
  规则列表页:
    - 工具栏: [新增节假日规则]
    - 表头: 规则名称(带表头筛选) | 更新时间 | 更新人 | 操作
    - 规则名称: 链接按钮, 点击打开查看抽屉
    - 操作: 查看 / 编辑 / 删除
    - 分页: "第 N-M 条/总共 X 条" + 页码, 固定 pageSize=10, 无条/页切换
    - 空态: "暂无数据", 分页组件移除

  规则名称筛选 (表头搜索图标):
    - 气泡内 input[placeholder="通过规则名称搜索"] + [重置] [确定]
    - 服务端过滤 ruleName contains, Enter 或 确定 触发

  新增/查看/编辑抽屉 (右侧):
    - 标题: 新增规则 / {规则名称}; 按钮: 取消/确定 (查看为 关闭)
    - 必填: 规则名称 #ruleName, 国家/地区代码 #countryCode
    - 编辑时国家/地区代码禁用; 查看时规则名称禁用
    - 年份选择器 input[placeholder="请选择年份"], 默认当前年, 按十年分组
    - 搜索 input[placeholder="通过节日名称搜索"] (按节日名称过滤条目)
    - [新 建] 打开 "节日信息" 子抽屉
    - 节日条目表: 节日名称 | 状态 | 开始日期 | 结束日期 | 节日日期 | 调休上班日期 | 更新人 | 更新时间 | 操作(编辑/启用|停用)
    - 状态: 已启用(绿点) / 已停用 / 空值
    - 必填校验: 请输入规则名称 / 请输入国家/地区代码

  节日信息子抽屉:
    - 节日名称 #holidayName (中文) / #holidayNameI18n (英语), [添加多种语言] 多选 中文/英语/马来语
    - 起止日期 日期范围选择器 (开始日期/结束日期)
    - 节日日期 #holidayDates 多选, 选项=起止区间内每一天
    - 调休上班日期 #workDates 多选, 选填, 选项=起止区间内日期
    - 必填校验: 请输入节日名称 / 请选择起止日期 / 请选择节日日期

  删除规则:
    - 气泡二次确认 "确认删除该节假日规则？" + [取消] [确定]

  实测提示文案:
    - 创建: 节假日规则创建成功    删除: 节假日规则删除成功
    - 更新规则: 节假日规则更新成功  停用条目: 节日停用成功  启用条目: 节日启用成功
================================================================
"""

import os
import re
import time
import datetime

import pytest
import allure
from playwright.sync_api import sync_playwright, expect, Page


# ==================== 测试配置 ====================

BASE_URL = os.getenv("JJR_BASE_URL", "https://stargazer-test.mimiron.cn:8443")
HOLIDAY_URL = f"{BASE_URL}/infra-attendance/schedule-attendance/holidays"
LOGIN_URL = f"{BASE_URL}/login"
LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")  # conftest.py 自动加载 .env
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

BASELINE_RULE = "测试规则"          # 有 2 条节日条目的稳定基础数据
VIEW_RULE = "元旦"                  # 用于查看模式校验
AT_PREFIX = "AT_节日规则_"          # 自动化数据前缀, 用完即删


# ==================== 元素定位器 ====================

def add_btn(page: Page):
    return page.get_by_role("button", name=re.compile(r"新增节假日规则"))


def main_table(page: Page):
    """页面主表格 (抽屉内的表格会追加在 DOM 后面, 用 first 锁定主列表)"""
    return page.locator(".ant-table-wrapper").first


def main_rows(page: Page):
    return main_table(page).locator(".ant-table-tbody > tr.ant-table-row")


def main_headers(page: Page) -> list:
    return [h.strip() for h in main_table(page).locator(".ant-table-thead th").all_inner_texts()
            if h.strip()]


def pagination(page: Page):
    return main_table(page).locator(".ant-pagination")


def pagination_text(page: Page) -> str:
    return pagination(page).inner_text().replace("\n", " ")


def filter_trigger(page: Page):
    return main_table(page).locator(".ant-table-filter-trigger").first


def filter_dropdown(page: Page):
    return page.locator(".ant-table-filter-dropdown:visible").last


def drawer(page: Page):
    """当前最上层可见抽屉内容区"""
    return page.locator(".ant-drawer-content:visible").last


def drawer_title(page: Page):
    return page.locator(".ant-drawer-title:visible").last


def item_rows(page: Page):
    """抽屉内节日条目表格行"""
    return drawer(page).locator(".ant-table-tbody > tr.ant-table-row")


def form_errors(page: Page) -> list:
    return [t.strip() for t in
            page.locator(".ant-form-item-explain-error").all_inner_texts() if t.strip()]


def message_toast(page: Page):
    return page.locator(".ant-message-notice")


# ==================== 辅助函数 ====================

def _is_logged_in_url(url: str) -> bool:
    return "/dashboard" in url or "/event" in url


def goto_holiday_page(page: Page):
    """导航到节假日管理页 (含 Cookie 失效重登)"""
    page.goto(f"{HOLIDAY_URL}?current=1&pageSize=10",
              wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2500)

    if "login" in page.url:
        page.locator("#login").fill(LOGIN_USERNAME)
        page.locator("#password").fill(LOGIN_PASSWORD)
        page.get_by_role("button", name=re.compile(r"登\s*录")).click()
        expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=25000)
        page.goto(f"{HOLIDAY_URL}?current=1&pageSize=10",
                  wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)

    try:
        expect(add_btn(page)).to_be_visible(timeout=15000)
        expect(main_rows(page).first).to_be_visible(timeout=15000)
    except AssertionError:
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        expect(add_btn(page)).to_be_visible(timeout=20000)


def find_rule_row(page: Page, name: str, contains: bool = False):
    rows = main_rows(page)
    for i in range(rows.count()):
        row = rows.nth(i)
        try:
            text = row.locator("td").nth(0).inner_text().strip()
        except Exception:
            continue
        if (name in text) if contains else (text == name):
            return row
    return None


def wait_for_rule(page: Page, name: str, timeout: int = 20000):
    """轮询等待规则出现在列表 (保存后列表异步刷新)"""
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        row = find_rule_row(page, name)
        if row is not None:
            return row
        page.wait_for_timeout(500)
    return None


def wait_rule_gone(page: Page, name: str, timeout: int = 15000) -> bool:
    """轮询等待规则从列表移除"""
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        if find_rule_row(page, name) is None:
            return True
        page.wait_for_timeout(400)
    return False


def total_count(page: Page) -> int:
    m = re.search(r"总共\s*(\d+)\s*条", pagination_text(page))
    return int(m.group(1)) if m else 0


def open_add_drawer(page: Page):
    add_btn(page).click()
    expect(drawer_title(page)).to_have_text("新增规则", timeout=10000)
    page.wait_for_timeout(800)
    return drawer(page)


def open_rule_view(page: Page, name: str):
    row = find_rule_row(page, name)
    assert row is not None, f"规则列表未找到 '{name}'"
    row.locator("td").first.locator("button").first.click()
    expect(drawer(page)).to_be_visible(timeout=10000)
    expect(drawer_title(page)).to_contain_text(name)
    page.wait_for_timeout(1000)
    return drawer(page)


def open_rule_edit(page: Page, name: str):
    row = find_rule_row(page, name)
    assert row is not None, f"规则列表未找到 '{name}'"
    row.get_by_text("编辑", exact=True).click()
    expect(drawer(page)).to_be_visible(timeout=10000)
    page.wait_for_timeout(1200)
    return drawer(page)


def close_all_drawers(page: Page):
    """优先点取消/关闭, 兜底 Escape, 避免遗留遮罩影响后续操作"""
    for _ in range(4):
        if not page.locator(".ant-drawer-content:visible").count():
            return
        try:
            page.locator(".ant-drawer-content:visible").last.locator("button").filter(
                has_text=re.compile(r"取\s*消|关\s*闭")).first.click(timeout=3000)
        except Exception:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass
        page.wait_for_timeout(700)


def apply_filter(page: Page, keyword: str):
    """表头筛选: 输入关键字后回车, 等待列表请求返回"""
    filter_trigger(page).click()
    page.wait_for_timeout(600)
    box = filter_dropdown(page).locator("input").first
    box.fill(keyword)
    with page.expect_response(
            lambda r: "holidays.data" in r.url and "ruleName" in r.url, timeout=25000):
        box.press("Enter")
    page.wait_for_timeout(1500)


def reset_filter(page: Page, expected_total: int = None, timeout: int = 20000):
    """重置表头筛选; 轮询总数直到恢复 (重置可能立即请求, 不强制绑定某次响应)"""
    filter_trigger(page).click()
    page.wait_for_timeout(600)
    filter_dropdown(page).locator("button").filter(has_text=re.compile(r"重\s*置")).first.click()
    page.wait_for_timeout(500)
    try:
        filter_dropdown(page).locator("button").filter(
            has_text=re.compile(r"^确\s*定$")).first.click(timeout=3000)
    except Exception:
        pass

    deadline = time.time() + timeout / 1000
    last = None
    while time.time() < deadline:
        try:
            last = total_count(page)
            if expected_total is None or last == expected_total:
                page.wait_for_timeout(600)
                return
        except Exception:
            pass
        page.wait_for_timeout(500)
    raise AssertionError(f"重置筛选后总数未恢复, 期望 {expected_total}, 实际 {last}")


def pick_date_range(page: Page, container, offset: int = 1, span: int = 2):
    """在起止日期选择器中选取两个可见日期, 返回 (开始, 结束) ISO 字符串"""
    ins = container.locator(".ant-picker input")
    ins.nth(0).click()
    page.wait_for_timeout(700)

    cells = page.locator(
        ".ant-picker-dropdown:visible td.ant-picker-cell-in-view:not(.ant-picker-cell-disabled)[title]")
    titles = []
    for i in range(cells.count()):
        t = cells.nth(i).get_attribute("title")
        if t and t not in titles:
            titles.append(t)
    titles.sort()
    assert len(titles) > offset + span, f"日期面板可选日期过少: {titles}"

    d1 = titles[offset]
    d2 = titles[offset + span]
    page.locator(f".ant-picker-dropdown:visible td[title='{d1}']").first.click()
    page.wait_for_timeout(400)
    page.locator(f".ant-picker-dropdown:visible td[title='{d2}']").first.click()
    page.wait_for_timeout(600)
    return d1, d2


def holiday_date_options(page: Page, container):
    """展开节日日期下拉, 返回选项文本列表"""
    container.locator(".ant-select:has(input#holidayDates)").first.click()
    page.wait_for_timeout(800)
    return [o.inner_text().strip() for o in
            page.locator(".ant-select-dropdown:visible .ant-select-item-option").all()]


def close_select_dropdown(page: Page):
    """点击抽屉标题关闭下拉, 避免 Escape 误关抽屉"""
    page.locator(".ant-drawer-title:visible").last.click(force=True)
    page.wait_for_timeout(500)


def create_rule(page: Page, name: str, code: str = "999",
                item_name: str = None, date_offset: int = 1, date_span: int = 2):
    """创建规则; item_name 非空时同时创建一条节日条目. 返回 (start, end) 或 None"""
    d = open_add_drawer(page)
    d.locator("#ruleName").fill(name)
    d.locator("#countryCode").fill(code)

    rng = None
    if item_name:
        d.get_by_role("button", name=re.compile(r"新\s*建")).click()
        page.wait_for_timeout(1200)
        nd = drawer(page)
        expect(drawer_title(page)).to_have_text("节日信息")
        nd.locator("#holidayName").fill(item_name)
        start, end = pick_date_range(page, nd, offset=date_offset, span=date_span)
        opts = holiday_date_options(page, nd)
        assert opts, "节日日期无可选项"
        page.locator(".ant-select-dropdown:visible .ant-select-item-option").first.click()
        page.wait_for_timeout(400)
        close_select_dropdown(page)
        nd.get_by_role("button", name=re.compile(r"^确\s*定$")).click()
        page.wait_for_timeout(1200)
        rng = (start, end)

    drawer(page).get_by_role("button", name=re.compile(r"^确\s*定$")).click()
    expect(message_toast(page).filter(has_text="节假日规则创建成功")).to_be_visible(timeout=12000)
    page.wait_for_timeout(1200)
    return rng


def delete_rule(page: Page, name: str, contains: bool = False) -> bool:
    """通过列表删除规则 (含二次确认), 返回是否执行删除"""
    row = find_rule_row(page, name, contains=contains)
    if row is None:
        return False
    row.get_by_text("删除", exact=True).click()
    page.wait_for_timeout(800)
    pop = page.locator(".ant-popover:visible").last
    expect(pop).to_contain_text("确认删除该节假日规则？")
    pop.get_by_role("button", name=re.compile(r"^确\s*定$")).click()
    expect(message_toast(page).filter(has_text="节假日规则删除成功")).to_be_visible(timeout=12000)
    page.wait_for_timeout(1200)
    return True


def safe_cleanup(page: Page, *names: str):
    """异常路径兜底清理 AT_ 规则, 避免测试数据残留"""
    for name in names:
        if not name:
            continue
        try:
            close_all_drawers(page)
            goto_holiday_page(page)
            if find_rule_row(page, name) is not None:
                delete_rule(page, name)
            elif find_rule_row(page, name, contains=True) is not None:
                delete_rule(page, name, contains=True)
        except Exception:
            pass


def unique_name() -> str:
    return AT_PREFIX + datetime.datetime.now().strftime("%m%d%H%M%S")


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
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1500)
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
def reset_to_holiday_page(logged_in_page: Page):
    """每个用例前回到节假日管理列表页, 并重置鼠标位置避免头像浮层干扰"""
    goto_holiday_page(logged_in_page)
    logged_in_page.mouse.move(0, 0)
    yield


# ==================== 测试用例 ====================


@allure.feature("值班管理-节假日管理")
@allure.label("owner", "自动化测试")
@allure.link(f"{LOGIN_URL}", name="被测系统登录页")
class TestJieJiaRi:
    """观星系统 - 值班管理 > 节假日管理 E2E 测试"""

    # ---------- 一、页面加载与列表展示 ----------

    @allure.story("页面加载")
    @allure.title("进入节假日管理页, 工具栏/表头/分页正常")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_page_load(self, logged_in_page: Page):
        with allure.step("新增按钮可见"):
            expect(add_btn(logged_in_page)).to_be_visible()

        with allure.step("表头为固定 4 列"):
            assert main_headers(logged_in_page) == ["规则名称", "更新时间", "更新人", "操作"], (
                main_headers(logged_in_page))

        with allure.step("分页统计文案正确"):
            expect(pagination(logged_in_page)).to_be_visible()
            assert re.search(r"第\s*\d+-\d+\s*条/总共\s*\d+\s*条",
                             pagination_text(logged_in_page)), pagination_text(logged_in_page)

    @allure.story("页面加载")
    @allure.title("列表行字段与操作列展示正确")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_list_row_fields(self, logged_in_page: Page):
        row = main_rows(logged_in_page).first
        cells = row.locator("td")
        assert cells.count() == 4, f"数据行应为 4 列, 实际 {cells.count()}"

        with allure.step("更新时间格式或占位符"):
            upd = cells.nth(1).inner_text().strip()
            assert re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", upd) or upd == "-", upd

        with allure.step("操作列含查看/编辑/删除"):
            ops = cells.nth(3).inner_text()
            for action in ("查看", "编辑", "删除"):
                assert action in ops, f"操作列缺少 {action}: {ops}"

    @allure.story("页面加载")
    @allure.title("单页分页按钮禁用")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination_single_page(self, logged_in_page: Page):
        total = total_count(logged_in_page)
        assert total >= 1, "列表应有数据"
        assert re.search(r"第\s*1-\d+\s*条/总共\s*\d+\s*条",
                         pagination_text(logged_in_page)), pagination_text(logged_in_page)
        expect(main_table(logged_in_page).locator(".ant-pagination-prev")).to_have_class(
            re.compile("ant-pagination-disabled"))
        if total <= 10:
            expect(main_table(logged_in_page).locator(".ant-pagination-next")).to_have_class(
                re.compile("ant-pagination-disabled"))

    # ---------- 二、规则名称筛选 ----------

    @allure.story("规则名称筛选")
    @allure.title("关键字筛选仅返回匹配规则")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_filter_by_name(self, logged_in_page: Page):
        apply_filter(logged_in_page, "测试")
        rows = main_rows(logged_in_page)
        expect(rows.first).to_be_visible()
        assert rows.count() >= 1
        for i in range(rows.count()):
            assert "测试" in rows.nth(i).locator("td").first.inner_text(), "筛选结果包含不匹配记录"

    @allure.story("规则名称筛选")
    @allure.title("筛选不存在的名称展示空态")
    @allure.severity(allure.severity_level.NORMAL)
    def test_filter_not_found(self, logged_in_page: Page):
        apply_filter(logged_in_page, "不存在XYZ_AT_999")
        assert main_rows(logged_in_page).count() == 0
        expect(main_table(logged_in_page).locator(".ant-empty-description").first).to_have_text("暂无数据")
        assert pagination(logged_in_page).count() == 0, "空态下分页应移除"

    @allure.story("规则名称筛选")
    @allure.title("重置筛选恢复全量列表")
    @allure.severity(allure.severity_level.NORMAL)
    def test_filter_reset_restore(self, logged_in_page: Page):
        before = total_count(logged_in_page)
        apply_filter(logged_in_page, "测试")
        assert main_rows(logged_in_page).count() >= 1

        reset_filter(logged_in_page, expected_total=before)
        assert main_rows(logged_in_page).count() > 1, "重置后应恢复全量数据"
        assert total_count(logged_in_page) == before, "重置后总数应与筛选前一致"

    @allure.story("规则名称筛选")
    @allure.title("筛选特殊字符不报错不注入")
    @allure.severity(allure.severity_level.MINOR)
    def test_filter_special_chars(self, logged_in_page: Page):
        apply_filter(logged_in_page, "%_'\"<>")
        expect(add_btn(logged_in_page)).to_be_visible(timeout=10000)
        assert main_rows(logged_in_page).count() == 0
        expect(main_table(logged_in_page).locator(".ant-empty-description").first).to_have_text("暂无数据")

    # ---------- 三、新增规则 ----------

    @allure.story("新增规则")
    @allure.title("空表单保存触发两项必填校验")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_add_required_validation(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        expect(drawer_title(logged_in_page)).to_have_text("新增规则")

        d.get_by_role("button", name=re.compile(r"^确\s*定$")).click()
        logged_in_page.wait_for_timeout(1000)
        errs = form_errors(logged_in_page)
        assert "请输入规则名称" in errs, f"缺少规则名称校验: {errs}"
        assert "请输入国家/地区代码" in errs, f"缺少国家代码校验: {errs}"
        expect(drawer(logged_in_page)).to_be_visible()

        close_all_drawers(logged_in_page)

    @allure.story("新增规则")
    @allure.title("新增时年份默认当前年份")
    @allure.severity(allure.severity_level.NORMAL)
    def test_add_year_default(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        year_input = d.locator("input[placeholder='请选择年份']")
        expect(year_input).to_be_visible()
        assert year_input.input_value() == str(datetime.date.today().year), (
            f"年份默认值错误: {year_input.input_value()}")
        close_all_drawers(logged_in_page)

    @allure.story("新增规则")
    @allure.title("初始规则无节日条目, 年份默认当前年")
    @allure.severity(allure.severity_level.NORMAL)
    def test_add_drawer_empty_items(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        assert d.locator(".ant-table-tbody .ant-empty-description").first.inner_text().strip() == "暂无数据"
        assert item_rows(logged_in_page).count() == 0
        close_all_drawers(logged_in_page)

    # ---------- 四、查看与编辑 ----------

    @allure.story("查看规则")
    @allure.title("点击规则名称打开查看抽屉, 名称只读")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_view_mode_readonly_name(self, logged_in_page: Page):
        row = main_rows(logged_in_page).first
        name = row.locator("td").first.inner_text().strip()
        d = open_rule_view(logged_in_page, name)

        expect(drawer_title(logged_in_page)).to_have_text(name)
        expect(d.locator("#ruleName")).to_be_disabled()
        expect(d.locator("button").filter(
            has_text=re.compile(r"^关\s*闭$")).first).to_be_visible()
        close_all_drawers(logged_in_page)

    @allure.story("编辑规则")
    @allure.title("编辑模式国家/地区代码禁用")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_edit_country_code_disabled(self, logged_in_page: Page):
        row = find_rule_row(logged_in_page, BASELINE_RULE)
        assert row is not None, f"缺少基础数据 '{BASELINE_RULE}'"
        d = open_rule_edit(logged_in_page, BASELINE_RULE)

        expect(d.locator("#ruleName")).to_be_enabled()
        expect(d.locator("#countryCode")).to_be_disabled()
        close_all_drawers(logged_in_page)

    @allure.story("编辑规则")
    @allure.title("取消编辑不修改列表数据")
    @allure.severity(allure.severity_level.NORMAL)
    def test_edit_cancel_no_change(self, logged_in_page: Page):
        row = find_rule_row(logged_in_page, BASELINE_RULE)
        assert row is not None, f"缺少基础数据 '{BASELINE_RULE}'"
        original = row.locator("td").first.inner_text().strip()

        d = open_rule_edit(logged_in_page, BASELINE_RULE)
        d.locator("#ruleName").fill(original + "_AT取消")
        d.get_by_role("button", name=re.compile(r"^取\s*消$")).click()
        expect(logged_in_page.locator(".ant-drawer-content:visible")).to_have_count(0, timeout=8000)

        assert find_rule_row(logged_in_page, original) is not None, "取消后规则名称不应变化"

    # ---------- 五、删除规则 ----------

    @allure.story("删除规则")
    @allure.title("删除二次确认文案, 取消后数据不变")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_delete_confirm_cancel(self, logged_in_page: Page):
        row = main_rows(logged_in_page).first
        name = row.locator("td").first.inner_text().strip()
        before = total_count(logged_in_page)

        row.get_by_text("删除", exact=True).click()
        pop = logged_in_page.locator(".ant-popover:visible").last
        expect(pop).to_contain_text("确认删除该节假日规则？")
        pop.get_by_role("button", name=re.compile(r"^取\s*消$")).click()
        logged_in_page.wait_for_timeout(800)

        assert find_rule_row(logged_in_page, name) is not None, "取消删除后规则应保留"
        assert total_count(logged_in_page) == before

    # ---------- 六、节日条目 ----------

    @allure.story("节日条目")
    @allure.title("节日信息空表单触发三项必填校验")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_holiday_item_required_validation(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        d.get_by_role("button", name=re.compile(r"新\s*建")).click()
        logged_in_page.wait_for_timeout(1200)
        nd = drawer(logged_in_page)
        expect(drawer_title(logged_in_page)).to_have_text("节日信息")

        nd.get_by_role("button", name=re.compile(r"^确\s*定$")).click()
        logged_in_page.wait_for_timeout(1000)
        errs = form_errors(logged_in_page)
        for msg in ("请输入节日名称", "请选择起止日期", "请选择节日日期"):
            assert msg in errs, f"缺少校验 '{msg}': {errs}"
        expect(drawer(logged_in_page)).to_be_visible()

        close_all_drawers(logged_in_page)

    @allure.story("节日条目")
    @allure.title("节日日期/调休日期选项等于起止区间")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_holiday_date_options_follow_range(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        d.get_by_role("button", name=re.compile(r"新\s*建")).click()
        logged_in_page.wait_for_timeout(1200)
        nd = drawer(logged_in_page)
        nd.locator("#holidayName").fill("AT_日期联动")

        start, end = pick_date_range(logged_in_page, nd, offset=2, span=2)
        d1 = datetime.date.fromisoformat(start)
        d2 = datetime.date.fromisoformat(end)
        expected = [(d1 + datetime.timedelta(days=i)).isoformat()
                    for i in range((d2 - d1).days + 1)]

        with allure.step("节日日期选项等于区间内每一天"):
            opts = holiday_date_options(logged_in_page, nd)
            assert opts == expected, f"节日日期选项 {opts} 与区间 {expected} 不一致"
            close_select_dropdown(logged_in_page)

        with allure.step("调休上班日期选项同样来自区间"):
            nd.locator(".ant-select:has(input#workDates)").first.click()
            logged_in_page.wait_for_timeout(800)
            work_opts = [o.inner_text().strip() for o in
                         logged_in_page.locator(".ant-select-dropdown:visible .ant-select-item-option").all()]
            assert work_opts == expected, f"调休日期选项 {work_opts} 与区间 {expected} 不一致"

        close_all_drawers(logged_in_page)

    @allure.story("节日条目")
    @allure.title("添加马来语后新增名称输入行")
    @allure.severity(allure.severity_level.NORMAL)
    def test_add_extra_language(self, logged_in_page: Page):
        d = open_add_drawer(logged_in_page)
        d.get_by_role("button", name=re.compile(r"新\s*建")).click()
        logged_in_page.wait_for_timeout(1200)
        nd = drawer(logged_in_page)
        before = nd.locator("input[placeholder='请输入']").count()

        nd.get_by_text("添加多种语言", exact=True).click()
        logged_in_page.wait_for_timeout(800)
        menu = logged_in_page.locator(".ant-dropdown:visible .ant-dropdown-menu-item")
        texts = [t.strip() for t in menu.all_inner_texts()]
        for lang in ("中文", "英语", "马来语"):
            assert lang in texts, f"语言菜单缺少 {lang}: {texts}"

        menu.filter(has_text=re.compile(r"^马来语$")).first.click()
        logged_in_page.wait_for_timeout(1000)
        assert nd.locator("input[placeholder='请输入']").count() == before + 1, "未新增马来语名称输入行"
        expect(nd).to_contain_text("马来语")

        close_all_drawers(logged_in_page)

    # ---------- 七、完整生命周期 ----------

    @allure.story("新增规则")
    @allure.title("创建规则后列表可见, 删除后移除")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_create_rule_lifecycle(self, logged_in_page: Page):
        name = unique_name()
        before = total_count(logged_in_page)
        created = False
        try:
            with allure.step("新增规则并保存"):
                create_rule(logged_in_page, name)
                created = True
                expect(message_toast(logged_in_page).filter(
                    has_text="节假日规则创建成功")).to_be_visible(timeout=6000)

            with allure.step("列表新增该规则且总数 +1"):
                assert wait_for_rule(logged_in_page, name) is not None, "列表中未出现新建规则"
                assert total_count(logged_in_page) == before + 1

            with allure.step("删除该规则"):
                assert delete_rule(logged_in_page, name)
                assert wait_rule_gone(logged_in_page, name), "删除后规则仍存在"
                assert total_count(logged_in_page) == before
                created = False
        finally:
            if created:
                safe_cleanup(logged_in_page, name)

    @allure.story("节日条目")
    @allure.title("新增节日条目并启停, 状态同步")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_create_rule_with_item_and_toggle(self, logged_in_page: Page):
        name = unique_name()
        item = "AT_节日条目"
        created = False
        try:
            with allure.step("创建规则并添加一条节日"):
                create_rule(logged_in_page, name, item_name=item)
                created = True
                assert wait_for_rule(logged_in_page, name) is not None, "列表中未出现新建规则"

            with allure.step("编辑抽屉回显节日条目"):
                d = open_rule_edit(logged_in_page, name)
                rows = item_rows(logged_in_page)
                expect(rows.first).to_be_visible(timeout=10000)
                expect(rows.first).to_contain_text(item)
                expect(rows.first).to_contain_text("已启用")

            with allure.step("停用条目后状态变为已停用"):
                rows.first.get_by_text("停用", exact=True).click()
                expect(message_toast(logged_in_page).filter(
                    has_text="节日停用成功")).to_be_visible(timeout=8000)
                expect(rows.first).to_contain_text("已停用", timeout=10000)
                expect(rows.first.get_by_text("启用", exact=True)).to_be_visible()

            with allure.step("启用条目后状态恢复已启用"):
                rows.first.get_by_text("启用", exact=True).click()
                expect(message_toast(logged_in_page).filter(
                    has_text="节日启用成功")).to_be_visible(timeout=8000)
                expect(rows.first).to_contain_text("已启用", timeout=10000)

            close_all_drawers(logged_in_page)

            with allure.step("删除测试规则"):
                assert delete_rule(logged_in_page, name)
                created = False
        finally:
            if created:
                safe_cleanup(logged_in_page, name)

    @allure.story("编辑规则")
    @allure.title("修改规则名称成功并同步列表")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_edit_rule_name(self, logged_in_page: Page):
        old = unique_name()
        new = old + "_改"
        created = False
        try:
            create_rule(logged_in_page, old)
            created = True
            assert wait_for_rule(logged_in_page, old) is not None, "列表中未出现新建规则"

            d = open_rule_edit(logged_in_page, old)
            d.locator("#ruleName").fill(new)
            d.get_by_role("button", name=re.compile(r"^确\s*定$")).click()
            expect(message_toast(logged_in_page).filter(
                has_text="节假日规则更新成功")).to_be_visible(timeout=12000)

            assert wait_for_rule(logged_in_page, new) is not None, "列表未同步新规则名称"
            assert wait_rule_gone(logged_in_page, old), "旧规则名称仍存在"

            assert delete_rule(logged_in_page, new)
            created = False
        finally:
            if created:
                safe_cleanup(logged_in_page, old, new)


@allure.feature("值班管理-节假日管理")
class TestJieJiaRiNotAutomated:
    """依赖特殊数据或双会话的场景, 保留占位便于评审与手工执行"""

    @allure.title("超过 10 条规则翻页")
    @pytest.mark.skip(reason="需构造 11 条以上规则, 共享环境易污染, 手工执行 TC-JJR-006")
    def test_pagination_multi_page(self):
        pass

    @allure.title("国家/地区代码格式校验")
    @pytest.mark.skip(reason="需求未定义代码格式与长度, 待产品确认后补充 TC-JJR-018")
    def test_country_code_format(self):
        pass

    @allure.title("规则名称重复")
    @pytest.mark.skip(reason="需求未定义是否允许重名, 手工执行 TC-JJR-019")
    def test_duplicate_rule_name(self):
        pass

    @allure.title("删除含节日条目的规则")
    @pytest.mark.skip(reason="涉及级联删除策略, 手工执行 TC-JJR-037")
    def test_delete_rule_with_items(self):
        pass

    @allure.title("无权限账号访问")
    @pytest.mark.skip(reason="需普通员工账号, 手工执行 TC-JJR-063")
    def test_permission(self):
        pass

    @allure.title("并发编辑同一规则")
    @pytest.mark.skip(reason="需双会话与时序控制, 手工执行 TC-JJR-066")
    def test_concurrent_edit(self):
        pass
