"""历史记录页：查看历次采集结果，一键重新采集。"""
from __future__ import annotations

from typing import Any, Dict, List

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.task_manager import TaskManager
from .. import icons
from ..theme import COLORS
from ..utils import open_path, short_url
from ..widgets import PageHeader, danger_button, ghost_button, status_badge, toast
from .base import Page


class HistoryPage(Page):
    request_crawl_url = Signal(str)
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._rows: List[Dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("历史记录", "每一次采集与下载都会留痕，可随时重新采集")
        self.btn_clear = danger_button("清空历史", "trash")
        self.btn_clear.clicked.connect(self.clear_all)
        header.add_action(self.btn_clear)
        root.addWidget(header)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("按任务名称或网址搜索…")
        self.search.textChanged.connect(self.reload)
        bar.addWidget(self.search, 1)
        self.status_filter = QComboBox()
        for text, key in [("全部结果", ""), ("成功", "done"), ("已停止", "stopped"), ("出错", "error")]:
            self.status_filter.addItem(text, key)
        self.status_filter.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.status_filter)
        self.count_label = QLabel("共 0 条")
        self.count_label.setObjectName("Muted")
        bar.addWidget(self.count_label)
        root.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["时间", "任务名称", "网址", "图片", "结果", "操作"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 145)
        hv.resizeSection(1, 220)
        hv.resizeSection(2, 360)
        hv.resizeSection(3, 120)
        hv.resizeSection(4, 95)
        hv.resizeSection(5, 120)
        hv.setSectionResizeMode(2, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        self.manager.finished.connect(lambda *_: self.reload())
        self.reload()

    def reload(self) -> None:
        keyword = self.search.text().strip().lower()
        status = self.status_filter.currentData()
        rows = db.list_history(500)
        if keyword:
            rows = [r for r in rows if keyword in (r.get("name") or "").lower() or keyword in (r.get("url") or "").lower()]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        self._rows = rows
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            self.table.setRowHeight(r, 46)
            self.table.setItem(r, 0, QTableWidgetItem((row.get("finished_at") or "")[5:16]))
            self.table.setItem(r, 1, QTableWidgetItem(row.get("name", "")))
            url_item = QTableWidgetItem(short_url(row.get("url", ""), 60))
            url_item.setToolTip(row.get("url", ""))
            self.table.setItem(r, 2, url_item)
            total = row.get("total", 0)
            done = row.get("done", 0)
            failed = row.get("failed", 0)
            detail = f"{done}/{total}" + (f"（失败 {failed}）" if failed else "")
            self.table.setItem(r, 3, QTableWidgetItem(detail))
            wrap = QWidget()
            lay = QHBoxLayout(wrap)
            lay.setContentsMargins(4, 0, 0, 0)
            lay.addWidget(status_badge(row.get("status", "done")))
            lay.addStretch(1)
            self.table.setCellWidget(r, 4, wrap)
            self.table.setCellWidget(r, 5, self._actions(row))
        self.count_label.setText(f"共 {len(rows)} 条")

    def _actions(self, row: Dict[str, Any]) -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(4)

        def make(icon_name: str, tip: str, color: str = COLORS["text_sub"]):
            from PySide6.QtWidgets import QToolButton

            b = QToolButton()
            b.setIcon(icons.icon(icon_name, color, 16))
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(28, 28)
            b.setStyleSheet(
                f"QToolButton{{background:transparent;border:1px solid {COLORS['border']};border-radius:7px;"
                f"padding:0px;}}"
                f"QToolButton:hover{{background:{COLORS['card_hover']};border-color:{COLORS['border_light']};}}"
            )
            return b

        btn_again = make("refresh", "重新采集该网址")
        btn_again.clicked.connect(lambda: self.recrawl(row))
        btn_dir = make("folder", "打开任务目录")
        btn_dir.clicked.connect(lambda: self.open_task_dir(row.get("task_id", 0)))
        btn_del = make("trash", "删除这条记录", COLORS["danger"])
        btn_del.clicked.connect(lambda: self.delete_one(row.get("id")))
        for b in (btn_again, btn_dir, btn_del):
            lay.addWidget(b)
        lay.addStretch(1)
        return wrap

    def recrawl(self, row: Dict[str, Any]) -> None:
        url = row.get("url") or ""
        if not url:
            toast(self, "该记录没有可用的网址", "warn")
            return
        self.request_crawl_url.emit(url)
        self.request_navigate.emit(0)
        toast(self, "已填入网址，确认参数后即可开始采集", "info")

    def open_task_dir(self, task_id: int) -> None:
        task = db.get_task(task_id)
        if task and task.get("save_dir"):
            open_path(task["save_dir"])
        else:
            open_path(self.config.download_dir)

    def delete_one(self, hid: int) -> None:
        db.delete_history(int(hid))
        self.reload()
        toast(self, "记录已删除", "success")

    def clear_all(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("清空历史")
        box.setText("确定清空全部历史记录吗？")
        box.setInformativeText("仅清除历史列表，已下载的图片与任务记录不受影响。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            db.clear_history()
            self.reload()
            toast(self, "历史记录已清空", "success")
