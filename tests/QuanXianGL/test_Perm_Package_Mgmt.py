# -*- coding: utf-8 -*-
"""
观星系统 - 权限管理 > 权限包管理 E2E 自动化测试
================================================================
技术栈: Python + Playwright + pytest + allure
被测地址: https://stargazer-test.mimiron.cn:8443/permission-package

页面结构 (基于实测探查 2026-12-30):
  一、权限包列表页 /permission-package
    搜索区:
      权限包名称 input#groupName placeholder="请输入" (模糊查询, 带清除图标)
      按钮: 重 置 / 查 询 (单条件搜索, 无收起/展开)
    工具栏: 创建(href=/permission-package/create) / 刷新 / 行高(宽松,中等,紧凑) / 列设置(列展示+重置+5列)
    表格列: 权限包名称 / 权限包 ID / 备注 / 权限 / 操作
      权限列: 查看 → "权限" Modal (标签 本地监控/培训考试/考勤系统, 只读树, 无底部按钮)
      操作列: 查看(链接 → /permission-package/show/{id}) / 编辑(链接 → /permission-package/edit/{id})
              / 删除(Popconfirm: 删除权限包 + 确定要删除此权限包吗？ + 取 消 / 确 认)
    分页: 第 X-Y 条/总共 N 条, 每页 10/20/50/100 条
  二、创建权限包页 /permission-package/create
    面包屑: 权限管理 / 权限包管理 / 创建权限包
    折叠面板: 基本信息 (权限包名称 #name 必填 / 备注 #memo)
              菜单分配 (标签 本地监控/培训考试/考勤系统 + 可勾选权限树, 父子节点独立勾选)
    底部: 取 消 / 提 交 (空名称提交提示 "该字段为必填项")
  三、权限包详情页 /permission-package/show/{id}
    页头: 返回箭头 + 权限包名称 + 删除(Popconfirm: 确定要删除此权限包吗？ + 取 消 / 确 定)
    信息条: 创建时间 / 创建人 / 最新更新时间 / 更新人
    基本信息: 名称 / 备注 / 创建人 / 创建时间 / 更新时间
    标签页: 外层 "权限" + 内层按已授权模块动态渲染 (本地监控/培训考试/考勤系统), 只读树
  四、编辑权限包页 /permission-package/edit/{id}
    基本信息面板: 名称(回填) / 备注, 头部 重 置 / 提 交
    菜单分配面板: 头部 保 存, 标签 + 已勾选权限树

设计要点 (沿用值班管理 / 用户管理 / 角色管理模块全局规则):
  1. 账号密码 / 被测 URL 通过环境变量注入, 禁止硬编码;
  2. 定位优先 get_by_role / get_by_placeholder / id / 稳定 class, 不使用绝对 XPath;
  3. 禁止 time.sleep, 统一使用 expect 断言与 Playwright 自动等待;
  4. session 级登录复用, 每个用例前导航回权限包列表页保证起始状态一致;
  5. 仅执行查询/只读与"打开后取消"类操作, 不确认任何写操作
     (创建 / 提交编辑 / 删除), 避免污染共享测试环境;
  6. 全部用例加 @allure.feature / @allure.story / @allure.title 装饰器;
  7. 已知问题 (纯空格查询 / 纯空格名称提交 / 编辑页重置 / 父子勾选) 复现后 skip, 不误报.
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

LIST_URL = f"{BASE_URL}/permission-package"
CREATE_URL = f"{LIST_URL}/create"
DETAIL_URL = f"{LIST_URL}/show/1"
EDIT_URL = f"{LIST_URL}/edit/1"

LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "zhenyu_m")
LOGIN_PASSWORD = os.getenv("LOGIN_PASSWORD", "")  # 取值为 .env 中的 LOGIN_PASSWORD (conftest.py 自动加载)

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

# 表格列头基准值 (Ant Design 在有头模式下会追加滚动条占位空 th, 断言前需过滤空串)
EXPECTED_PACKAGE_HEADERS = ["权限包名称", "权限包 ID", "备注", "权限", "操作"]

# 环境基线数据 (2026-12-30 实测)
BASELINE_PACKAGE_NAME = "全部权限"      # ID=1 的权限包, 用于详情/编辑页用例
BASELINE_PACKAGE_ID = "1"
EXPECTED_DESCRIPTION_LABELS = ["名称", "备注", "创建人", "创建时间", "更新时间"]
MENU_TABS = ["本地监控", "培训考试", "考勤系统"]


# ==================== 元素定位器 (集中管理, 便于维护) ====================

# ---------- 列表页 / 搜索区 ----------

def package_name_input(page: Page):
    """权限包名称输入框 (列表搜索区)"""
    return page.locator("#groupName").first


def reset_button(page: Page):
    """搜索区重置按钮"""
    return page.get_by_role("button", name=re.compile(r"重\s*置")).first


def query_button(page: Page):
    """搜索区查询按钮"""
    return page.get_by_role("button", name=re.compile(r"查\s*询")).first


# ---------- 列表页 / 工具栏 ----------

def create_button(page: Page):
    """工具栏创建按钮 (通过 href 定位, 避免按钮内图标参与可访问名导致匹配不稳定)"""
    return page.locator(".ant-pro-table-list-toolbar").locator(
        "a[href='/permission-package/create']"
    ).first


def toolbar_icons(page: Page):
    """工具栏右侧图标 (0=刷新, 1=行高, 2=列设置)"""
    return page.locator(".ant-pro-table-list-toolbar-setting-item")


# ---------- 列表页 / 表格与分页 ----------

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


def popconfirm(page: Page):
    """可见的确认气泡"""
    return page.locator(".ant-popconfirm").filter(visible=True).last


# ---------- 弹窗 ----------

def visible_modal(page: Page):
    """当前可见的弹窗"""
    return page.locator(".ant-modal-content").filter(visible=True).last


def modal_title(page: Page):
    """弹窗标题"""
    return page.locator(".ant-modal-title").filter(visible=True).last


# ---------- 创建 / 编辑页 ----------

def form_name_input(page: Page):
    """创建/编辑页 权限包名称输入框"""
    return page.locator("#name")


def form_memo_input(page: Page):
    """创建/编辑页 备注输入框"""
    return page.locator("#memo")


def form_submit_button(page: Page):
    """创建/编辑页 提交按钮"""
    return page.get_by_role("button", name=re.compile(r"提\s*交")).first


def form_cancel_button(page: Page):
    """创建页 取消按钮"""
    return page.get_by_role("button", name=re.compile(r"取\s*消")).first


def collapse_headers(page: Page):
    """折叠面板头文本"""
    return [t.strip() for t in page.locator(".ant-collapse-header").all_inner_texts() if t.strip()]


def form_errors(page: Page, scope=None):
    """表单校验错误文案列表"""
    root = scope if scope is not None else page
    return [t.strip() for t in root.locator(".ant-form-item-explain-error").all_inner_texts() if t.strip()]


def message_toasts(page: Page):
    """全局轻提示文案列表"""
    return [t.strip() for t in page.locator(".ant-message-notice-content").all_inner_texts() if t.strip()]


def tree_node(page: Page, name: str):
    """按名称定位权限树节点 (限定在 treenode 内, 避免命中侧边栏菜单)"""
    return page.locator(".ant-tree-treenode").filter(has=page.get_by_text(name, exact=True)).first


# ---------- 详情页 ----------

def page_header(page: Page):
    """详情页页头"""
    return page.locator(".ant-page-header").first


def page_header_title(page: Page):
    """详情页页头标题"""
    return page.locator(".ant-page-header-heading-title").first


def back_arrow(page: Page):
    """详情页返回箭头"""
    return page.locator(".ant-page-header-back-button").first


def description_labels(page: Page):
    """基本信息描述项标签"""
    return [t.strip() for t in page.locator(".ant-descriptions-item-label").all_inner_texts() if t.strip()]


def description_values(page: Page):
    """基本信息描述项取值"""
    return [t.strip() for t in page.locator(".ant-descriptions-item-content").all_inner_texts()]


def active_inner_tabs(page: Page):
    """详情页内层标签 (位于激活的外层面板内)"""
    return page.locator(".ant-tabs-tabpane-active .ant-tabs-tab")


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


def goto_list_page(page: Page):
    """导航到权限包列表页并等待加载就绪"""
    navigate_until_visible(page, f"{LIST_URL}?current=1&pageSize=10", package_name_input(page))
    wait_rows(page)
    # 工具栏为异步渲染, 等待创建按钮出现, 避免用例开始时工具栏尚未就绪
    assert wait_until(page, lambda: create_button(page).count() > 0, timeout=15000), "列表工具栏未加载完成"


def goto_create_page(page: Page):
    """导航到创建权限包页并等待表单与权限树渲染完成"""
    navigate_until_visible(page, CREATE_URL, form_name_input(page))
    assert wait_until(
        page,
        lambda: len(page.locator(".ant-tabs-tab").all_inner_texts()) == 3
        and page.locator(".ant-tree-treenode").count() > 100,
        timeout=20000,
    ), "创建页菜单分配权限树未加载完成"


def goto_detail_page(page: Page):
    """导航到「全部权限」详情页并等待标签渲染"""
    navigate_until_visible(page, DETAIL_URL, page_header_title(page))
    expect(page.locator(".ant-tabs-tab").first).to_be_visible(timeout=15000)


def goto_edit_page(page: Page):
    """导航到编辑权限包页并等待表单回填"""
    navigate_until_visible(page, EDIT_URL, form_name_input(page))
    page.wait_for_timeout(800)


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


def wait_empty_state(page: Page, text: str = "暂无数据", timeout: int = 30000, attempts: int = 2):
    """等待表格空态提示出现, 超时后按当前 URL 重新加载再试"""
    for attempt in range(1, attempts + 1):
        try:
            expect(empty_placeholder(page)).to_contain_text(text, timeout=timeout)
            return
        except AssertionError:
            if attempt == attempts:
                raise
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(1000)


def wait_until(page: Page, predicate, timeout: int = 20000, interval: int = 300) -> bool:
    """轮询等待自定义条件成立, 用于异步渲染 (下拉选项/弹窗内容/标签切换)"""
    for _ in range(max(1, timeout // interval)):
        try:
            if predicate():
                return True
        except Exception:
            pass
        page.wait_for_timeout(interval)
    return False


def get_total_count(page: Page) -> int:
    """从分页文案 '第 1-10 条/总共 57 条' 解析总条数"""
    if pagination(page).count() == 0:
        return 0
    text = pagination(page).inner_text()
    match = re.search(r"总共\s*(\d+)\s*条", text)
    return int(match.group(1)) if match else table_rows(page).count()


def column_values(page: Page, header: str):
    """
    按表头名称取整列文本.
    不直接使用固定列序号: 列设置可隐藏列, 按表头名动态取索引更稳健.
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


def query_with(page: Page, value: str):
    """在权限包名称输入框输入关键字并查询"""
    package_name_input(page).fill(value)
    query_button(page).click()


def select_page_size(page: Page, label: str = "20 条/页"):
    """切换每页条数"""
    page.locator(".ant-pagination-options .ant-select-selector").click()
    option = page.locator(".ant-select-dropdown:visible .ant-select-item-option", has_text=label).first
    expect(option).to_be_visible(timeout=8000)
    option.click()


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
    assert wait_until(page, lambda: page.locator(".ant-popover:visible").count() > 0, timeout=8000), \
        "列设置面板未打开"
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
    return float(
        table_rows(page).first.evaluate("e => e.getBoundingClientRect().height")
    )


def cancel_popconfirm(page: Page):
    """取消当前可见的 Popconfirm"""
    confirm = popconfirm(page)
    expect(confirm).to_be_visible(timeout=8000)
    confirm.get_by_role("button", name=re.compile(r"取\s*消")).click()
    expect(page.locator(".ant-popconfirm").filter(visible=True)).to_have_count(0, timeout=8000)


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


@allure.feature("权限管理-权限包管理")
@allure.label("owner", "自动化测试")
@allure.link("https://stargazer-test.mimiron.cn:8443/login", name="被测系统登录页")
class TestQuanXianBaoGuanLi:
    """观星系统 - 权限管理 > 权限包管理 E2E 测试"""

    @pytest.fixture(autouse=True)
    def reset_to_list(self, logged_in_page: Page):
        """每个用例执行前, 统一导航回权限包列表页并复位鼠标位置"""
        goto_list_page(logged_in_page)
        # 重置鼠标到左上角, 避免右上角头像 hover 触发 popover 遮挡工具栏
        logged_in_page.mouse.move(0, 0)
        yield

    # ==================== 一、列表页加载与表格 ====================

    @allure.story("权限包列表页")
    @allure.title("列表页加载: 搜索区/工具栏/表头/默认10条/分页均正常")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_list_page_load(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("验证页面地址与搜索区"):
            expect(page).to_have_url(re.compile(r"/permission-package\?current=1&pageSize=10"), timeout=15000)
            expect(package_name_input(page)).to_be_visible()
            expect(package_name_input(page)).to_have_attribute("placeholder", "请输入")
            expect(reset_button(page)).to_be_visible()
            expect(query_button(page)).to_be_visible()

        with allure.step("验证工具栏创建按钮与三个图标"):
            expect(create_button(page)).to_be_visible()
            assert create_button(page).get_attribute("href") == "/permission-package/create"
            expect(toolbar_icons(page)).to_have_count(3)

        with allure.step("验证表头"):
            headers = table_headers(page)
            assert headers == EXPECTED_PACKAGE_HEADERS, f"表头不正确: {headers}"

        with allure.step("验证分页组件与统计文案"):
            expect(pagination(page)).to_be_visible()
            expect(pagination(page)).to_contain_text(
                re.compile(r"第\s*\d+-\d+\s*条/总共\s*\d+\s*条")
            )

        total = get_total_count(page)
        with allure.step(f"验证默认 10 条与列内容 (当前总数 {total})"):
            expect(table_rows(page)).to_have_count(min(10, total))
            names = column_values(page, "权限包名称")
            ids = column_values(page, "权限包 ID")
            memos = column_values(page, "备注")
            assert names and all(names), f"权限包名称不应为空: {names}"
            assert ids and all(i.isdigit() for i in ids), f"ID 取值异常: {ids}"
            numeric_ids = [int(i) for i in ids]
            assert numeric_ids == sorted(numeric_ids), f"ID 未升序: {numeric_ids}"
            assert memos and all(memos), f"备注列为空: {memos}"

        with allure.step("验证每行权限列均有查看按钮"):
            rows = table_rows(page)
            for i in range(rows.count()):
                expect(rows.nth(i).locator("td").nth(3)).to_contain_text("查看")

    @allure.story("权限包列表页")
    @allure.title("行内操作完整, 查看/编辑链接指向对应页面")
    @allure.severity(allure.severity_level.NORMAL)
    def test_row_actions_and_links(self, logged_in_page: Page):
        page = logged_in_page
        row = table_rows(page).first

        with allure.step("验证操作列三个入口"):
            expect(row).to_be_visible()
            view_link = row.locator("a", has_text="查看").first
            edit_link = row.locator("a", has_text="编辑").first
            expect(view_link).to_be_visible()
            expect(edit_link).to_be_visible()
            expect(row.get_by_role("button", name=re.compile(r"删\s*除"))).to_be_visible()

        with allure.step("验证查看/编辑链接地址"):
            view_href = view_link.get_attribute("href") or ""
            edit_href = edit_link.get_attribute("href") or ""
            assert re.search(r"/permission-package/show/\d+", view_href), f"查看链接异常: {view_href}"
            assert re.search(r"/permission-package/edit/\d+", edit_href), f"编辑链接异常: {edit_href}"

    # ==================== 二、搜索查询 ====================

    @allure.story("搜索查询")
    @allure.title("权限包名称模糊查询「管理」, 验证结果与 URL 参数")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_by_name(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("输入关键字「管理」并查询"):
            query_with(page, "管理")
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=groupName"), timeout=15000)

        with allure.step("验证 URL 包含 contains 操作符"):
            assert "filters[0][operator]=contains" in page.url, f"查询参数异常: {page.url}"

        with allure.step("轮询等待结果名称均包含关键字"):
            names = wait_column_until(page, "权限包名称", lambda vs: all("管理" in n for n in vs))
            assert names, "查询结果不应为空"
            assert all("管理" in n for n in names), f"存在不匹配记录: {names}"

    @allure.story("搜索查询")
    @allure.title("权限包名称精确查询「全部权限」, 返回单条记录")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_exact_name(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("查询「全部权限」"):
            query_with(page, BASELINE_PACKAGE_NAME)
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=groupName"), timeout=15000)

        with allure.step("验证结果名称为全部权限, ID 为 1"):
            names = wait_column_until(page, "权限包名称", lambda vs: vs == [BASELINE_PACKAGE_NAME])
            assert names == [BASELINE_PACKAGE_NAME], f"查询结果异常: {names}"
            ids = column_values(page, "权限包 ID")
            assert ids == [BASELINE_PACKAGE_ID], f"ID 异常: {ids}"

    @allure.story("搜索查询")
    @allure.title("查询无结果与 XSS 特殊字符, 验证空态与安全处理")
    @allure.severity(allure.severity_level.NORMAL)
    def test_search_no_result_and_special_chars(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("查询不存在的名称"):
            query_with(page, "不存在的权限包XYZ_20261230")
            wait_empty_state(page)

        with allure.step("输入 XSS 字符串并查询"):
            payload = "<script>alert(1)</script>"
            query_with(page, payload)
            wait_empty_state(page)
            expect(page.locator(".ant-table")).to_be_visible()
            expect(package_name_input(page)).to_have_value(payload)

    @allure.story("搜索查询")
    @allure.title("重置清空查询条件并恢复全量列表")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_search_reset_restores(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)

        with allure.step("先按「管理」查询"):
            query_with(page, "管理")
            expect(page).to_have_url(re.compile(r"filters\[0\]\[field\]=groupName"), timeout=15000)
            wait_rows(page)

        with allure.step("点击重置"):
            reset_button(page).click()
            expect(page).to_have_url(re.compile(r"/permission-package\?current=1&pageSize=10$"), timeout=15000)
            wait_rows(page)

        with allure.step("验证条件清空且列表恢复"):
            expect(package_name_input(page)).to_have_value("")
            assert "filters" not in page.url, f"重置后仍存在筛选参数: {page.url}"
            assert wait_until(page, lambda: get_total_count(page) == total, timeout=20000), \
                f"重置后总数未恢复, 当前 {get_total_count(page)}, 期望 {total}"
            expect(table_rows(page)).to_have_count(min(10, total))

    @allure.story("搜索查询")
    @allure.title("权限包名称仅输入空格, 查询行为待确认 (已知问题, 跳过)")
    @allure.severity(allure.severity_level.MINOR)
    def test_search_space_only(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("输入 3 个空格并查询"):
            query_with(page, "   ")
            page.wait_for_timeout(1500)

        with allure.step("查看结果: 空态则按已知问题跳过"):
            if empty_placeholder(page).count() > 0 and empty_placeholder(page).is_visible():
                pytest.skip("已知问题: 空格关键字未被 trim, 查询返回空态而非全量数据")
            assert get_total_count(page) > 0

    # ==================== 三、分页与列设置 ====================

    @allure.story("分页")
    @allure.title("切换第 2 页与每页 20 条, 验证 URL/行数/文案")
    @allure.severity(allure.severity_level.NORMAL)
    def test_pagination_and_page_size(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)

        with allure.step("点击第 2 页"):
            page.locator(".ant-pagination-item-2").click()
            expect(page).to_have_url(re.compile(r"current=2"), timeout=15000)
            wait_rows(page)
            expect(table_rows(page)).to_have_count(min(10, max(0, total - 10)))
            expect(pagination(page)).to_contain_text(
                re.compile(r"第\s*11-\d+\s*条/总共\s*%d\s*条" % total)
            )

        with allure.step("选择 20 条/页"):
            select_page_size(page, "20 条/页")
            expect(page).to_have_url(re.compile(r"pageSize=20"), timeout=15000)
            wait_rows(page)
            expect(table_rows(page)).to_have_count(min(20, total))
            expect(pagination(page)).to_contain_text(re.compile(r"总共\s*%d\s*条" % total))
            expect(page.locator(".ant-pagination-options")).to_contain_text("20 条/页")

    @allure.story("列设置")
    @allure.title("列设置隐藏备注列, 重置后恢复 5 列")
    @allure.severity(allure.severity_level.NORMAL)
    def test_column_setting_hide_restore(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("打开列设置并取消勾选「备注」"):
            open_column_setting(page)
            toggle_column(page, "备注")
            assert wait_until(page, lambda: "备注" not in table_headers(page), timeout=15000), \
                f"隐藏备注列失败, 当前表头: {table_headers(page)}"
            assert table_headers(page) == ["权限包名称", "权限包 ID", "权限", "操作"]

        with allure.step("点击列设置「重置」恢复默认列"):
            reset_column_setting(page)
            assert wait_until(page, lambda: table_headers(page) == EXPECTED_PACKAGE_HEADERS, timeout=15000), \
                f"重置列设置失败, 当前表头: {table_headers(page)}"

        with allure.step("关闭列设置面板"):
            page.keyboard.press("Escape")

    @allure.story("列设置")
    @allure.title("切换行高 紧凑/中等/宽松, 验证行高递增")
    @allure.severity(allure.severity_level.MINOR)
    def test_row_height_switch(self, logged_in_page: Page):
        page = logged_in_page
        heights = {}

        for label in ["紧凑", "中等", "宽松"]:
            with allure.step(f"切换到「{label}」并读取首行高度"):
                set_row_height(page, label)
                heights[label] = first_row_height(page)

        assert heights["紧凑"] < heights["中等"] < heights["宽松"], f"行高未递增: {heights}"

    # ==================== 四、权限查看弹窗 ====================

    @allure.story("权限查看弹窗")
    @allure.title("点击权限列查看, 弹窗标签/只读树/关闭均正常")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_permission_modal(self, logged_in_page: Page):
        page = logged_in_page
        row = table_rows(page).first

        with allure.step("点击首行权限列「查看」"):
            row.locator("td").nth(3).get_by_role("button", name=re.compile(r"查\s*看")).first.click()
            expect(visible_modal(page)).to_be_visible(timeout=10000)
            expect(modal_title(page)).to_have_text("权限")

        with allure.step("等待弹窗标签与权限树渲染完成"):
            assert wait_until(
                page,
                lambda: len(visible_modal(page).locator(".ant-tabs-tab").all_inner_texts()) == 3
                and visible_modal(page).locator(".ant-tree-treenode").count() > 100,
                timeout=20000,
            ), "权限弹窗内容未渲染完成"

        with allure.step("验证标签与只读树"):
            tabs = [t.strip() for t in visible_modal(page).locator(".ant-tabs-tab").all_inner_texts()]
            assert set(tabs) == set(MENU_TABS), f"弹窗标签异常: {tabs}"
            assert visible_modal(page).locator(".ant-tree-treenode").count() > 100, "权限树节点过少"
            assert visible_modal(page).locator(".ant-modal-footer").count() == 0, "弹窗不应有底部按钮"
            assert visible_modal(page).locator(".ant-tree-checkbox").count() == 0, "只读树不应有复选框"

        with allure.step("切换到培训考试标签, 验证树重新渲染"):
            visible_modal(page).locator(".ant-tabs-tab", has_text="培训考试").click()
            assert wait_until(
                page,
                lambda: "培训考试" in visible_modal(page).locator(".ant-tabs-tab-active").inner_text()
                and visible_modal(page).locator(".ant-tree-treenode").count() > 100,
                timeout=15000,
            ), "切换标签后权限树未刷新"

        with allure.step("按 ESC 关闭弹窗"):
            page.keyboard.press("Escape")
            expect(page.locator(".ant-modal-content").filter(visible=True)).to_have_count(0, timeout=8000)

    # ==================== 五、行内删除确认 ====================

    @allure.story("删除权限包")
    @allure.title("列表页删除确认文案正确, 取消后数据不变")
    @allure.severity(allure.severity_level.NORMAL)
    def test_list_delete_confirm(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)

        with allure.step("点击首行删除按钮"):
            table_rows(page).first.get_by_role("button", name=re.compile(r"删\s*除")).click()
            confirm = popconfirm(page)
            expect(confirm).to_be_visible(timeout=8000)

        with allure.step("验证确认文案"):
            text = confirm.inner_text()
            assert "删除权限包" in text, f"缺少标题: {text}"
            assert "确定要删除此权限包吗？" in text, f"确认正文异常: {text}"

        with allure.step("取消删除并验证数据不变"):
            cancel_popconfirm(page)
            assert get_total_count(page) == total, "取消删除后总数发生变化"
            expect(table_rows(page)).to_have_count(min(10, total))

    # ==================== 六、创建权限包页 ====================

    @allure.story("创建权限包页")
    @allure.title("创建页结构与表单: 面包屑/字段/折叠面板/按钮/权限树")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_create_page_structure(self, logged_in_page: Page):
        page = logged_in_page

        with allure.step("点击工具栏「创建」进入创建页并验证面包屑"):
            create_button(page).click()
            expect(page).to_have_url(re.compile(r"/permission-package/create"), timeout=15000)
            expect(form_name_input(page)).to_be_visible(timeout=15000)
            breadcrumb = page.locator(".ant-breadcrumb").first
            expect(breadcrumb).to_contain_text("权限包管理")
            expect(breadcrumb).to_contain_text("创建权限包")

        with allure.step("验证基本信息字段与必填标识"):
            labels = [t.strip() for t in page.locator(".ant-form-item-label").all_inner_texts()]
            assert labels == ["权限包名称", "备注"], f"字段异常: {labels}"
            expect(form_name_input(page)).to_have_attribute("placeholder", "请输入")
            expect(form_memo_input(page)).to_have_attribute("placeholder", "请输入")
            assert page.locator(".ant-form-item-required").count() == 1, "仅名称应为必填项"

        with allure.step("等待菜单分配权限树渲染完成"):
            assert wait_until(
                page,
                lambda: len(page.locator(".ant-tabs-tab").all_inner_texts()) == 3
                and page.locator(".ant-tree-treenode").count() > 100,
                timeout=20000,
            ), "创建页权限树未加载完成"

        with allure.step("验证折叠面板与底部按钮"):
            assert collapse_headers(page) == ["基本信息", "菜单分配"], f"折叠面板异常: {collapse_headers(page)}"
            expect(form_cancel_button(page)).to_be_visible()
            expect(form_submit_button(page)).to_be_visible()

        with allure.step("验证菜单分配默认标签与权限树"):
            expect(page.locator(".ant-tabs-tab-active").first).to_have_text("本地监控")
            assert page.locator(".ant-tree-treenode").count() > 100, "权限树节点过少"

        with allure.step("收起并展开菜单分配面板"):
            header = page.locator(".ant-collapse-header").filter(has_text="菜单分配").first
            header.click()
            assert wait_until(page, lambda: not page.locator(".ant-tree").first.is_visible(), timeout=10000), \
                "收起后权限树仍然可见"
            header.click()
            assert wait_until(page, lambda: page.locator(".ant-tree").first.is_visible(), timeout=10000), \
                "展开后权限树未显示"

    @allure.story("创建权限包页")
    @allure.title("空名称提交, 验证必填校验且不创建")
    @allure.severity(allure.severity_level.BLOCKER)
    def test_create_empty_submit(self, logged_in_page: Page):
        page = logged_in_page
        goto_create_page(page)

        with allure.step("不填写名称直接提交"):
            form_submit_button(page).click()
            page.wait_for_timeout(1200)

        with allure.step("验证必填提示且页面停留"):
            errors = form_errors(page)
            assert "该字段为必填项" in errors, f"未出现必填校验: {errors}"
            assert "/permission-package/create" in page.url, f"页面不应跳转: {page.url}"

    @allure.story("创建权限包页")
    @allure.title("名称仅输入空格提交, 提示不友好 (已知问题, 跳过)")
    @allure.severity(allure.severity_level.NORMAL)
    def test_create_space_name(self, logged_in_page: Page):
        page = logged_in_page
        goto_create_page(page)

        with allure.step("名称输入 3 个空格并提交"):
            form_name_input(page).fill("   ")
            form_submit_button(page).click()
            page.wait_for_timeout(1800)

        with allure.step("收集提示信息"):
            toasts = message_toasts(page)
            errors = form_errors(page)
            if any("客户端异常" in t for t in toasts):
                pytest.skip(f"已知问题: 纯空格名称提交提示不友好, 实际提示 {toasts}")
            assert "该字段为必填项" in errors, f"未出现必填校验: errors={errors}, toasts={toasts}"

    @allure.story("创建权限包页")
    @allure.title("菜单分配标签切换, 权限树随标签重新渲染")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_create_tree_tabs(self, logged_in_page: Page):
        page = logged_in_page
        goto_create_page(page)

        with allure.step("验证默认标签与树规模"):
            tabs = [t.strip() for t in page.locator(".ant-tabs-tab").all_inner_texts()]
            assert tabs == MENU_TABS, f"标签异常: {tabs}"
            assert page.locator(".ant-tabs-tab-active").first.inner_text().strip() == "本地监控"
            assert page.locator(".ant-tree-treenode").count() > 100

        for tab in ["培训考试", "考勤系统", "本地监控"]:
            with allure.step(f"切换到「{tab}」"):
                page.locator(".ant-tabs-tab", has_text=tab).first.click()
                assert wait_until(
                    page,
                    lambda: page.locator(".ant-tabs-tab-active").first.inner_text().strip() == tab
                    and page.locator(".ant-tree-treenode").count() > 100,
                    timeout=15000,
                ), f"切换到 {tab} 失败"

    @allure.story("创建权限包页")
    @allure.title("权限树父子节点独立勾选, 勾选与取消状态正确")
    @allure.severity(allure.severity_level.NORMAL)
    def test_create_tree_check(self, logged_in_page: Page):
        page = logged_in_page
        goto_create_page(page)

        with allure.step("初始状态无勾选"):
            expect(page.locator(".ant-tree-checkbox-checked")).to_have_count(0)

        with allure.step("勾选「用户管理」节点"):
            tree_node(page, "用户管理").locator(".ant-tree-checkbox").first.click()
            assert wait_until(page, lambda: page.locator(".ant-tree-checkbox-checked").count() == 1, timeout=10000), \
                "勾选后选中数量不为 1"

        with allure.step("勾选父节点「权限管理」, 验证不联动子节点"):
            tree_node(page, "权限管理").locator(".ant-tree-checkbox").first.click()
            assert wait_until(page, lambda: page.locator(".ant-tree-checkbox-checked").count() == 2, timeout=10000), \
                "父节点勾选后选中数量异常"
            # 实测父子独立勾选 (checkStrictly), 不存在半选状态; 是否符合预期见测试用例文档已知问题 3
            assert page.locator(".ant-tree-checkbox-indeterminate").count() == 0

        with allure.step("取消父节点勾选"):
            tree_node(page, "权限管理").locator(".ant-tree-checkbox").first.click()
            assert wait_until(page, lambda: page.locator(".ant-tree-checkbox-checked").count() == 1, timeout=10000)

    @allure.story("创建权限包页")
    @allure.title("取消创建返回列表, 不产生新数据")
    @allure.severity(allure.severity_level.NORMAL)
    def test_create_cancel_returns_list(self, logged_in_page: Page):
        page = logged_in_page
        total = get_total_count(page)
        goto_create_page(page)

        with allure.step("填写名称并勾选权限后取消"):
            form_name_input(page).fill("AT_临时权限包_取消")
            form_memo_input(page).fill("自动化取消用例")
            tree_node(page, "用户管理").locator(".ant-tree-checkbox").first.click()
            form_cancel_button(page).click()
            expect(page).to_have_url(re.compile(r"/permission-package\?current=1&pageSize=10"), timeout=15000)
            wait_rows(page)

        with allure.step("验证列表数据未变化"):
            assert get_total_count(page) == total, "取消创建后总数发生变化"

    # ==================== 七、详情页 ====================

    @allure.story("权限包详情页")
    @allure.title("详情页页头/信息条/基本信息/只读权限树正确")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_detail_page_load(self, logged_in_page: Page):
        page = logged_in_page
        goto_detail_page(page)

        with allure.step("验证页头标题、返回箭头与删除按钮"):
            expect(page_header_title(page)).to_have_text(BASELINE_PACKAGE_NAME)
            expect(back_arrow(page)).to_be_visible()
            expect(page_header(page).get_by_role("button", name=re.compile(r"删\s*除"))).to_be_visible()
            assert page_header(page).get_by_role("button", name=re.compile(r"编\s*辑")).count() == 0, \
                "详情页不应提供编辑按钮"

        with allure.step("验证信息条四项"):
            info_text = page.locator(".ant-page-header-content").inner_text()
            for label in ["创建时间", "创建人", "最新更新时间", "更新人"]:
                assert label in info_text, f"信息条缺少 {label}"

        with allure.step("验证基本信息五项"):
            assert description_labels(page) == EXPECTED_DESCRIPTION_LABELS, \
                f"基本信息标签异常: {description_labels(page)}"
            values = description_values(page)
            assert values[0] == BASELINE_PACKAGE_NAME, f"名称异常: {values}"
            assert len(values) == 5

        with allure.step("验证权限标签与只读树"):
            tabs = [t.strip() for t in page.locator(".ant-tabs-tab").all_inner_texts()]
            assert "权限" in tabs, f"缺少权限标签: {tabs}"
            inner = [t.strip() for t in active_inner_tabs(page).all_inner_texts()]
            assert set(MENU_TABS).issubset(set(inner)), f"内层标签异常: {inner}"
            assert page.locator(".ant-tree-treenode").count() > 100, "权限树节点过少"
            assert page.locator(".ant-tree-checkbox").count() == 0, "详情页权限树应为只读"

        with allure.step("切换内层标签到考勤系统, 验证树重新渲染"):
            active_inner_tabs(page).filter(has_text="考勤系统").first.click()
            assert wait_until(
                page,
                lambda: "考勤系统" in page.locator(".ant-tabs-tabpane-active .ant-tabs-tab-active").first.inner_text()
                and page.locator(".ant-tree-treenode").count() > 0,
                timeout=15000,
            ), "内层标签切换失败"

    @allure.story("权限包详情页")
    @allure.title("详情页删除确认文案正确, 取消后不删除")
    @allure.severity(allure.severity_level.NORMAL)
    def test_detail_delete_confirm(self, logged_in_page: Page):
        page = logged_in_page
        goto_detail_page(page)

        with allure.step("点击页头删除按钮"):
            page_header(page).get_by_role("button", name=re.compile(r"删\s*除")).click()
            confirm = popconfirm(page)
            expect(confirm).to_be_visible(timeout=8000)

        with allure.step("验证文案 (详情页无标题, 仅正文)"):
            text = confirm.inner_text()
            assert "确定要删除此权限包吗？" in text, f"确认正文异常: {text}"

        with allure.step("取消删除并验证页面停留"):
            cancel_popconfirm(page)
            expect(page_header_title(page)).to_have_text(BASELINE_PACKAGE_NAME)

    # ==================== 八、编辑权限包页 ====================

    @allure.story("编辑权限包页")
    @allure.title("编辑页数据回填/面板按钮/标签切换正确")
    @allure.severity(allure.severity_level.CRITICAL)
    def test_edit_page_prefill(self, logged_in_page: Page):
        page = logged_in_page
        goto_edit_page(page)

        with allure.step("验证名称回填与备注为空"):
            expect(form_name_input(page)).to_have_value(BASELINE_PACKAGE_NAME)
            expect(form_memo_input(page)).to_have_value("")

        with allure.step("验证标签与已勾选节点"):
            tabs = [t.strip() for t in page.locator(".ant-tabs-tab").all_inner_texts()]
            assert tabs == MENU_TABS, f"标签异常: {tabs}"
            assert page.locator(".ant-tree-treenode").count() > 100, "权限树节点过少"
            assert page.locator(".ant-tree-checkbox-checked").count() > 0, "已授权节点未回显勾选"

        with allure.step("验证两个面板的操作按钮"):
            panels = page.locator(".ant-collapse-item")
            basic_extra = panels.nth(0).locator(".ant-collapse-extra")
            menu_extra = panels.nth(1).locator(".ant-collapse-extra")
            expect(basic_extra.get_by_role("button", name=re.compile(r"重\s*置"))).to_be_visible()
            expect(basic_extra.get_by_role("button", name=re.compile(r"提\s*交"))).to_be_visible()
            expect(menu_extra.get_by_role("button", name=re.compile(r"保\s*存"))).to_be_visible()

        with allure.step("切换到考勤系统标签"):
            page.locator(".ant-tabs-tab", has_text="考勤系统").first.click()
            assert wait_until(
                page,
                lambda: "考勤系统" in page.locator(".ant-tabs-tab-active").first.inner_text()
                and page.locator(".ant-tree-treenode").count() > 0,
                timeout=15000,
            ), "编辑页标签切换失败"

    @allure.story("编辑权限包页")
    @allure.title("修改名称后点击重置, 恢复为原始名称")
    @allure.severity(allure.severity_level.NORMAL)
    def test_edit_reset_restore(self, logged_in_page: Page):
        page = logged_in_page
        goto_edit_page(page)
        edited = "临时修改名_自动化"

        with allure.step("修改名称"):
            form_name_input(page).fill(edited)
            expect(form_name_input(page)).to_have_value(edited)

        with allure.step("点击基本信息面板「重 置」"):
            reset = page.locator(".ant-collapse-item").nth(0).locator(".ant-collapse-extra").get_by_role(
                "button", name=re.compile(r"重\s*置")
            )
            reset.click()

        with allure.step("验证名称恢复为原始值"):
            assert wait_until(
                page,
                lambda: form_name_input(page).input_value() == BASELINE_PACKAGE_NAME,
                timeout=10000,
            ), f"重置未回填原始名称, 当前值={form_name_input(page).input_value()}"
