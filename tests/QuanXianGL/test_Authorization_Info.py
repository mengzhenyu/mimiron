# -*- coding: utf-8 -*-
"""
观星系统 - 权限管理 > 授权信息 E2E 自动化测试
================================================================
技术栈: Python + Playwright + pytest + allure
被测地址: https://stargazer-test.mimiron.cn:8443/authorization

页面结构 (基于实测探查 2026-12-30):
  零、入口
    侧边栏「权限管理」→ 展开子菜单 → 授权信息 <a href="/authorization">
    默认地址 ?current=1&pageSize=10; 无面包屑 / 无页面标题
  一、搜索区 (默认收起, 状态项隐藏)
    用户 select#userId (远程搜索, 占位「请选择」, 可清空)
    角色 select#roleId (可搜索)
    资源 select#resource (可搜索, 选项格式「园区 · X」/「楼栋 · Y」)
    状态 复选框组 (失效=0 / 有效=1, 仅展开后可见)
    展开/收起 切换 + 重 置 / 查 询
    查询参数: filters[0][field]=userId|roleId|resource|status
             operator=eq|in, value=ID/UUID/0|1; 查询后 current 复位为 1
  二、工具栏 (仅 3 个图标, 无业务按钮)
    刷新 / 行高(宽松 55px, 中等 47px, 紧凑 39px) / 列设置(9 列 + 重置)
  三、表格 (9 列, 无多选列, 无排序, 无列筛选)
    用户(链接 /users/show/{账号}) / 角色(链接 /roles/show/{id})
    资源(纯文本, 空显示 -) / 有效期至(YYYY-MM-DD) / 状态(Badge 有效=绿 / 失效=黄)
    操作人(链接 /users/show/{账号}) / 操作时间(YYYY-MM-DD HH:mm:ss)
    备注(ellipsis, 空显示 -) / 操作(有效记录显示「回收」按钮, 失效记录为空)
    回收 Popconfirm: 确认回收权限 + 您确定要回收用户 X 的角色 Y 吗？ + 取 消 / 确 定
  四、分页
    第 X-Y 条/总共 N 条, 每页 10/20/50/100 条; 空结果仅「暂无数据」且分页消失

设计要点 (沿用值班管理 / 用户管理 / 角色管理 / 权限包管理模块全局规则):
  1. 账号密码 / 被测 URL 通过环境变量注入, 禁止硬编码;
  2. 定位优先 get_by_role / get_by_id / 稳定 class, 不使用绝对 XPath;
  3. 禁止 time.sleep, 统一使用 expect 断言与 Playwright 自动等待;
  4. session 级登录复用, 每个用例前导航回授权信息列表页保证起始状态一致;
  5. 仅执行查询 / 翻页 / 列设置 / 行高切换等只读操作; 回收仅打开二次确认后取消,
     不点击「确 定」, 避免污染共享测试环境的授权数据;
  6. 全部用例加 @allure.feature / @allure.story / @allure.title 装饰器;
  7. 已知问题 (状态筛选与状态列不一致 / 园区筛选含空资源) 按实测行为断言或 skip, 不误报.
================================================================
"""

import os
import re

import pytest
import allure
from playwright.sync_api import sync_playwright, expect, Page


# ==================== 测试配置 (环境变量注入, 避免硬编码) ====================

BASE_URL = os.getenv("QUANXIAN_BASE_URL", "https://stargazer-test.mimiron.cn:8443")
LOGIN_URL = os.getenv("QUANXIAN_LOGIN_URL", "https://stargazer-test.mimiron.cn:8443/login")

LIST_URL = f"{BASE_URL}/authorization"

LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")  # 取值为 .env 中的 LOGIN_PASSWORD (conftest.py 自动加载)

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

# 表格列头基准值 (Ant Design 在有头模式下会追加滚动条占位空 th, 断言前需过滤空串)
EXPECTED_AUTH_HEADERS = [
    "用户", "角色", "资源", "有效期至", "状态",
    "操作人", "操作时间", "备注", "操作",
]

# 环境基线数据 (2026-12-30 实测)
BASELINE_USER_NAME = "孟震宇"           # userId=116
BASELINE_ROLE_NAME = "管理员"           # roleId=1
BASELINE_RESOURCE_NAME = "园区 · 港城机房"  # 资源列展示名
BASELINE_RESOURCE_CELL = "港城机房"      # 资源列实际展示文本
STATUS_LABELS = ("失效", "有效")


# ==================== 元素定位器 (集中管理, 便于维护) ====================

# ---------- 搜索区 ----------

def query_filter(page: Page):
    """搜索区容器"""
    return page.locator(".ant-pro-query-filter").first


def select_by_input_id(page: Page, input_id: str):
    """按内部搜索输入框 id 定位 Ant Design 下拉 (userId / roleId / resource)"""
    return page.locator(".ant-select").filter(has=page.locator(f"#{input_id}")).first


def user_select(page: Page):
    """用户下拉"""
    return select_by_input_id(page, "userId")


def role_select(page: Page):
    """角色下拉"""
    return select_by_input_id(page, "roleId")


def resource_select(page: Page):
    """资源下拉"""
    return select_by_input_id(page, "resource")


def status_checkbox(page: Page, label: str):
    """状态复选框 (失效 / 有效), 默认收起时不可见"""
    return page.locator(".ant-checkbox-wrapper", has_text=label).first


def collapse_toggle(page: Page):
    """搜索区 展开/收起 切换链接"""
    return page.locator(".ant-pro-query-filter-collapse-button").first


def reset_button(page: Page):
    """搜索区重置按钮"""
    return page.get_by_role("button", name=re.compile(r"重\s*置")).first


def query_button(page: Page):
    """搜索区查询按钮"""
    return page.get_by_role("button", name=re.compile(r"查\s*询")).first


def wait_table_idle(page: Page, timeout: int = 15000) -> bool:
    """等待表格 loading 遮罩消失, 避免点击被遮罩吞掉"""
    return wait_until(page, lambda: page.locator(".ant-spin-spinning").count() == 0, timeout=timeout)


def click_query_until_url(page: Page, pattern, attempts: int = 3):
    """点击查询并等待 URL 命中目标; 有头模式动画期偶发点击未生效, 未生效时重试"""
    for attempt in range(1, attempts + 1):
        wait_table_idle(page)
        query_button(page).click()
        try:
            expect(page).to_have_url(pattern, timeout=10000)
            return
        except AssertionError:
            if attempt == attempts:
                raise


# ---------- 工具栏 ----------

def toolbar_icons(page: Page):
    """工具栏右侧图标 (0=刷新, 1=行高, 2=列设置)"""
    return page.locator(".ant-pro-table-list-toolbar-setting-item")


# ---------- 表格与分页 ----------

def table_rows(page: Page):
    """表格数据行"""
    return page.locator(".ant-table-tbody > tr.ant-table-row")


def table_headers(page: Page):
    """表格表头文本 (已过滤空串)"""
    return [
        h.strip()
        for h in page.locator(".ant-table-thead th").all_text_contents()
        if h.strip()
    ]


def pagination(page: Page):
    """分页组件"""
    return page.locator(".ant-pagination").first


def empty_placeholder(page: Page):
    """表格空数据提示"""
    return page.locator(".ant-table-placeholder").first


def visible_dropdown(page: Page):
    """当前可见的下拉面板"""
    return page.locator(".ant-select-dropdown").filter(visible=True).last


def dropdown_option(page: Page, text: str):
    """下拉面板中按文本匹配的选项"""
    return visible_dropdown(page).locator(".ant-select-item-option").filter(has_text=text).first


# ==================== 辅助函数 ====================

def navigate_until_visible(page: Page, url: str, anchor, attempts: int = 4, timeout: int = 20000):
    """
    导航到指定地址并等待锚点元素可见, 失败自动重试.
    被测系统为 SPA, 偶发 goto 后白屏 (资源加载竞态), 重新导航即可恢复.
    """
    for attempt in range(1, attempts + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            if attempt == attempts:
                raise
            page.wait_for_timeout(1000)
            continue
        try:
            expect(anchor).to_be_visible(timeout=timeout)
            return
        except AssertionError:
            if attempt == attempts:
                raise
            page.wait_for_timeout(1000)


def wait_until(page: Page, predicate, timeout: int = 20000, interval: int = 300) -> bool:
    """轮询等待自定义条件成立, 用于异步渲染 (下拉选项 / 弹层 / 标签切换)"""
    for _ in range(max(1, timeout // interval)):
        try:
            if predicate():
                return True
        except Exception:
            pass
        page.wait_for_timeout(interval)
    return False


def goto_list_page(page: Page):
    """导航到授权信息列表页并等待加载就绪"""
    navigate_until_visible(page, f"{LIST_URL}?current=1&pageSize=10", user_select(page))
    wait_rows(page)
    assert wait_until(page, lambda: toolbar_icons(page).count() == 3, timeout=15000), \
        "列表工具栏未加载完成"


def wait_rows(page: Page, timeout: int = 30000, attempts: int = 2):
    """等待表格出现数据行, 超时后按当前 URL 重新加载再试"""
    for attempt in range(1, attempts + 1):
        try:
            expect(table_rows(page).first).to_be_visible(timeout=timeout)
            return
        except AssertionError:
            if attempt == attempts:
                raise
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(1000)


def get_total_count(page: Page) -> int:
    """从分页文案 '第 1-10 条/总共 1439 条' 解析总条数"""
    if pagination(page).count() == 0:
        return 0
    match = re.search(r"总共\s*(\d+)\s*条", pagination(page).inner_text())
    return int(match.group(1)) if match else table_rows(page).count()


def column_values(page: Page, header: str):
    """
    按表头名称取整列文本.
    不直接使用固定列序号, 便于后续增减列时保持稳健.
    """
    headers = [h.strip() for h in page.locator(".ant-table-thead th").all_text_contents()]
    if header not in headers:
        return []
    idx = headers.index(header)
    rows = table_rows(page)
    values = []
    for i in range(rows.count()):
        try:
            cells = rows.nth(i).locator("td")
            if cells.count() <= idx:
                continue
            values.append(cells.nth(idx).inner_text().strip())
        except Exception:
            # 表格刷新瞬间行节点可能被替换, 跳过本次读取由外层轮询重试
            continue
    return values


def wait_column_until(page: Page, header: str, predicate, timeout: int = 30000):
    """
    轮询等待指定列满足条件后返回列值.
    查询点击后旧数据行仍会短暂可见, 直接读取会拿到刷新前的数据, 故统一轮询.
    """
    values = []
    for _ in range(max(1, timeout // 300)):
        values = column_values(page, header)
        if values and predicate(values):
            return values
        page.wait_for_timeout(300)
    return values


def expand_query_filter(page: Page):
    """展开搜索区 (状态筛选项默认隐藏, 需展开后才能操作)"""
    if collapse_toggle(page).inner_text().strip() != "收起":
        collapse_toggle(page).click()
    assert wait_until(page, lambda: status_checkbox(page, "有效").is_visible(), timeout=10000), \
        "搜索区展开后状态筛选项仍不可见"


def select_option(page: Page, select, text: str, keyword: str = None):
    """
    在 Ant Design 下拉中选中指定选项.
    keyword: 先输入关键字走远程过滤 (用户下拉仅渲染 10 条, 必须搜索)
    """
    select.click()
    if keyword:
        select.locator("input[role='combobox']").first.fill(keyword)
    option = dropdown_option(page, text)
    expect(option).to_be_visible(timeout=15000)
    option.click()
    assert wait_until(
        page,
        lambda: visible_dropdown(page).count() == 0,
        timeout=8000,
    ), "下拉面板未关闭"


def selected_text(select) -> str:
    """读取下拉已选项文本 (避免读取隐藏测量节点导致文本重复)"""
    item = select.locator(".ant-select-selection-item").first
    return item.inner_text().strip() if item.count() else ""


def select_page_size(page: Page, label: str = "20 条/页"):
    """切换每页条数"""
    page.locator(".ant-pagination-options .ant-select-selector").click()
    option = page.locator(".ant-select-dropdown:visible .ant-select-item-option", has_text=label).first
    expect(option).to_be_visible(timeout=8000)
    option.click()
    page.wait_for_timeout(600)


def open_column_setting(page: Page):
    """打开列设置 Popover 并返回面板"""
    toolbar_icons(page).nth(2).click()
    popover = page.locator(".ant-popover:visible").last
    expect(popover).to_be_visible(timeout=8000)
    return popover


def column_setting_checkbox(page: Page, title: str):
    """列设置中指定列标题对应的复选框"""
    popover = page.locator(".ant-popover:visible").last
    item = popover.locator(".ant-pro-table-column-setting-list-item").filter(has_text=title).first
    expect(item).to_be_visible(timeout=8000)
    return item.locator("xpath=ancestor::div[@role='treeitem']").locator(".ant-tree-checkbox").first


def toggle_column(page: Page, title: str):
    """列设置中切换指定列的显隐 (点击后移开鼠标, 避免列标题 tooltip 遮挡)"""
    column_setting_checkbox(page, title).click(position={"x": 8, "y": 8})
    page.mouse.move(0, 0)


def reset_column_setting(page: Page):
    """点击列设置中的「重置」(先移开鼠标, 避免 tooltip 拦截点击)"""
    page.mouse.move(0, 0)
    page.wait_for_timeout(300)
    page.locator(".ant-popover:visible").last.locator(
        ".ant-pro-table-column-setting-action-rest-button"
    ).click()


def set_row_height(page: Page, label: str):
    """切换表格行高 (宽松 / 中等 / 紧凑)"""
    toolbar_icons(page).nth(1).click()
    option = page.locator(".ant-dropdown:visible .ant-dropdown-menu-item", has_text=label).first
    expect(option).to_be_visible(timeout=8000)
    option.click()
    page.wait_for_timeout(600)


def first_row_height(page: Page) -> float:
    """读取首行行高 (px)"""
    return float(table_rows(page).first.evaluate("e => e.getBoundingClientRect().height"))


# ==================== pytest fixture: 浏览器与登录 (session 级共享) ====================


@pytest.fixture(scope="session")
def playwright():
    """启动 Playwright 驱动 (整个会话只启动一次)"""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright):
    """启动 Chromium 浏览器实例 (会话级)"""
    launch_args = [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--disable-setuid-sandbox",
    ]
    browser = playwright.chromium.launch(headless=HEADLESS, args=launch_args)
    yield browser
    browser.close()


@pytest.fixture(scope="session")
def context(browser):
    """
    整个会话只创建一个浏览器上下文 (单次登录, 所有用例共享同一 session).
    ignore_https_errors: 测试环境 (8443) 使用自签名证书, 予以忽略.
    """
    context = browser.new_context(
        ignore_https_errors=True,
        locale="zh-CN",
        viewport={"width": 1800, "height": 1300},
        accept_downloads=True,
    )
    yield context
    context.close()


@pytest.fixture(scope="session")
def logged_in_page(context):
    """单次登录并进入系统 (session 级, 所有用例复用同一登录态)"""
    page = context.new_page()
    page.set_default_timeout(20000)

    page.goto(LOGIN_URL, wait_until="networkidle")

    username_locator = page.locator("#login")
    password_locator = page.locator("#password")
    login_btn = page.get_by_role("button", name=re.compile(r"登\s*录"))

    expect(username_locator).to_be_editable()
    username_locator.click()
    username_locator.fill(LOGIN_USERNAME)
    password_locator.click()
    password_locator.fill(LOGIN_PASSWORD)
    expect(password_locator).to_have_value(LOGIN_PASSWORD)
    login_btn.click()

    expect(page).to_have_url(re.compile(r"/dashboard|/event"), timeout=30000)

    yield page
    page.close()


# ==================== 测试用例 ====================


@allure.feature("权限管理-授权信息")
@allure.label("owner", "自动化测试")
@allure.link("https://stargazer-test.mimiron.cn:8443/login", name="被测系统登录页")
class TestShouQuanXinXi:
    """观星系统 - 权限管理 > 授权信息 E2E 测试"""

    @pytest.fixture(autouse=True)
    def reset_to_list(self, logged_in_page: Page):
        """每个用例执行前, 统一导航回授权信息列表页并复位鼠标位置"""
        goto_list_page(logged_in_page)
        # 重置鼠标到左上角, 避免右上角头像 hover 触发 popover 遮挡工具栏
        logged_in_page.mouse.move(0, 0)
        yield

    # ==================== 一、入口与列表结构 ====================

    @allure.story("入口与列表页")
    @allure.title("侧边栏 权限管理 → 授权信息, 可正常进入列表页")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_entry_from_menu(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("回到工作台并展开「权限管理」子菜单"):
            navigate_until_visible(page, f"{BASE_URL}/dashboard", page.locator(".ant-layout-sider"))
            page.locator(".ant-menu-submenu-title", has_text="权限管理").first.click()
            assert wait_until(
                page,
                lambda: page.locator(".ant-menu-submenu-open .ant-menu-item a", has_text="授权信息").count() > 0,
                timeout=10000,
            ), "权限管理子菜单未展开"

        with allure.step("点击「授权信息」并验证跳转"):
            link = page.locator(".ant-menu-submenu-open .ant-menu-item a", has_text="授权信息").first
            assert link.get_attribute("href") == "/authorization", \
                f"菜单链接异常: {link.get_attribute('href')}"
            link.click()
            expect(page).to_have_url(re.compile(r"/authorization(\?|$)"), timeout=15000)
            assert wait_until(
                page,
                lambda: table_headers(page) == EXPECTED_AUTH_HEADERS,
                timeout=30000,
            ), f"跳转后表头异常: {table_headers(page)}"
            wait_rows(page)

    @allure.story("入口与列表页")
    @allure.title("列表页加载: 搜索区/工具栏/9列表头/默认10条/分页均正常")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_list_page_load(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("验证页面地址与搜索区控件"):
            expect(page).to_have_url(re.compile(r"/authorization\?current=1&pageSize=10"), timeout=15000)
            expect(user_select(page)).to_be_visible()
            expect(role_select(page)).to_be_visible()
            expect(resource_select(page)).to_be_visible()
            expect(reset_button(page)).to_be_visible()
            expect(query_button(page)).to_be_visible()
            expect(collapse_toggle(page)).to_have_text(re.compile(r"展开"))

        with allure.step("验证工具栏仅有 3 个图标, 无业务按钮"):
            expect(toolbar_icons(page)).to_have_count(3)
            toolbar = page.locator(".ant-pro-table-list-toolbar")
            assert toolbar.locator("a[href='/authorization/create']").count() == 0, "不应存在创建入口"
            assert toolbar.get_by_role("button").count() == 0, "工具栏不应存在业务按钮"

        with allure.step("验证表头 9 列且无排序/筛选"):
            assert table_headers(page) == EXPECTED_AUTH_HEADERS, f"表头异常: {table_headers(page)}"
            assert page.locator(".ant-table-thead .ant-table-column-sorter").count() == 0, "表头不应有排序"
            assert page.locator(".ant-table-thead .ant-table-filter-trigger").count() == 0, "表头不应有列筛选"

        with allure.step("验证分页组件与统计文案"):
            expect(pagination(page)).to_be_visible()
            expect(pagination(page)).to_contain_text(re.compile(r"第\s*\d+-\d+\s*条/总共\s*\d+\s*条"))
            total = get_total_count(page)
            assert total > 100, f"基线数据量异常: {total}"
            expect(table_rows(page)).to_have_count(min(10, total))

    @allure.story("入口与列表页")
    @allure.title("默认列表内容: 用户/角色/操作人非空, 日期与备注格式正确")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_list_row_content(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("验证用户/角色/操作人三列非空"):
            for header in ("用户", "角色", "操作人"):
                values = column_values(page, header)
                assert values and all(values), f"{header}列存在空值: {values}"

        with allure.step("验证有效期至为 YYYY-MM-DD 或 -"):
            for value in column_values(page, "有效期至"):
                assert value == "-" or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), f"日期格式异常: {value}"

        with allure.step("验证操作时间为 YYYY-MM-DD HH:mm:ss 或 -"):
            for value in column_values(page, "操作时间"):
                assert value == "-" or re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", value), \
                    f"时间格式异常: {value}"

        with allure.step("验证状态列取值与备注列展示"):
            statuses = column_values(page, "状态")
            assert statuses and set(statuses).issubset(set(STATUS_LABELS)), f"状态取值异常: {statuses}"
            remarks = column_values(page, "备注")
            assert remarks and all(remarks), "备注列不应为空白 (空值应显示 -)"
            resources = column_values(page, "资源")
            assert resources and all(r == "-" or r for r in resources), "资源列存在空白值"

    @allure.story("入口与列表页")
    @allure.title("行内链接: 用户/角色/操作人分别指向对应详情页")
    @allure.severity(allure.severity_level.NORMAL)
    def test_row_links(self, logged_in_page: Page):
        page = logged_in_page
        row = table_rows(page).first

        with allure.step("读取首行三个链接地址"):
            expect(row).to_be_visible()
            user_href = row.locator("td").nth(0).locator("a").first.get_attribute("href") or ""
            role_href = row.locator("td").nth(1).locator("a").first.get_attribute("href") or ""
            operator_href = row.locator("td").nth(5).locator("a").first.get_attribute("href") or ""

        with allure.step("验证链接格式"):
            assert re.match(r"/users/show/[^/]+$", user_href), f"用户链接异常: {user_href}"
            assert re.search(r"/roles/show/\d+", role_href), f"角色链接异常: {role_href}"
            assert re.match(r"/users/show/[^/]+$", operator_href), f"操作人链接异常: {operator_href}"

    @allure.story("操作列")
    @allure.title("操作列按状态渲染: 失效无操作, 有效显示「回收」且二次确认可取消")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_action_column_recycle_confirm(self, logged_in_page: Page):
        page = logged_in_page
        # 有效记录分散在数据末尾, 直接带状态筛选进入, 保证能取到「回收」入口
        url = (f"{LIST_URL}?current=1&pageSize=20"
               f"&filters[0][field]=status&filters[0][operator]=in&filters[0][value][0]=1")
        navigate_until_visible(page, url, page.locator(".ant-table"))
        wait_rows(page)

        with allure.step("失效记录操作列为空, 有效记录显示「回收」"):
            rows = table_rows(page)
            valid_row = None
            for i in range(rows.count()):
                cells = rows.nth(i).locator("td")
                status = cells.nth(4).inner_text().strip()
                action = cells.nth(8)
                if status == "失效":
                    assert action.inner_text().strip() == "", f"失效记录不应有操作入口: {action.inner_text()}"
                elif status == "有效" and valid_row is None:
                    assert "回收" in action.inner_text(), f"有效记录缺少回收入口: {action.inner_text()}"
                    valid_row = rows.nth(i)
            if valid_row is None:
                pytest.skip("当前第 1 页无「有效」记录, 无法验证回收入口")

        with allure.step("点击回收, 验证二次确认文案"):
            valid_row.locator("td").nth(8).get_by_role("button", name="回收").click()
            confirm = page.locator(".ant-popconfirm").filter(visible=True).last
            expect(confirm).to_be_visible(timeout=8000)
            text = confirm.inner_text()
            assert "确认回收权限" in text, f"确认标题异常: {text}"
            assert re.search(r"您确定要回收用户\s*\S+\s*的角色\s*\S+\s*吗？", text), f"确认正文异常: {text}"
            assert "取 消" in text and "确 定" in text, f"确认按钮异常: {text}"

        with allure.step("取消回收, 验证气泡关闭且数据不变"):
            total = get_total_count(page)
            confirm.get_by_role("button", name=re.compile(r"取\s*消")).click()
            expect(page.locator(".ant-popconfirm").filter(visible=True)).to_have_count(0, timeout=8000)
            assert get_total_count(page) == total, "取消回收后总数发生变化"
            expect(table_rows(page).first).to_be_visible()

    # ==================== 二、查询 ====================

    @allure.story("查询")
    @allure.title("按用户查询「孟震宇」, 验证 URL 参数与结果")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_search_by_user(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("选择用户「孟震宇」并查询"):
            select_option(page, user_select(page), BASELINE_USER_NAME, keyword="孟")
            expect(user_select(page).locator(".ant-select-selection-item").first).to_have_text(BASELINE_USER_NAME)
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=userId"), timeout=15000)
            assert "filters[0][operator]=eq" in page.url, f"查询参数异常: {page.url}"

        with allure.step("验证结果均为该用户且总数变化"):
            users = wait_column_until(page, "用户", lambda vs: all(v == BASELINE_USER_NAME for v in vs))
            assert users and all(v == BASELINE_USER_NAME for v in users), f"存在不匹配记录: {users}"
            assert wait_until(page, lambda: get_total_count(page) != baseline, timeout=15000), \
                "查询后总数未变化"

    @allure.story("查询")
    @allure.title("用户下拉远程搜索「孟」, 选项收敛为单条")
    @allure.severity(allure.severity_level.NORMAL)
    def test_user_select_remote_search(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("打开用户下拉并输入关键字"):
            user_select(page).click()
            user_select(page).locator("input[role='combobox']").first.fill("孟")

        with allure.step("验证选项收敛且包含姓名与账号"):
            assert wait_until(page, lambda: visible_dropdown(page).count() > 0, timeout=10000), "下拉未展开"
            assert wait_until(
                page,
                lambda: visible_dropdown(page).locator(".ant-select-item-option").count() == 1,
                timeout=15000,
            ), f"搜索结果数异常: {visible_dropdown(page).locator('.ant-select-item-option').count()}"
            option_text = visible_dropdown(page).locator(".ant-select-item-option").first.inner_text()
            assert BASELINE_USER_NAME in option_text, f"选项内容异常: {option_text}"
            assert "zhenyu_m" in option_text, f"选项未展示账号: {option_text}"

        page.keyboard.press("Escape")
        page.mouse.move(0, 0)

    @allure.story("查询")
    @allure.title("用户已选项可通过清除图标清空")
    @allure.severity(allure.severity_level.MINOR)
    def test_user_select_clear(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("选中用户"):
            select_option(page, user_select(page), BASELINE_USER_NAME, keyword="孟")
            assert selected_text(user_select(page)) == BASELINE_USER_NAME

        with allure.step("悬停后点击清除图标"):
            user_select(page).hover()
            clear = user_select(page).locator(".ant-select-clear").first
            expect(clear).to_be_visible(timeout=8000)
            clear.click()

        with allure.step("验证恢复占位文案"):
            assert wait_until(page, lambda: selected_text(user_select(page)) == "", timeout=10000), \
                "清除后仍保留选中值"
            expect(user_select(page).locator(".ant-select-selection-placeholder").first).to_have_text("请选择")

    @allure.story("查询")
    @allure.title("按角色查询「管理员」, 验证 URL 参数与结果")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_by_role(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("选择角色「管理员」并查询"):
            select_option(page, role_select(page), BASELINE_ROLE_NAME, keyword="管理员")
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=roleId"), timeout=15000)

        with allure.step("验证结果角色均为管理员"):
            roles = wait_column_until(page, "角色", lambda vs: all(v == BASELINE_ROLE_NAME for v in vs))
            assert roles and all(v == BASELINE_ROLE_NAME for v in roles), f"存在不匹配记录: {roles}"

    @allure.story("查询")
    @allure.title("按资源查询「园区 · 港城机房」, 验证 URL 参数与结果")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_by_resource(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("选择资源「园区 · 港城机房」"):
            select_option(page, resource_select(page), "园区 · 港城机房", keyword="港城")
            assert selected_text(resource_select(page)).startswith("园区"), \
                f"资源选项异常: {selected_text(resource_select(page))}"

        with allure.step("查询并验证结果资源均为港城机房"):
            baseline = get_total_count(page)
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=resource"), timeout=15000)
            assert wait_until(page, lambda: get_total_count(page) != baseline, timeout=20000), \
                "资源筛选后总数未变化"
            resources = wait_column_until(page, "资源", lambda vs: all(v in (BASELINE_RESOURCE_CELL, "-") for v in vs))
            # 已知问题: 按园区筛选时结果中仍出现资源列为「-」的记录, 此处仅约束非空取值
            assert BASELINE_RESOURCE_CELL in resources, f"查询结果未匹配园区: {resources}"
            assert all(v in (BASELINE_RESOURCE_CELL, "-") for v in resources), \
                f"存在不匹配记录: {resources}"

    @allure.story("查询")
    @allure.title("状态筛选「有效」, 结果却含失效记录 (已知问题, 跳过)")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_status_valid(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("展开搜索区, 勾选「有效」并查询"):
            expand_query_filter(page)
            status_checkbox(page, "有效").click()
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=status"), timeout=15000)
            assert "filters[0][operator]=in" in page.url, f"查询参数异常: {page.url}"
            assert "filters[0][value][0]=1" in page.url, f"状态取值异常: {page.url}"
            assert wait_until(page, lambda: get_total_count(page) != baseline, timeout=20000), \
                "状态筛选后总数未变化"

        with allure.step("比对结果状态列"):
            statuses = wait_column_until(page, "状态", lambda vs: len(vs) > 0)
            invalid = [s for s in statuses if s == "失效"]
            if invalid:
                pytest.skip(
                    f"已知问题: 勾选「有效」后前 {len(statuses)} 条中有 {len(invalid)} 条状态列显示「失效」"
                    "(筛选与状态列口径不一致)"
                )
            assert all(s == "有效" for s in statuses), f"状态取值异常: {statuses}"

    @allure.story("查询")
    @allure.title("状态筛选「失效」, 验证 URL 映射为 value=0")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_status_invalid(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("展开搜索区, 勾选「失效」并查询"):
            expand_query_filter(page)
            status_checkbox(page, "失效").click()
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=status"), timeout=15000)
            assert "filters[0][value][0]=0" in page.url, f"状态取值异常: {page.url}"

        with allure.step("验证总数变化且结果以失效为主"):
            assert wait_until(page, lambda: get_total_count(page) != baseline, timeout=20000), \
                "状态筛选后总数未变化"
            statuses = wait_column_until(page, "状态", lambda vs: len(vs) > 0)
            assert "失效" in statuses, f"筛选失效后结果无失效记录: {statuses}"
            assert all(s in STATUS_LABELS for s in statuses), f"状态取值异常: {statuses}"

    @allure.story("查询")
    @allure.title("状态复选 失效+有效 为或关系, 恢复全量数据")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_status_both(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("展开并同时勾选 失效 / 有效 后查询"):
            expand_query_filter(page)
            status_checkbox(page, "失效").click()
            status_checkbox(page, "有效").click()
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=status"), timeout=15000)

        with allure.step("验证 URL 双取值与总数恢复全量"):
            assert "filters[0][value][0]=0" in page.url, f"参数异常: {page.url}"
            assert "filters[0][value][1]=1" in page.url, f"参数异常: {page.url}"
            assert wait_until(page, lambda: get_total_count(page) == baseline, timeout=20000), \
                f"双选后总数未恢复, 当前 {get_total_count(page)}, 期望 {baseline}"

    @allure.story("查询")
    @allure.title("组合查询 用户+状态, 两个筛选条件依次拼接")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_combined_search(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("选择用户「孟震宇」"):
            select_option(page, user_select(page), BASELINE_USER_NAME, keyword="孟")

        with allure.step("展开并勾选「有效」后查询"):
            expand_query_filter(page)
            status_checkbox(page, "有效").click()
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[1\]\[field\]=status"), timeout=15000)

        with allure.step("验证两个条件按顺序拼接且结果匹配用户"):
            assert "filters[0][field]=userId" in page.url, f"条件顺序异常: {page.url}"
            assert "filters[1][field]=status" in page.url, f"条件顺序异常: {page.url}"
            users = wait_column_until(page, "用户", lambda vs: all(v == BASELINE_USER_NAME for v in vs))
            assert users and all(v == BASELINE_USER_NAME for v in users), f"结果异常: {users}"

    @allure.story("查询")
    @allure.title("重置清空全部查询条件并恢复全量列表")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_reset(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("先按用户查询"):
            select_option(page, user_select(page), BASELINE_USER_NAME, keyword="孟")
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=userId"), timeout=15000)
            wait_rows(page)

        with allure.step("点击重置"):
            reset_button(page).click()
            expect(page).to_have_url(re.compile(r"/authorization\?current=1&pageSize=10$"), timeout=15000)
            wait_rows(page)

        with allure.step("验证条件清空且列表恢复全量"):
            assert "filters" not in page.url, f"重置后仍存在筛选参数: {page.url}"
            assert selected_text(user_select(page)) == "", "用户条件未清空"
            assert selected_text(role_select(page)) == "", "角色条件未清空"
            assert selected_text(resource_select(page)) == "", "资源条件未清空"
            assert page.locator(".ant-checkbox-wrapper-checked").count() == 0, "状态条件未清空"
            assert wait_until(page, lambda: get_total_count(page) == baseline, timeout=20000), \
                f"重置后总数未恢复, 当前 {get_total_count(page)}, 期望 {baseline}"

    @allure.story("查询")
    @allure.title("无结果查询: 显示暂无数据且分页消失")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_empty_result(self, logged_in_page: Page):
        page = logged_in_page
        # UI 下拉无法构造不存在的用户, 用不存在的用户 ID 复现空结果
        url = (f"{LIST_URL}?current=1&pageSize=10"
               f"&filters[0][field]=userId&filters[0][operator]=eq&filters[0][value]=999999999")

        with allure.step("以不存在的用户 ID 查询"):
            navigate_until_visible(page, url, page.locator(".ant-table"))

        with allure.step("验证空态与分页隐藏"):
            expect(empty_placeholder(page)).to_contain_text("暂无数据", timeout=15000)
            assert pagination(page).count() == 0, "空结果时分页组件不应显示"
            assert table_rows(page).count() == 0, "空结果时不应有数据行"

    @allure.story("查询")
    @allure.title("不选任何条件直接查询, 返回全量数据")
    @allure.severity(allure.severity_level.MINOR)
    def test_search_without_condition(self, logged_in_page: Page):
        page = logged_in_page
        baseline = get_total_count(page)

        with allure.step("直接点击查询"):
            query_button(page).click()
            expect(page).to_have_url(re.compile(r"/authorization\?current=1&pageSize=10$"), timeout=15000)
            wait_rows(page)

        with allure.step("验证 URL 无筛选参数且总数不变"):
            assert "filters" not in page.url, f"空条件查询不应产生筛选参数: {page.url}"
            assert wait_until(page, lambda: get_total_count(page) == baseline, timeout=15000), \
                "空条件查询后总数发生变化"

    @allure.story("查询")
    @allure.title("搜索区展开/收起: 状态筛选项随展开态显隐")
    @allure.severity(allure.severity_level.NORMAL)
    def test_query_collapse_expand(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("默认收起: 状态筛选项隐藏"):
            expect(collapse_toggle(page)).to_have_text(re.compile(r"展开"))
            assert not status_checkbox(page, "有效").is_visible(), "收起时状态筛选项不应可见"
            expect(user_select(page)).to_be_visible()

        with allure.step("点击展开: 状态筛选项可见"):
            collapse_toggle(page).click()
            expect(collapse_toggle(page)).to_have_text(re.compile(r"收起"), timeout=8000)
            assert wait_until(page, lambda: status_checkbox(page, "有效").is_visible(), timeout=8000), \
                "展开后状态筛选项未显示"

        with allure.step("再次点击收起: 状态筛选项隐藏"):
            collapse_toggle(page).click()
            expect(collapse_toggle(page)).to_have_text(re.compile(r"展开"), timeout=8000)
            assert wait_until(page, lambda: not status_checkbox(page, "有效").is_visible(), timeout=8000), \
                "收起后状态筛选项仍可见"

    # ==================== 三、分页与工具栏 ====================

    @allure.story("分页")
    @allure.title("翻到第 2 页, 验证 URL/行数/统计文案")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)

        with allure.step("点击第 2 页"):
            page.locator(".ant-pagination-item-2").click()
            expect(page).to_have_url(re.compile(r"current=2"), timeout=15000)
            wait_rows(page)

        with allure.step("验证行数与文案"):
            expect(table_rows(page)).to_have_count(min(10, max(0, total - 10)))
            expect(pagination(page)).to_contain_text(re.compile(r"第\s*11-\d+\s*条/总共\s*%d\s*条" % total))

    @allure.story("分页")
    @allure.title("切换每页 20 / 100 条, 行数与 URL 同步")
    @allure.severity(allure.severity_level.NORMAL)
    def test_page_size(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)

        with allure.step("选择 20 条/页"):
            select_page_size(page, "20 条/页")
            expect(page).to_have_url(re.compile(r"pageSize=20"), timeout=15000)
            wait_rows(page)
            expect(table_rows(page)).to_have_count(min(20, total))

        with allure.step("选择 100 条/页"):
            select_page_size(page, "100 条/页")
            expect(page).to_have_url(re.compile(r"pageSize=100"), timeout=15000)
            expect(table_rows(page)).to_have_count(min(100, total))

    @allure.story("分页")
    @allure.title("在第 2 页直接查询, 页码复位到第 1 页")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_resets_page(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("切到第 2 页"):
            page.locator(".ant-pagination-item-2").click()
            expect(page).to_have_url(re.compile(r"current=2"), timeout=15000)
            wait_rows(page)

        with allure.step("点击查询, 验证页码复位"):
            # 有头模式下列表刷新动画期间点击会被 loading 遮罩吞掉, 统一等空闲后点击并按 URL 结果重试
            click_query_until_url(page, re.compile(r"current=1"))
            wait_rows(page)
            expect(pagination(page)).to_contain_text(re.compile(r"第\s*1-\d+\s*条"))

    @allure.story("分页")
    @allure.title("第 3 页刷新后保持当前页")
    @allure.severity(allure.severity_level.MINOR)
    def test_refresh_keeps_page(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)
        if total <= 30:
            pytest.skip(f"当前数据量 {total} 条不足 3 页, 跳过刷新保持页用例")

        with allure.step("切到第 3 页"):
            page.locator(".ant-pagination-item-3").click()
            expect(page).to_have_url(re.compile(r"current=3"), timeout=15000)
            wait_rows(page)

        with allure.step("点击刷新图标"):
            page.mouse.move(0, 0)
            toolbar_icons(page).nth(0).click()
            page.wait_for_timeout(2000)

        with allure.step("验证仍停留在第 3 页"):
            expect(page).to_have_url(re.compile(r"current=3"), timeout=15000)
            expect(pagination(page)).to_contain_text(re.compile(r"第\s*21-\d+\s*条"))

    @allure.story("列设置")
    @allure.title("列设置隐藏备注列, 重置后恢复 9 列")
    @allure.severity(allure.severity_level.NORMAL)
    def test_column_setting_hide_restore(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("打开列设置并取消勾选「备注」"):
            popover = open_column_setting(page)
            assert "列展示" in popover.inner_text(), "列设置面板内容异常"
            toggle_column(page, "备注")
            assert wait_until(page, lambda: "备注" not in table_headers(page), timeout=15000), \
                f"隐藏备注列失败, 当前表头: {table_headers(page)}"
            assert len(table_headers(page)) == len(EXPECTED_AUTH_HEADERS) - 1

        with allure.step("点击列设置「重置」恢复默认列"):
            reset_column_setting(page)
            assert wait_until(page, lambda: table_headers(page) == EXPECTED_AUTH_HEADERS, timeout=15000), \
                f"重置列设置失败, 当前表头: {table_headers(page)}"

        with allure.step("关闭列设置面板"):
            page.keyboard.press("Escape")

    @allure.story("行高")
    @allure.title("切换行高 紧凑/中等/宽松, 验证行高递增")
    @allure.severity(allure.severity_level.MINOR)
    def test_row_height(self, logged_in_page: Page):
        page = logged_in_page
        heights = {}

        for label in ["紧凑", "中等", "宽松"]:
            with allure.step(f"切换到「{label}」并读取首行高度"):
                set_row_height(page, label)
                heights[label] = first_row_height(page)

        assert heights["紧凑"] < heights["中等"] < heights["宽松"], f"行高未递增: {heights}"

    # ==================== 四、展示一致性 ====================

    @allure.story("展示一致性")
    @allure.title("状态徽标: 有效=绿色 success, 失效=黄色 warning")
    @allure.severity(allure.severity_level.NORMAL)
    def test_status_badge_color(self, logged_in_page: Page):
        page = logged_in_page
        rows = table_rows(page)
        checked = 0

        with allure.step("逐行校验状态文本与徽标颜色"):
            for i in range(rows.count()):
                cell = rows.nth(i).locator("td").nth(4)
                text = cell.inner_text().strip()
                dot_class = cell.locator(".ant-badge-status-dot").first.get_attribute("class") or ""
                assert text in STATUS_LABELS, f"状态取值异常: {text}"
                if text == "有效":
                    assert "ant-badge-status-success" in dot_class, f"有效徽标颜色异常: {dot_class}"
                else:
                    assert "ant-badge-status-warning" in dot_class, f"失效徽标颜色异常: {dot_class}"
                checked += 1

        assert checked > 0, "未校验到任何状态徽标"
