"""首页：快速开始采集 + 实时统计 + 最近任务。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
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
from ..utils import human_speed, open_path
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, render_badge, status_badge, toast
from .base import ScrollPage


class HomePage(ScrollPage):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config
        self.manager = manager
        self.current_task_id: Optional[int] = None
        self._last_log_lines: list[str] = []

        # ---------- 页头 ----------
        header = PageHeader("首页", "输入网页地址，自动提取页面中的图片并批量下载")
        btn_dir = ghost_button("打开下载目录", "folder")
        btn_dir.clicked.connect(lambda: open_path(self.config.download_dir))
        header.add_action(btn_dir)
        self.add(header)

        # ---------- 采集卡片 ----------
        hero = Card()
        row = QHBoxLayout()
        row.setSpacing(10)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://example.com/gallery  输入要采集的网页地址")
        self.url_edit.setMinimumHeight(42)
        self.url_edit.returnPressed.connect(self.start_crawl)
        row.addWidget(self.url_edit, 1)
        self.btn_start = primary_button("开始采集", "download")
        self.btn_start.setMinimumHeight(42)
        self.btn_start.setMinimumWidth(120)
        self.btn_start.clicked.connect(self.start_crawl)
        row.addWidget(self.btn_start)
        self.btn_pause = ghost_button("暂停", "pause")
        self.btn_pause.setMinimumHeight(42)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_pause.setEnabled(False)
        row.addWidget(self.btn_pause)
        self.btn_stop = ghost_button("停止", "stop")
        self.btn_stop.setMinimumHeight(42)
        self.btn_stop.clicked.connect(self.stop_crawl)
        self.btn_stop.setEnabled(False)
        row.addWidget(self.btn_stop)
        hero.body.addLayout(row)

        opts = QHBoxLayout()
        opts.setSpacing(14)
        opts.addWidget(QLabel("保存目录"))
        self.dir_edit = QLineEdit(str(self.config.download_dir))
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setCursorPosition(0)
        opts.addWidget(self.dir_edit, 2)
        btn_browse = ghost_button("浏览", "folder")
        btn_browse.clicked.connect(self.browse_dir)
        opts.addWidget(btn_browse)

        opts.addSpacing(8)
        opts.addWidget(QLabel("抓取深度"))
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 5)
        self.depth_spin.setValue(int(self.config.get("depth") or 0))
        self.depth_spin.setFixedWidth(64)
        self.depth_spin.setToolTip("0 = 仅当前页面及分页；1 以上会继续进入页面内的链接")
        opts.addWidget(self.depth_spin)

        opts.addWidget(QLabel("并发"))
        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 32)
        self.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        self.conc_spin.setFixedWidth(64)
        opts.addWidget(self.conc_spin)

        self.auto_dl = QCheckBox("采集完成后自动下载")
        self.auto_dl.setChecked(True)
        opts.addWidget(self.auto_dl)
        opts.addStretch(1)
        hero.body.addLayout(opts)

        tip = QLabel("提示：仅采集您有权访问和使用的公开图片，软件会遵循 robots.txt 与网站访问限制")
        tip.setObjectName("Dim")
        hero.body.addWidget(tip)
        self.add(hero)

        # ---------- 统计卡 ----------
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.card_total = StatCard("图片总数", "0", "image", COLORS["accent"])
        self.card_done = StatCard("已下载", "0", "check", COLORS["success"])
        self.card_speed = StatCard("下载速度", "0", "download", COLORS["cyan"], "KB/s")
        self.card_progress = StatCard("采集进度", "0", "spark", COLORS["purple"], "%")
        for c in (self.card_total, self.card_done, self.card_speed, self.card_progress):
            stats.addWidget(c)
        self.card_total.clicked.connect(lambda: self.request_navigate.emit(3))
        self.card_done.clicked.connect(lambda: self.request_navigate.emit(3))
        self.addLayout(stats)

        # ---------- 进度 + 日志 ----------
        prog_card = Card("当前任务", "采集与下载的实时状态")
        self.task_name_label = QLabel("尚未开始任务")
        self.task_name_label.setObjectName("SectionTitle")
        prog_card.add_header_widget(self.task_name_label)
        self.status_badge = status_badge("pending")
        prog_card.add_header_widget(self.status_badge)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(10)
        prog_card.body.addWidget(self.progress)

        self.progress_info = QLabel("等待开始")
        self.progress_info.setObjectName("Muted")
        prog_card.body.addWidget(self.progress_info)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(300)
        self.log_view.setFixedHeight(96)
        self.log_view.setStyleSheet(
            f"background:{COLORS['bg_alt']}; color:{COLORS['text_sub']}; border:1px solid {COLORS['border']};"
            "border-radius:8px; font-size:12px;"
        )
        self.log_view.setPlaceholderText("运行日志将显示在这里…")
        prog_card.body.addWidget(self.log_view)
        self.add(prog_card)

        # ---------- 最近任务 ----------
        recent = Card("最近采集任务", "双击任意一行可进入任务管理")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["任务名称", "网页地址", "状态", "图片 / 已下载", "时间"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setFixedHeight(214)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().resizeSection(0, 240)
        self.table.horizontalHeader().resizeSection(1, 330)
        self.table.horizontalHeader().resizeSection(2, 100)
        self.table.horizontalHeader().resizeSection(3, 130)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(lambda r, c: self.request_navigate.emit(4))
        recent.body.addWidget(self.table)
        more = ghost_button("查看全部任务", "download")
        more.clicked.connect(lambda: self.request_navigate.emit(4))
        recent.add_header_widget(more)
        self.add(recent)

        self.manager.progress.connect(self.on_progress)
        self.manager.task_state.connect(self.on_state)
        self.manager.images_found.connect(self.on_images)
        self.manager.log.connect(self.on_log)
        self.manager.finished.connect(self.on_finished)
        self.manager.tasks_changed.connect(self.refresh_recent)

        self._tick = QTimer(self)
        self._tick.timeout.connect(self._refresh_speed)
        self._tick.start(900)
        self.refresh_recent()

    # ---------- 操作 ----------
    def browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", str(self.config.download_dir))
        if path:
            self.dir_edit.setText(path)

    def start_crawl(self) -> None:
        from ..utils import normalize_url_input

        raw = self.url_edit.text().strip()
        url = normalize_url_input(raw)
        if not url:
            toast(self, "请输入有效的网页地址，例如 https://example.com", "warn")
            self.url_edit.setFocus()
            return
        if self.manager.running_count() >= 6:
            toast(self, "同时运行的任务过多，请先在下载任务中暂停或停止部分任务", "warn")
            return
        settings = self.config.as_dict()
        settings.update(
            {
                "depth": self.depth_spin.value(),
                "max_concurrent": self.conc_spin.value(),
                "download_dir": self.dir_edit.text(),
            }
        )
        try:
            task_id = self.manager.create_task(
                [url], settings=settings, save_dir=self.dir_edit.text(), depth=self.depth_spin.value()
            )
        except Exception as exc:
            toast(self, f"创建任务失败：{exc}", "error")
            return
        self.config.update({"depth": self.depth_spin.value(), "max_concurrent": self.conc_spin.value()})
        self.current_task_id = task_id
        task = db.get_task(task_id) or {}
        self.task_name_label.setText(task.get("name", ""))
        render_badge(self.status_badge, "crawling")
        self.progress.setValue(0)
        self.log_view.clear()
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] 任务已创建：{url}")
        mode = "full" if self.auto_dl.isChecked() else "crawl"
        self.manager.start(task_id, mode=mode)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self.btn_start.setEnabled(False)
        self.refresh_recent()
        toast(self, "任务已开始，正在分析网页…", "info")

    def toggle_pause(self) -> None:
        if self.current_task_id is None:
            return
        worker = self.manager.workers.get(self.current_task_id)
        if worker and worker.isRunning():
            if worker.is_paused:
                self.manager.resume(self.current_task_id)
                self.btn_pause.setText("暂停")
                self.btn_pause.setIcon(icons.icon("pause", COLORS["text_sub"], 16))
                toast(self, "已继续执行", "info")
            else:
                self.manager.pause(self.current_task_id)
                self.btn_pause.setText("继续")
                self.btn_pause.setIcon(icons.icon("play", COLORS["text_sub"], 16))
                toast(self, "已暂停（已开始的图片下载会完成当前分块）", "warn")

    def stop_crawl(self) -> None:
        if self.current_task_id is None:
            return
        self.manager.stop(self.current_task_id)
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.btn_pause.setIcon(icons.icon("pause", COLORS["text_sub"], 16))
        toast(self, "任务已停止", "warn")

    # ---------- 信号 ----------
    def on_progress(self, snap: Dict[str, Any]) -> None:
        if snap.get("task_id") != self.current_task_id:
            return
        total = snap.get("total", 0)
        done = snap.get("done", 0)
        failed = snap.get("failed", 0)
        skipped = snap.get("skipped", 0)
        self.card_total.set_value(str(total))
        self.card_done.set_value(str(done))
        finished = done + failed + skipped
        pct = int(finished * 100 / total) if total else 0
        if snap.get("status") in ("done", "stopped", "error") and pct < 100 and total:
            pct = 100 if snap.get("status") == "done" else pct
        self.progress.setValue(pct)
        self.card_progress.set_value(str(pct))
        skin = snap.get("status")
        render_badge(self.status_badge, skin if skin in ("paused", "done", "stopped", "error", "crawling", "downloading") else "downloading")
        self.progress_info.setText(
            f"已处理 {finished} / {total} 张  ·  成功 {done}  ·  失败 {failed}  ·  跳过 {skipped}"
            f"  ·  用时 {int(snap.get('elapsed', 0))} 秒"
        )
        if skin in ("done", "stopped", "error"):
            self.btn_pause.setEnabled(False)
            self.btn_stop.setEnabled(False)
            self.btn_start.setEnabled(True)

    def _refresh_speed(self) -> None:
        snap = self.manager.active_progress()
        speed = snap.get("speed", 0.0)
        if speed >= 1024 * 1024:
            self.card_speed.set_value(f"{speed / 1024 / 1024:.1f}")
            self.card_speed.set_suffix("MB/s")
        else:
            self.card_speed.set_value(f"{speed / 1024:.0f}")
            self.card_speed.set_suffix("KB/s")

    def on_state(self, task_id: int, status: str) -> None:
        if task_id == self.current_task_id:
            render_badge(self.status_badge, status)
            if status in ("done", "error"):
                self.btn_start.setEnabled(True)
                self.btn_pause.setEnabled(False)
                self.btn_stop.setEnabled(False)
            elif status == "paused":
                self.btn_pause.setText("继续")
                self.btn_pause.setIcon(icons.icon("play", COLORS["text_sub"], 16))
            elif status in ("crawling", "downloading"):
                self.btn_pause.setText("暂停")
                self.btn_pause.setIcon(icons.icon("pause", COLORS["text_sub"], 16))
                self.btn_pause.setEnabled(True)

    def on_images(self, task_id: int, count: int) -> None:
        if task_id != self.current_task_id:
            return
        task = db.get_task(task_id) or {}
        self.card_total.set_value(str(task.get("total", 0)))

    def on_log(self, task_id: int, level: str, message: str) -> None:
        if task_id != self.current_task_id:
            return
        prefix = {"error": "✕", "warn": "!", "info": "·"}.get(level, "·")
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {prefix} {message}")
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def on_finished(self, task_id: int, summary: Dict[str, Any]) -> None:
        if task_id != self.current_task_id:
            return
        status = summary.get("status", "done")
        if status == "done":
            toast(self, f"采集完成：成功下载 {summary.get('done', 0)} 张图片", "success")
        elif status == "error":
            toast(self, "任务出错，请查看日志", "error")
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.refresh_recent()

    # ---------- 最近任务 ----------
    def refresh_recent(self) -> None:
        tasks = db.list_tasks(8)
        ids = [t["id"] for t in tasks]
        if not hasattr(self, "_recent_ids") or self._recent_ids != ids:
            self._recent_ids = ids
            self._recent_widgets = {}
            self.table.setRowCount(len(tasks))
            for r, t in enumerate(tasks):
                self.table.setItem(r, 0, QTableWidgetItem(t.get("name", "")))
                self.table.setItem(r, 1, QTableWidgetItem(t.get("url", "")))
                badge = status_badge(t.get("status", "pending"))
                wrap = QWidget()
                lay = QHBoxLayout(wrap)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.addWidget(badge)
                lay.addStretch(1)
                self.table.setCellWidget(r, 2, wrap)
                self.table.setItem(r, 3, QTableWidgetItem(f"{t.get('total', 0)} / {t.get('done', 0)}"))
                self.table.setItem(r, 4, QTableWidgetItem((t.get("created_at") or "")[5:16]))
                self.table.setRowHeight(r, 38)
                self._recent_widgets[t["id"]] = {"badge": badge, "row": r}
        else:
            for t in tasks:
                info = self._recent_widgets.get(t["id"])
                if not info:
                    continue
                r = info["row"]
                render_badge(info["badge"], t.get("status", "pending"))
                item = self.table.item(r, 3)
                if item:
                    item.setText(f"{t.get('total', 0)} / {t.get('done', 0)}")

