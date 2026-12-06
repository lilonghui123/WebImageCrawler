"""主窗口：左侧 12 项 V3 专业导航 + 独立 Edge 浏览器入口 + 顶部状态栏 + 辅助页面。"""
from __future__ import annotations

from typing import List, Optional

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_VERSION
from ..config import Config
from ..db import db
from ..plugins import PluginManager
from ..services.task_manager import TaskManager
from ..services.workflow import AutomationService
from . import icons
from .pages.about import AboutPage
from .pages.ai import AIPage
from .pages.automation import AutomationPage
from .pages.batch import BatchDownloadPage
from .pages.browser import BrowserPage
from .pages.browse import BrowsePage
from .pages.crawl import CrawlPage
from .pages.hd import HDPage
from .pages.history import HistoryPage
from .pages.home import HomePage
from .pages.library import LibraryPage
from .pages.manage import ManagePage
from .pages.network import NetworkPage
from .pages.rules import RulesPage
from .pages.search import SearchPage
from .pages.settings import SettingsPage
from .pages.stats import StatsPage
from .pages.tasks import TasksPage
from .pages.workflow import WorkflowPage
from .theme import COLORS, current_name as current_theme, resolve as resolve_theme
from .utils import human_speed
from .widgets import IconButton, toast

PAGE_DASHBOARD = 0
PAGE_CRAWL = 1
PAGE_HD = 2
PAGE_AI = 3
PAGE_SEARCH = 4
PAGE_LIBRARY = 5
PAGE_TASKS = 6
PAGE_AUTOMATION = 7
PAGE_RULES = 8
PAGE_NETWORK = 9
PAGE_STATS = 10
PAGE_SETTINGS = 11
PAGE_BROWSER = 12
PAGE_BATCH = 13
PAGE_MANAGE = 14
PAGE_HISTORY = 15
PAGE_ABOUT = 16

NAV_ITEMS = [
    ("首页仪表盘", "home"),
    ("智能网页采集", "globe"),
    ("高清图片识别", "spark"),
    ("AI 图片中心", "image"),
    ("图片搜索", "search"),
    ("图片资源库", "grid"),
    ("下载管理器", "download"),
    ("自动化工作流", "clock"),
    ("网站规则管理", "magnet"),
    ("网络监控", "shield"),
    ("数据统计", "chart"),
    ("系统设置", "gear"),
]


class MainWindow(QMainWindow):
    theme_change_requested = Signal()

    def __init__(self, config: Config, manager: Optional[TaskManager] = None) -> None:
        super().__init__()
        self.config = config
        if manager is not None:
            manager.setParent(self)
            self.manager = manager
        else:
            self.manager = TaskManager(config, self)
        self._silent_close = False
        self.setWindowTitle(f"{APP_NAME}  V{APP_VERSION}")
        self.setWindowIcon(QIcon(icons.app_logo(128)))
        self.setMinimumSize(1180, 760)
        self.resize(1440, 900)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ================= 侧边栏 =================
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(218)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(0, 18, 0, 12)
        side_lay.setSpacing(0)

        brand = QWidget()
        brand_lay = QHBoxLayout(brand)
        brand_lay.setContentsMargins(18, 0, 14, 14)
        brand_lay.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.app_logo(38))
        logo.setFixedSize(38, 38)
        brand_lay.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        name = QLabel("图片爬虫管理器")
        name.setObjectName("BrandName")
        sub = QLabel(f"V{APP_VERSION} · 旗舰版 Ultimate")
        sub.setObjectName("BrandSub")
        brand_text.addWidget(name)
        brand_text.addWidget(sub)
        brand_lay.addLayout(brand_text, 1)
        side_lay.addWidget(brand)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background:{COLORS['border']}; margin:0 16px;")
        side_lay.addWidget(divider)
        side_lay.addSpacing(8)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: List[QToolButton] = []
        for i, (text, ic) in enumerate(NAV_ITEMS):
            btn = QToolButton()
            btn.setObjectName("NavBtn")
            btn.setText("  " + text)
            btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            btn.setIcon(icons.dual_icon(ic, COLORS["text_sub"], COLORS["accent"], 19))
            btn.setIconSize(QSize(19, 19))
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(39)
            self.nav_group.addButton(btn, i)
            side_lay.addWidget(btn)
            self.nav_buttons.append(btn)
        self.nav_buttons[0].setChecked(True)

        # 独立浏览器入口：固定在左侧导航底部，避免藏在顶部工具栏
        side_lay.addSpacing(6)
        browser_divider = QFrame()
        browser_divider.setFixedHeight(1)
        browser_divider.setStyleSheet(f"background:{COLORS['border']}; margin:0 16px;")
        side_lay.addWidget(browser_divider)
        side_lay.addSpacing(6)
        self.browser_nav = QToolButton()
        self.browser_nav.setObjectName("NavBtn")
        self.browser_nav.setText("  内置 Edge 浏览器")
        self.browser_nav.setCheckable(True)
        self.browser_nav.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.browser_nav.setIcon(icons.dual_icon("browser", COLORS["text_sub"], COLORS["accent"], 19))
        self.browser_nav.setIconSize(QSize(19, 19))
        self.browser_nav.setCursor(Qt.PointingHandCursor)
        self.browser_nav.setFixedHeight(39)
        self.nav_group.addButton(self.browser_nav, PAGE_BROWSER)
        side_lay.addWidget(self.browser_nav)

        side_lay.addStretch(1)

        # 底部运行状态摘要
        self.side_status = QFrame()
        self.side_status.setObjectName("CardSoft")
        self.side_status.setStyleSheet(
            f"#CardSoft{{background:{COLORS['card_soft']};border:1px solid {COLORS['border']};border-radius:10px;}}"
        )
        ss_lay = QVBoxLayout(self.side_status)
        ss_lay.setContentsMargins(12, 10, 12, 10)
        ss_lay.setSpacing(3)
        self.side_status_title = QLabel("当前无运行任务")
        self.side_status_title.setStyleSheet("font-size:12px; font-weight:600;")
        ss_lay.addWidget(self.side_status_title)
        self.side_status_sub = QLabel("在数据总览输入网址开始采集")
        self.side_status_sub.setObjectName("Dim")
        self.side_status_sub.setWordWrap(True)
        ss_lay.addWidget(self.side_status_sub)
        wrap = QWidget()
        wrap_lay = QHBoxLayout(wrap)
        wrap_lay.setContentsMargins(12, 0, 12, 8)
        wrap_lay.addWidget(self.side_status)
        side_lay.addWidget(wrap)
        lay.addWidget(sidebar)

        # ================= 右侧 =================
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(58)
        top_lay = QHBoxLayout(topbar)
        top_lay.setContentsMargins(24, 0, 20, 0)
        top_lay.setSpacing(12)
        top_logo = QLabel()
        top_logo.setPixmap(icons.app_logo(26))
        top_logo.setFixedSize(26, 26)
        top_lay.addWidget(top_logo)
        top_name = QLabel(APP_NAME)
        top_name.setStyleSheet("font-size:14px; font-weight:600;")
        top_lay.addWidget(top_name)

        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color:{COLORS['success']}; font-size:11px;")
        top_lay.addSpacing(10)
        top_lay.addWidget(self.dot)
        self.state_label = QLabel("就绪")
        self.state_label.setObjectName("Muted")
        top_lay.addWidget(self.state_label)
        top_lay.addStretch(1)

        self.task_chip = QLabel("任务 0")
        self.task_chip.setFixedHeight(26)
        self.task_chip.setAlignment(Qt.AlignCenter)
        self.task_chip.setMinimumWidth(70)
        self.task_chip.setStyleSheet(
            f"background:{COLORS['card']}; border:1px solid {COLORS['border']}; border-radius:9px;"
            f"padding:0 10px; color:{COLORS['text_sub']}; font-size:12px;"
        )
        top_lay.addWidget(self.task_chip)
        self.speed_chip = QLabel("0 KB/s")
        self.speed_chip.setFixedHeight(26)
        self.speed_chip.setAlignment(Qt.AlignCenter)
        self.speed_chip.setMinimumWidth(78)
        self.speed_chip.setStyleSheet(
            f"background:{COLORS['card']}; border:1px solid {COLORS['border']}; border-radius:9px;"
            f"padding:0 10px; color:{COLORS['cyan']}; font-size:12px;"
        )
        top_lay.addWidget(self.speed_chip)
        btn_batch = IconButton("sheet", "批量下载")
        btn_batch.clicked.connect(lambda: self.switch_page(PAGE_BATCH))
        top_lay.addWidget(btn_batch)
        btn_settings = IconButton("gear", "系统设置")
        btn_settings.clicked.connect(lambda: self.switch_page(PAGE_SETTINGS))
        top_lay.addWidget(btn_settings)
        right_lay.addWidget(topbar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("Page")
        right_lay.addWidget(self.stack, 1)
        lay.addWidget(right, 1)

        # ================= 页面 =================
        self.home = HomePage(config, self.manager)
        self.crawl = CrawlPage(config, self.manager)
        self.hd_page = HDPage(config, self.manager)
        self.ai_page = AIPage(config, self.manager)
        self.search_page = SearchPage(config, self.manager)
        self.library = LibraryPage(config, self.manager)
        self.tasks = TasksPage(config, self.manager)
        self.rules = RulesPage(config, self.manager)
        self.automation = AutomationService(config, self.manager, self)
        self.automation_page = WorkflowPage(config, self.manager)
        self.network = NetworkPage(config, self.manager)
        self.stats_page = StatsPage(config, self.manager)
        self.settings = SettingsPage(config, self.manager)
        self.browser = BrowserPage(config, self.manager)
        self.batch = BatchDownloadPage(config, self.manager)
        self.manage = ManagePage(config, self.manager)
        self.history = HistoryPage(config, self.manager)
        self.about = AboutPage(config, self.manager)
        self.pages = [
            self.home, self.crawl, self.hd_page, self.ai_page, self.search_page, self.library,
            self.tasks, self.automation_page, self.rules, self.network, self.stats_page, self.settings,
            self.browser, self.batch, self.manage, self.history, self.about,
        ]
        for page in self.pages:
            self.stack.addWidget(page)

        # ================= 信号 =================
        self.nav_group.idClicked.connect(self.switch_page)
        self.home.request_navigate.connect(self.switch_page)
        self.crawl.request_navigate.connect(self.switch_page)
        self.crawl.request_open_browser.connect(self.open_in_browser)
        self.browser.extract_done.connect(self.on_extracted)
        self.library.request_navigate.connect(self.switch_page)
        self.ai_page.request_navigate.connect(self.switch_page)
        self.batch.request_navigate.connect(self.switch_page)
        self.tasks.request_navigate.connect(self.switch_page)
        self.history.request_navigate.connect(self.switch_page)
        self.history.request_crawl_url.connect(self.fill_url)
        self.settings.settings_saved.connect(self.apply_settings)
        self.manager.task_state.connect(lambda *_: self.refresh_status())
        self.manager.progress.connect(lambda *_: self.refresh_status())
        self.manager.tasks_changed.connect(self.refresh_status)
        self.manager.finished.connect(lambda *_: self.refresh_status())
        self.manager.log.connect(self._on_log)
        self.manager.single_done.connect(lambda *_: self.refresh_status())

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_status)
        self._timer.start(1000)

        # 恢复未完成任务 + 启动自动化调度
        try:
            self.manager.recover_unfinished()
        except Exception:
            pass
        self.automation.start()

        # 插件：plugins/*.py，失败不影响主程序
        try:
            base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
            self.plugins = PluginManager(base / "plugins", log=lambda msg: None)
            self.plugins.load_all()
            self.plugins.emit("startup", {"config": self.config, "app_version": APP_VERSION})
            self.manager.finished.connect(lambda task_id, summary: self.plugins.emit("task_finished", task_id, summary))
        except Exception:
            self.plugins = None

        # 恢复窗口状态
        geo = self.config.get("window_geometry") or ""
        if geo:
            try:
                self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
            except Exception:
                pass
        last = int(self.config.get("last_page") or 0)
        self.switch_page(max(0, min(last, len(self.pages) - 1)))
        self.refresh_status()

    # ---------- 页面 ----------
    def switch_page(self, index: int) -> None:
        if not (0 <= index < len(self.pages)):
            return
        self.stack.setCurrentIndex(index)
        self.config.set("last_page", index, auto_save=False)
        if index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)
        elif index == PAGE_BROWSER:
            self.browser_nav.setChecked(True)
        else:
            self.nav_group.setExclusive(False)
            for btn in self.nav_buttons:
                btn.setChecked(False)
            self.browser_nav.setChecked(False)
            self.nav_group.setExclusive(True)
        page = self.pages[index]
        if hasattr(page, "refresh_tasks") and index in (PAGE_LIBRARY, PAGE_MANAGE):
            page.refresh_tasks()

    def fill_url(self, url: str) -> None:
        self.home.url_edit.setText(url)
        self.home.url_edit.setFocus()
        self.switch_page(PAGE_DASHBOARD)

    def open_in_browser(self, url: str) -> None:
        self.switch_page(PAGE_BROWSER)
        self.browser.open_url(url)

    def on_extracted(self, task_id: int, count: int, auto: bool) -> None:
        if auto:
            self.manager.start(task_id, mode="download")
            toast(self, f"已加入下载队列：{count} 张图片", "info")
        self.switch_page(PAGE_LIBRARY)
        self.library.reload()
        if not auto:
            toast(self, f"已提取 {count} 张图片，勾选后可批量下载", "success")

    def apply_settings(self) -> None:
        self.home.dir_edit.setText(str(self.config.download_dir))
        self.home.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        mode = str(self.config.get("theme") or "system")
        if resolve_theme(mode) != current_theme():
            self.theme_change_requested.emit()
            return
        toast(self, "设置已应用", "success")

    def rebuild_for_theme(self) -> "MainWindow":
        """主题变化时重建窗口：保留任务管理器与所在页面，避免中断下载。"""
        index = self.stack.currentIndex()
        geometry = self.geometry()
        manager = self.manager
        try:
            self.automation.stop()
            self.automation.shutdown()
        except Exception:
            pass
        manager.setParent(None)
        self._silent_close = True
        self.hide()
        self.close()
        self.deleteLater()

        window = MainWindow(self.config, manager=manager)
        window.setGeometry(geometry)
        window.show()
        if 0 <= index < len(window.pages):
            window.switch_page(index)
        return window

    # ---------- 状态 ----------
    def refresh_status(self) -> None:
        running = self.manager.running_count()
        snap = self.manager.active_progress()
        queued = self.manager.queued_count() if hasattr(self.manager, "queued_count") else 0
        if running:
            self.dot.setStyleSheet(f"color:{COLORS['accent']}; font-size:11px;")
            self.state_label.setText(f"运行中 · {running} 个任务" + (f" · 排队 {queued}" if queued else ""))
            self.state_label.setStyleSheet(f"color:{COLORS['accent']}; font-size:12px;")
            self.side_status_title.setText(f"正在运行 {running} 个任务")
            self.side_status_sub.setText(
                f"已下载 {snap.get('done', 0)} / {snap.get('total', 0)} 张\n"
                f"速度 {human_speed(snap.get('speed', 0))}"
            )
        else:
            self.dot.setStyleSheet(f"color:{COLORS['success']}; font-size:11px;")
            self.state_label.setText("就绪" + (f" · 排队 {queued}" if queued else ""))
            self.state_label.setStyleSheet(f"color:{COLORS['text_sub']}; font-size:12px;")
            self.side_status_title.setText("当前无运行任务")
            stats = db.stats()
            self.side_status_sub.setText(f"图片库共 {stats['done']} 张已下载")
        tasks = db.list_tasks(500)
        self.task_chip.setText(f"任务 {len(tasks)}")
        self.speed_chip.setText(human_speed(snap.get("speed", 0)) if running else "0 KB/s")

    def _on_log(self, task_id: int, level: str, message: str) -> None:
        pass

    # ---------- 关闭 ----------
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._silent_close:
            event.accept()
            return
        running = self.manager.running_count()
        if running:
            box = QMessageBox(self)
            box.setWindowTitle("退出软件")
            box.setText(f"还有 {running} 个任务正在运行，确定退出吗？")
            box.setInformativeText("退出后未完成的下载会保留为「待下载」，下次启动可继续。")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            if box.exec() != QMessageBox.Yes:
                event.ignore()
                return
        try:
            self.automation.stop()
            self.automation.shutdown()
        except Exception:
            pass
        try:
            self.config.set("window_geometry", bytes(self.saveGeometry().toBase64()).decode(), auto_save=False)
            self.config.save()
        except Exception:
            pass
        self.manager.shutdown()
        event.accept()
