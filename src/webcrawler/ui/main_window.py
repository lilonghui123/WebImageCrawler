"""主窗口：左侧导航 + 顶部状态栏 + 八个功能页面。"""
from __future__ import annotations

import time
from typing import List

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCloseEvent, QIcon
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
from ..services.task_manager import TaskManager
from . import icons
from .pages.about import AboutPage
from .pages.browser import BrowserPage
from .pages.browse import BrowsePage
from .pages.crawl import CrawlPage
from .pages.history import HistoryPage
from .pages.home import HomePage
from .pages.manage import ManagePage
from .pages.settings import SettingsPage
from .pages.tasks import TasksPage
from .theme import COLORS
from .utils import human_speed
from .widgets import IconButton, toast

PAGE_HOME = 0
PAGE_CRAWL = 1
PAGE_BROWSER = 2
PAGE_BROWSE = 3
PAGE_TASKS = 4
PAGE_MANAGE = 5
PAGE_HISTORY = 6
PAGE_SETTINGS = 7
PAGE_ABOUT = 8

NAV_ITEMS = [
    ("首页", "home"),
    ("网页采集", "globe"),
    ("内置浏览器", "browser"),
    ("图片浏览", "grid"),
    ("下载任务", "download"),
    ("图片管理", "folder"),
    ("历史记录", "clock"),
    ("爬虫设置", "gear"),
    ("关于软件", "info"),
]


class MainWindow(QMainWindow):
    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.manager = TaskManager(config, self)
        self.setWindowTitle(f"{APP_NAME}  V{APP_VERSION}")
        self.setWindowIcon(QIcon(icons.app_logo(128)))
        self.setMinimumSize(1180, 760)
        self.resize(1400, 900)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ================= 侧边栏 =================
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(214)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(0, 20, 0, 14)
        side_lay.setSpacing(0)

        brand = QWidget()
        brand_lay = QHBoxLayout(brand)
        brand_lay.setContentsMargins(18, 0, 14, 16)
        brand_lay.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.app_logo(38))
        logo.setFixedSize(38, 38)
        brand_lay.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        name = QLabel("图片爬虫管理器")
        name.setObjectName("BrandName")
        sub = QLabel(f"V{APP_VERSION} · 专业版")
        sub.setObjectName("BrandSub")
        brand_text.addWidget(name)
        brand_text.addWidget(sub)
        brand_lay.addLayout(brand_text, 1)
        side_lay.addWidget(brand)

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background:{COLORS['border']}; margin:0 16px;")
        side_lay.addWidget(divider)
        side_lay.addSpacing(10)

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
            btn.setFixedHeight(40)
            btn.setSizePolicy(btn.sizePolicy().horizontalPolicy(), btn.sizePolicy().verticalPolicy())
            self.nav_group.addButton(btn, i)
            side_lay.addWidget(btn)
            self.nav_buttons.append(btn)
        self.nav_buttons[0].setChecked(True)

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
        self.side_status_sub = QLabel("在首页输入网址开始采集")
        self.side_status_sub.setObjectName("Dim")
        self.side_status_sub.setWordWrap(True)
        ss_lay.addWidget(self.side_status_sub)
        wrap = QWidget()
        wrap_lay = QHBoxLayout(wrap)
        wrap_lay.setContentsMargins(12, 0, 12, 10)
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
        topbar.setFixedHeight(60)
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
        btn_settings = IconButton("gear", "爬虫设置")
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
        self.browser = BrowserPage(config, self.manager)
        self.browse = BrowsePage(config, self.manager)
        self.tasks = TasksPage(config, self.manager)
        self.manage = ManagePage(config, self.manager)
        self.history = HistoryPage(config, self.manager)
        self.settings = SettingsPage(config, self.manager)
        self.about = AboutPage(config, self.manager)
        self.pages = [self.home, self.crawl, self.browser, self.browse, self.tasks,
                      self.manage, self.history, self.settings, self.about]
        for page in self.pages:
            self.stack.addWidget(page)

        # ================= 信号 =================
        self.nav_group.idClicked.connect(self.switch_page)
        self.home.request_navigate.connect(self.switch_page)
        self.crawl.request_navigate.connect(self.switch_page)
        self.crawl.request_open_browser.connect(self.open_in_browser)
        self.browser.extract_done.connect(self.on_extracted)
        self.browse.request_navigate.connect(self.switch_page)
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
        if 0 <= index < len(self.pages):
            self.stack.setCurrentIndex(index)
            self.nav_buttons[index].setChecked(True)
            self.config.set("last_page", index, auto_save=False)
            page = self.pages[index]
            if hasattr(page, "refresh_tasks") and index in (PAGE_BROWSE, PAGE_MANAGE):
                page.refresh_tasks()

    def fill_url(self, url: str) -> None:
        self.home.url_edit.setText(url)
        self.home.url_edit.setFocus()

    def open_in_browser(self, url: str) -> None:
        self.switch_page(PAGE_BROWSER)
        self.browser.open_url(url)

    def on_extracted(self, task_id: int, count: int, auto: bool) -> None:
        if auto:
            self.manager.start(task_id, mode="download")
            toast(self, f"已加入下载队列：{count} 张图片", "info")
        self.switch_page(PAGE_BROWSE)
        self.browse.set_task(task_id)
        if not auto:
            toast(self, f"已提取 {count} 张图片，勾选后可批量下载", "success")

    def apply_settings(self) -> None:
        self.home.dir_edit.setText(str(self.config.download_dir))
        self.home.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        toast(self, "设置已应用", "success")

    # ---------- 状态 ----------
    def refresh_status(self) -> None:
        running = self.manager.running_count()
        snap = self.manager.active_progress()
        if running:
            self.dot.setStyleSheet(f"color:{COLORS['accent']}; font-size:11px;")
            self.state_label.setText(f"运行中 · {running} 个任务")
            self.state_label.setStyleSheet(f"color:{COLORS['accent']}; font-size:12px;")
            self.side_status_title.setText(f"正在运行 {running} 个任务")
            self.side_status_sub.setText(
                f"已下载 {snap.get('done', 0)} / {snap.get('total', 0)} 张\n"
                f"速度 {human_speed(snap.get('speed', 0))}"
            )
        else:
            self.dot.setStyleSheet(f"color:{COLORS['success']}; font-size:11px;")
            self.state_label.setText("就绪")
            self.state_label.setStyleSheet(f"color:{COLORS['text_sub']}; font-size:12px;")
            self.side_status_title.setText("当前无运行任务")
            stats = db.stats()
            self.side_status_sub.setText(f"图片库共 {stats['done']} 张已下载")
        tasks = db.list_tasks(500)
        self.task_chip.setText(f"任务 {len(tasks)}")
        self.speed_chip.setText(human_speed(snap.get("speed", 0)) if running else "0 KB/s")

    def _on_log(self, task_id: int, level: str, message: str) -> None:
        if level == "error":
            # 错误在页面日志中展示，顶部仅提示
            pass

    # ---------- 关闭 ----------
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        running = self.manager.running_count()
        if running:
            box = QMessageBox(self)
            box.setWindowTitle("退出软件")
            box.setText(f"还有 {running} 个任务正在运行，确定退出吗？")
            box.setInformativeText("退出后未完成的下载会保留为「待下载」，下次可继续。")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            box.setDefaultButton(QMessageBox.No)
            if box.exec() != QMessageBox.Yes:
                event.ignore()
                return
        try:
            self.config.set("window_geometry", bytes(self.saveGeometry().toBase64()).decode(), auto_save=False)
            self.config.save()
        except Exception:
            pass
        self.manager.shutdown()
        event.accept()
