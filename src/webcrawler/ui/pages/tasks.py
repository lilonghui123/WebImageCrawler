"""下载任务页：多任务并行管理，开始/暂停/继续/停止/删除。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.task_manager import TaskManager
from .. import icons
from ..theme import COLORS
from ..utils import human_speed, open_path, short_url
from ..widgets import PageHeader, danger_button, ghost_button, primary_button, render_badge, status_badge, toast
from .base import Page


class TasksPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._task_ids: List[int] = []
        self._rows: Dict[int, Dict[str, QWidget]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("下载管理器", "同时管理多个采集与下载任务，实时查看进度、速度与失败恢复")
        self.btn_new = primary_button("新建任务", "plus")
        self.btn_new.clicked.connect(lambda: self.request_navigate.emit(0))
        self.btn_clean = ghost_button("清理已完成", "trash")
        self.btn_clean.clicked.connect(self.clean_finished)
        header.add_action(self.btn_clean)
        header.add_action(self.btn_new)
        root.addWidget(header)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.filter_combo = QComboBox()
        for text, key in [("全部任务", "all"), ("进行中", "active"), ("已完成", "done"), ("已停止", "stopped")]:
            self.filter_combo.addItem(text, key)
        self.filter_combo.currentIndexChanged.connect(lambda _: self.reload(force=True))
        bar.addWidget(self.filter_combo)
        self.count_label = QLabel("共 0 个任务")
        self.count_label.setObjectName("Muted")
        bar.addWidget(self.count_label)
        bar.addStretch(1)
        self.dl_dir_btn = ghost_button("打开下载目录", "folder")
        self.dl_dir_btn.clicked.connect(lambda: open_path(self.config.download_dir))
        bar.addWidget(self.dl_dir_btn)
        root.addLayout(bar)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["任务名称", "网页地址", "图片", "已下载", "进度", "速度", "状态", "操作"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        header_view = self.table.horizontalHeader()
        header_view.resizeSection(0, 210)
        header_view.resizeSection(1, 280)
        header_view.resizeSection(2, 70)
        header_view.resizeSection(3, 80)
        header_view.resizeSection(4, 160)
        header_view.resizeSection(5, 100)
        header_view.resizeSection(6, 90)
        header_view.resizeSection(7, 140)
        header_view.setStretchLastSection(False)
        header_view.setSectionResizeMode(1, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.reload())
        self._timer.start(1200)
        self.manager.tasks_changed.connect(lambda: self.reload(force=True))
        self.manager.progress.connect(self._on_progress)
        self.reload(force=True)

    # ---------- 列表 ----------
    def _visible_tasks(self) -> List[Dict[str, Any]]:
        tasks = db.list_tasks(300)
        key = self.filter_combo.currentData()
        if key == "active":
            tasks = [t for t in tasks if t.get("status") in ("crawling", "downloading", "paused", "pending")]
        elif key == "done":
            tasks = [t for t in tasks if t.get("status") == "done"]
        elif key == "stopped":
            tasks = [t for t in tasks if t.get("status") in ("stopped", "error")]
        return tasks

    def reload(self, force: bool = False) -> None:
        tasks = self._visible_tasks()
        ids = [t["id"] for t in tasks]
        if force or ids != self._task_ids or self.table.rowCount() != len(tasks):
            self._build(tasks)
            self._task_ids = ids
        else:
            for t in tasks:
                self._update_row(t)
        self.count_label.setText(f"共 {len(tasks)} 个任务")

    def _build(self, tasks: List[Dict[str, Any]]) -> None:
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(tasks))
        self._rows.clear()
        for r, t in enumerate(tasks):
            self.table.setRowHeight(r, 52)
            name_item = QTableWidgetItem(t.get("name", ""))
            name_item.setToolTip(f"创建时间：{t.get('created_at', '')}")
            self.table.setItem(r, 0, name_item)
            url_item = QTableWidgetItem(short_url(t.get("url", ""), 52))
            url_item.setToolTip(t.get("url", ""))
            self.table.setItem(r, 1, url_item)
            self.table.setItem(r, 2, QTableWidgetItem(str(t.get("total", 0))))

            done_wrap = QWidget()
            done_lay = QHBoxLayout(done_wrap)
            done_lay.setContentsMargins(8, 0, 0, 0)
            done_label = QLabel(str(t.get("done", 0)))
            done_lay.addWidget(done_label)
            self.table.setCellWidget(r, 3, done_wrap)

            prog = QProgressBar()
            prog.setRange(0, 100)
            prog.setValue(self._pct(t))
            prog.setFixedHeight(8)
            prog.setTextVisible(False)
            prog.setStyleSheet(
                f"QProgressBar{{background:{COLORS['progress_bg']};border:none;border-radius:4px;}}"
                f"QProgressBar::chunk{{background:{COLORS['accent']};border-radius:4px;}}"
            )
            prog_wrap = QWidget()
            pl = QHBoxLayout(prog_wrap)
            pl.setContentsMargins(6, 0, 12, 0)
            pl.setSpacing(8)
            pl.addWidget(prog, 1)
            pct_label = QLabel(f"{self._pct(t)}%")
            pct_label.setObjectName("Muted")
            pct_label.setFixedWidth(38)
            pl.addWidget(pct_label)
            self.table.setCellWidget(r, 4, prog_wrap)

            speed_wrap = QWidget()
            sl = QHBoxLayout(speed_wrap)
            sl.setContentsMargins(8, 0, 0, 0)
            speed_label = QLabel("—")
            speed_label.setObjectName("Muted")
            sl.addWidget(speed_label)
            self.table.setCellWidget(r, 5, speed_wrap)

            badge_wrap = QWidget()
            bl = QHBoxLayout(badge_wrap)
            bl.setContentsMargins(4, 0, 0, 0)
            badge = status_badge(t.get("status", "pending"))
            bl.addWidget(badge)
            bl.addStretch(1)
            self.table.setCellWidget(r, 6, badge_wrap)

            self.table.setCellWidget(r, 7, self._actions(t))
            self._rows[t["id"]] = {
                "done": done_label,
                "progress": prog,
                "pct": pct_label,
                "speed": speed_label,
                "badge": badge,
            }
        self.table.setUpdatesEnabled(True)

    def _actions(self, task: Dict[str, Any]) -> QWidget:
        task_id = task["id"]
        status = task.get("status", "pending")
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(4)

        def make(icon_name: str, tip: str, color: str = COLORS["text_sub"]):
            b = QToolButton()
            b.setIcon(icons.icon(icon_name, color, 16))
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(30, 30)
            b.setStyleSheet(
                f"QToolButton{{background:transparent;border:1px solid {COLORS['border']};border-radius:7px;"
                f"padding:0px;}}"
                f"QToolButton:hover{{background:{COLORS['card_hover']};border-color:{COLORS['border_light']};}}"
            )
            return b

        if status in ("crawling", "downloading", "running"):
            btn_pause = make("pause", "暂停")
            btn_pause.clicked.connect(lambda: self._pause(task_id))
            btn_stop = make("stop", "停止")
            btn_stop.clicked.connect(lambda: self._stop(task_id))
            lay.addWidget(btn_pause)
            lay.addWidget(btn_stop)
        elif status == "paused":
            btn_play = make("play", "继续", COLORS["success"])
            btn_play.clicked.connect(lambda: self._resume(task_id))
            btn_stop = make("stop", "停止")
            btn_stop.clicked.connect(lambda: self._stop(task_id))
            lay.addWidget(btn_play)
            lay.addWidget(btn_stop)
        else:
            btn_play = make("play", "开始 / 继续下载")
            btn_play.clicked.connect(lambda: self._start(task_id))
            btn_del = make("trash", "删除任务", COLORS["danger"])
            btn_del.clicked.connect(lambda: self._delete(task_id))
            lay.addWidget(btn_play)
            lay.addWidget(btn_del)
        lay.addStretch(1)
        return wrap

    @staticmethod
    def _pct(task: Dict[str, Any]) -> int:
        total = task.get("total", 0)
        finished = (task.get("done", 0) or 0) + (task.get("failed", 0) or 0) + (task.get("skipped", 0) or 0)
        if not total:
            return 0
        return min(100, int(finished * 100 / total))

    def _update_row(self, task: Dict[str, Any]) -> None:
        widgets = self._rows.get(task["id"])
        if not widgets:
            return
        pct = self._pct(task)
        widgets["done"].setText(str(task.get("done", 0)))
        widgets["progress"].setValue(pct)
        widgets["pct"].setText(f"{pct}%")
        speed = task.get("speed") or 0
        if self.manager.is_running(task["id"]) and speed:
            widgets["speed"].setText(human_speed(speed))
        else:
            widgets["speed"].setText("—")
        render_badge(widgets["badge"], task.get("status", "pending"))

    def _on_progress(self, snap: Dict[str, Any]) -> None:
        task = db.get_task(snap.get("task_id", 0))
        if task:
            self._update_row(task)

    # ---------- 操作 ----------
    def _start(self, task_id: int) -> None:
        task = db.get_task(task_id)
        if not task:
            return
        db.reset_task_images(task_id)
        db.update_task(task_id, status="pending")
        ok = self.manager.start(task_id, mode="crawl")
        if ok:
            toast(self, "任务已重新开始采集", "info")
            self.reload(force=True)

    def _pause(self, task_id: int) -> None:
        self.manager.pause(task_id)
        self.reload(force=True)

    def _resume(self, task_id: int) -> None:
        self.manager.resume(task_id)
        self.reload(force=True)

    def _stop(self, task_id: int) -> None:
        self.manager.stop(task_id)
        self.reload(force=True)
        toast(self, "任务已停止", "warn")

    def _delete(self, task_id: int) -> None:
        task = db.get_task(task_id)
        if not task:
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除任务")
        box.setText(f"确定删除任务「{task.get('name','')}」吗？")
        box.setInformativeText("仅删除任务记录与图片索引，已下载的本地文件不会被删除。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            self.manager.delete(task_id, delete_files=False)
            self.reload(force=True)
            toast(self, "任务已删除", "success")

    def clean_finished(self) -> None:
        tasks = [t for t in db.list_tasks(300) if t.get("status") in ("done", "stopped", "error")]
        if not tasks:
            toast(self, "没有需要清理的任务", "info")
            return
        box = QMessageBox(self)
        box.setWindowTitle("清理已完成")
        box.setText(f"确定清理 {len(tasks)} 个已结束的任务记录吗？")
        box.setInformativeText("图片索引将被移除，本地已下载文件保留在磁盘上。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            for t in tasks:
                self.manager.delete(t["id"], delete_files=False)
            self.reload(force=True)
            toast(self, f"已清理 {len(tasks)} 个任务", "success")
