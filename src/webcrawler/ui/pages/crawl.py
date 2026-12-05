"""网页采集页：多网址批量采集、深度/分页/筛选设置、实时解析结果。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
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
from ..utils import normalize_url_input, open_path, short_url
from ..widgets import (
    Card,
    PageHeader,
    StatCard,
    danger_button,
    ghost_button,
    primary_button,
    render_badge,
    toast,
)
from .base import Page

FORMATS = [("JPG", "jpg"), ("PNG", "png"), ("WEBP", "webp"), ("GIF", "gif"), ("BMP", "bmp"), ("SVG", "svg")]


class CrawlPage(Page):
    request_navigate = Signal(int)
    request_open_browser = Signal(str)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.task_id: Optional[int] = None
        self._row_keys: set = set()

        root = QHBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 24)
        root.setSpacing(16)

        # ================= 左侧表单 =================
        left = QWidget()
        left.setFixedWidth(430)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(14)

        header = PageHeader("网页采集", "支持多网页批量、分页与深度抓取")
        btn_browser = ghost_button("在浏览器中打开", "browser")
        btn_browser.clicked.connect(self.open_in_browser)
        header.add_action(btn_browser)
        left_lay.addWidget(header)

        form = Card("采集配置")
        form.body.addWidget(QLabel("起始网址（每行一个，可批量）"))
        self.url_input = QPlainTextEdit()
        self.url_input.setPlaceholderText("https://example.com/gallery\nhttps://example.com/news")
        self.url_input.setFixedHeight(84)
        form.body.addWidget(self.url_input)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("任务名称"), 0, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("留空自动命名")
        grid.addWidget(self.name_edit, 0, 1, 1, 3)

        grid.addWidget(QLabel("保存目录"), 1, 0)
        self.dir_edit = QLineEdit(str(self.config.download_dir))
        grid.addWidget(self.dir_edit, 1, 1, 1, 2)
        btn_dir = ghost_button("", "folder")
        btn_dir.setFixedWidth(38)
        btn_dir.clicked.connect(self.browse_dir)
        grid.addWidget(btn_dir, 1, 3)

        grid.addWidget(QLabel("页面深度"), 2, 0)
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 5)
        self.depth_spin.setValue(int(self.config.get("depth") or 0))
        self.depth_spin.setToolTip("0 仅当前页与自动分页；1 会进入页面内链接")
        grid.addWidget(self.depth_spin, 2, 1)
        grid.addWidget(QLabel("页面上限"), 2, 2)
        self.max_pages = QSpinBox()
        self.max_pages.setRange(1, 500)
        self.max_pages.setValue(int(self.config.get("max_pages") or 30))
        grid.addWidget(self.max_pages, 2, 3)

        grid.addWidget(QLabel("并发下载"), 3, 0)
        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 32)
        self.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        grid.addWidget(self.conc_spin, 3, 1)
        grid.addWidget(QLabel("翻页上限"), 3, 2)
        self.page_limit = QSpinBox()
        self.page_limit.setRange(1, 100)
        self.page_limit.setValue(int(self.config.get("max_pages_pagination") or 10))
        grid.addWidget(self.page_limit, 3, 3)
        form.body.addLayout(grid)

        self.chk_same = QCheckBox("仅同域名")
        self.chk_same.setChecked(bool(self.config.get("same_domain", True)))
        self.chk_page = QCheckBox("自动翻页")
        self.chk_page.setChecked(bool(self.config.get("pagination", True)))
        self.chk_js = QCheckBox("动态渲染（需 Playwright）")
        self.chk_js.setChecked(bool(self.config.get("render_js", False)))
        self.chk_auto = QCheckBox("采集后自动下载")
        self.chk_auto.setChecked(True)
        chk_row = QGridLayout()
        chk_row.setHorizontalSpacing(10)
        chk_row.addWidget(self.chk_same, 0, 0)
        chk_row.addWidget(self.chk_page, 0, 1)
        chk_row.addWidget(self.chk_js, 1, 0)
        chk_row.addWidget(self.chk_auto, 1, 1)
        form.body.addLayout(chk_row)
        left_lay.addWidget(form)

        filt = Card("图片筛选")
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(6)
        self.fmt_boxes: Dict[str, QCheckBox] = {}
        enabled = set(self.config.get("formats") or [])
        for text, key in FORMATS:
            cb = QCheckBox(text)
            cb.setChecked(key in enabled or (key == "jpg" and "jpeg" in enabled))
            self.fmt_boxes[key] = cb
            fmt_row.addWidget(cb)
        fmt_row.addStretch(1)
        filt.body.addLayout(fmt_row)

        grid2 = QGridLayout()
        grid2.setHorizontalSpacing(10)
        grid2.addWidget(QLabel("最小宽度"), 0, 0)
        self.min_w = QSpinBox()
        self.min_w.setRange(0, 10000)
        self.min_w.setSuffix(" px")
        self.min_w.setValue(int(self.config.get("min_width") or 0))
        grid2.addWidget(self.min_w, 0, 1)
        grid2.addWidget(QLabel("最小高度"), 0, 2)
        self.min_h = QSpinBox()
        self.min_h.setRange(0, 10000)
        self.min_h.setSuffix(" px")
        self.min_h.setValue(int(self.config.get("min_height") or 0))
        grid2.addWidget(self.min_h, 0, 3)
        grid2.addWidget(QLabel("最小大小"), 1, 0)
        self.min_kb = QSpinBox()
        self.min_kb.setRange(0, 102400)
        self.min_kb.setSuffix(" KB")
        self.min_kb.setValue(int(self.config.get("min_size_kb") or 0))
        grid2.addWidget(self.min_kb, 1, 1)
        grid2.addWidget(QLabel("关键词"), 1, 2)
        self.keyword = QLineEdit(str(self.config.get("keyword") or ""))
        self.keyword.setPlaceholderText("地址/描述包含")
        grid2.addWidget(self.keyword, 1, 3)
        filt.body.addLayout(grid2)
        left_lay.addWidget(filt)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_start = primary_button("开始采集", "download")
        self.btn_start.clicked.connect(self.start)
        self.btn_pause = ghost_button("暂停", "pause")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop = ghost_button("停止", "stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop)
        btn_row.addWidget(self.btn_start, 2)
        btn_row.addWidget(self.btn_pause)
        btn_row.addWidget(self.btn_stop)
        left_lay.addLayout(btn_row)
        left_lay.addStretch(1)
        root.addWidget(left)

        # ================= 右侧结果 =================
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(14)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.s_pages = StatCard("已抓页面", "0", "globe", COLORS["accent"])
        self.s_images = StatCard("发现图片", "0", "image", COLORS["purple"])
        self.s_done = StatCard("已下载", "0", "check", COLORS["success"])
        self.s_fail = StatCard("失败", "0", "close", COLORS["danger"])
        for s in (self.s_pages, self.s_images, self.s_done, self.s_fail):
            s.setMinimumHeight(84)
            stats.addWidget(s)
        right_lay.addLayout(stats)

        result_card = Card("解析结果", "双击可打开图片地址")
        self.badge = QLabel("未开始")
        result_card.add_header_widget(self.badge)
        self.badge.setStyleSheet(
            f"background:#242b38;color:{COLORS['text_sub']};border-radius:9px;padding:2px 10px;font-size:11px;"
        )
        btn_open_dir = ghost_button("下载目录", "folder")
        btn_open_dir.clicked.connect(lambda: open_path(self.dir_edit.text()))
        result_card.add_header_widget(btn_open_dir)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "图片地址", "格式", "尺寸", "状态"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().resizeSection(0, 48)
        self.table.horizontalHeader().resizeSection(1, 470)
        self.table.horizontalHeader().resizeSection(2, 70)
        self.table.horizontalHeader().resizeSection(3, 110)
        self.table.horizontalHeader().resizeSection(4, 90)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.cellDoubleClicked.connect(self.open_row)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        result_card.body.addWidget(self.table, 1)
        self.empty_hint = QLabel("尚未开始采集\n填写网址后点击「开始采集」，解析到的图片会实时出现在这里")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setStyleSheet(f"color:{COLORS['text_dim']}; background:transparent; font-size:13px;")
        self.empty_hint.setParent(self.table.viewport())
        self.empty_hint.setGeometry(0, 40, 600, 120)
        right_lay.addWidget(result_card, 1)

        log_card = Card("运行日志")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setFixedHeight(120)
        self.log_view.setStyleSheet(
            f"background:{COLORS['bg_alt']};border:1px solid {COLORS['border']};border-radius:8px;"
            "font-size:12px;color:#9aa6ba;"
        )
        log_card.body.addWidget(self.log_view)
        right_lay.addWidget(log_card)
        root.addWidget(right, 1)

        self.manager.log.connect(self.on_log)
        self.manager.task_state.connect(self.on_state)
        self.manager.progress.connect(self.on_progress)
        self.manager.finished.connect(self.on_finished)

        self._refresh = QTimer(self)
        self._refresh.timeout.connect(self.reload_images)
        self._refresh.start(1500)

    # ---------- 表单 ----------
    def open_in_browser(self) -> None:
        lines = [l.strip() for l in self.url_input.toPlainText().splitlines() if l.strip()]
        url = normalize_url_input(lines[0]) if lines else ""
        if not url:
            toast(self, "请先在起始网址中填写一个网页地址", "warn")
            return
        self.request_open_browser.emit(url)

    def browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def collect_settings(self) -> Dict[str, Any]:
        formats = [k for k, cb in self.fmt_boxes.items() if cb.isChecked()]
        if "jpg" in formats and "jpeg" not in formats:
            formats.append("jpeg")
        return {
            "depth": self.depth_spin.value(),
            "max_pages": self.max_pages.value(),
            "max_pages_pagination": self.page_limit.value(),
            "max_concurrent": self.conc_spin.value(),
            "same_domain": self.chk_same.isChecked(),
            "pagination": self.chk_page.isChecked(),
            "render_js": self.chk_js.isChecked(),
            "formats": formats,
            "min_width": self.min_w.value(),
            "min_height": self.min_h.value(),
            "min_size_kb": self.min_kb.value(),
            "keyword": self.keyword.text().strip(),
        }

    def start(self) -> None:
        raw_lines = [l.strip() for l in self.url_input.toPlainText().splitlines() if l.strip()]
        if not raw_lines:
            toast(self, "请至少输入一个网页地址", "warn")
            return
        urls = []
        for line in raw_lines:
            u = normalize_url_input(line)
            if not u:
                toast(self, f"地址无效：{line}", "warn")
                return
            urls.append(u)
        settings = self.config.as_dict()
        settings.update(self.collect_settings())
        if not settings.get("formats"):
            toast(self, "请至少勾选一种图片格式", "warn")
            return
        save_dir = self.dir_edit.text().strip() or str(self.config.download_dir)
        try:
            self.task_id = self.manager.create_task(
                urls,
                name=self.name_edit.text().strip(),
                settings=settings,
                save_dir=save_dir,
                depth=self.depth_spin.value(),
            )
        except Exception as exc:
            toast(self, f"创建任务失败：{exc}", "error")
            return
        self.config.update({k: v for k, v in self.collect_settings().items() if k != "keyword"})
        self.config.set("keyword", self.keyword.text().strip())
        self._row_keys.clear()
        self.table.setRowCount(0)
        self.log_view.clear()
        self.s_pages.set_value("0")
        self.s_images.set_value("0")
        self.s_done.set_value("0")
        self.s_fail.set_value("0")
        self.set_badge("采集中", COLORS["accent"], "#1b2b46")
        self.btn_start.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.btn_pause.setText("暂停")
        self.manager.start(self.task_id, mode="full" if self.chk_auto.isChecked() else "crawl")
        toast(self, f"已创建任务，共 {len(urls)} 个起始网页", "info")

    def toggle_pause(self) -> None:
        if not self.task_id:
            return
        worker = self.manager.workers.get(self.task_id)
        if worker and worker.isRunning():
            if worker.is_paused:
                self.manager.resume(self.task_id)
                self.btn_pause.setText("暂停")
                self.btn_pause.setIcon(icons.icon("pause", COLORS["text_sub"], 16))
            else:
                self.manager.pause(self.task_id)
                self.btn_pause.setText("继续")
                self.btn_pause.setIcon(icons.icon("play", COLORS["text_sub"], 16))

    def stop(self) -> None:
        if not self.task_id:
            return
        self.manager.stop(self.task_id)
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.set_badge("已停止", COLORS["text_sub"], "#242b38")

    # ---------- 事件 ----------
    def set_badge(self, text: str, color: str, bg: str) -> None:
        self.badge.setText(text)
        self.badge.setStyleSheet(
            f"background:{bg};color:{color};border-radius:9px;padding:2px 10px;font-size:11px;font-weight:600;"
        )

    def on_log(self, task_id: int, level: str, message: str) -> None:
        if task_id != self.task_id:
            return
        mark = {"error": "✕", "warn": "!", "info": "·"}.get(level, "·")
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {mark} {message}")
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def on_state(self, task_id: int, status: str) -> None:
        if task_id != self.task_id:
            return
        mapping = {
            "crawling": ("采集中", COLORS["accent"], "#1b2b46"),
            "downloading": ("下载中", COLORS["cyan"], "#12333a"),
            "paused": ("已暂停", COLORS["warn"], "#3a2f18"),
            "done": ("已完成", COLORS["success"], "#163227"),
            "stopped": ("已停止", COLORS["text_sub"], "#242b38"),
            "error": ("出错", COLORS["danger"], "#3a1f22"),
        }
        if status in mapping:
            self.set_badge(*mapping[status])

    def on_progress(self, snap: Dict[str, Any]) -> None:
        if snap.get("task_id") != self.task_id:
            return
        self.s_images.set_value(str(snap.get("total", 0)))
        self.s_done.set_value(str(snap.get("done", 0)))
        self.s_fail.set_value(str(snap.get("failed", 0)))
        task = db.get_task(self.task_id) or {}
        self.s_pages.set_value(str(task.get("pages", 0)))

    def on_finished(self, task_id: int, summary: Dict[str, Any]) -> None:
        if task_id != self.task_id:
            return
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.reload_images(force=True)
        status = summary.get("status")
        if status == "done":
            toast(self, f"任务完成：{summary.get('done', 0)} 张图片已保存", "success")
        elif status == "error":
            toast(self, "任务出错，请查看运行日志", "error")

    # ---------- 表格 ----------
    def reload_images(self, force: bool = False) -> None:
        if not self.task_id:
            return
        rows = db.list_images(task_id=self.task_id, limit=500)
        if not force and len(rows) == self.table.rowCount():
            self._update_statuses(rows)
            return
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            idx = QTableWidgetItem(str(r + 1))
            idx.setForeground(Qt.gray)
            self.table.setItem(r, 0, idx)
            url_item = QTableWidgetItem(short_url(row.get("url", ""), 90))
            url_item.setToolTip(row.get("url", ""))
            self.table.setItem(r, 1, url_item)
            self.table.setItem(r, 2, QTableWidgetItem((row.get("fmt") or "-").upper()))
            wh = f"{row.get('width')}×{row.get('height')}" if row.get("width") else "-"
            self.table.setItem(r, 3, QTableWidgetItem(wh))
            self.table.setItem(r, 4, QTableWidgetItem(self._status_text(row.get("status"))))
        self.table.setUpdatesEnabled(True)
        self._row_keys = {r["id"] for r in rows}
        if hasattr(self, "empty_hint"):
            self.empty_hint.setVisible(not rows)

    def _update_statuses(self, rows: List[Dict[str, Any]]) -> None:
        for r, row in enumerate(rows):
            item = self.table.item(r, 4)
            if item is None:
                continue
            text = self._status_text(row.get("status"))
            if item.text() != text:
                item.setText(text)
            wh = f"{row.get('width')}×{row.get('height')}" if row.get("width") else "-"
            w_item = self.table.item(r, 3)
            if w_item and w_item.text() != wh:
                w_item.setText(wh)
            f_item = self.table.item(r, 2)
            if f_item and (row.get("fmt") or "").upper() != f_item.text():
                f_item.setText((row.get("fmt") or "-").upper())

    @staticmethod
    def _status_text(status: str) -> str:
        return {
            "pending": "待下载",
            "done": "已下载",
            "failed": "失败",
            "skipped": "已跳过",
        }.get(status or "", status or "-")

    def open_row(self, row: int, col: int) -> None:
        item = self.table.item(row, 1)
        if not item:
            return
        rows = db.list_images(task_id=self.task_id, limit=500)
        if row < len(rows):
            QDesktopServices.openUrl(QUrl(rows[row]["url"]))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "empty_hint"):
            vp = self.table.viewport()
            self.empty_hint.setGeometry(0, 40, max(vp.width(), 200), 120)
