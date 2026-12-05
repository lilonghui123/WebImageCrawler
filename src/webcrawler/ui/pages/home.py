"""数据总览：8 项核心指标 + 趋势图 + 占比 + 快速采集 + 实时任务与日志。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
from ..charts import DonutChart, MiniBars, TrendChart
from ..theme import COLORS
from ..utils import human_size, human_speed, open_path
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, render_badge, status_badge, toast
from .base import ScrollPage


class HomePage(ScrollPage):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config
        self.manager = manager
        self.current_task_id: Optional[int] = None
        self._rules: List[Dict[str, Any]] = []

        # ---------- 页头 ----------
        header = PageHeader("首页仪表盘", "采集、识别、下载与图片资产的全局实时状态")
        btn_dir = ghost_button("打开下载目录", "folder")
        btn_dir.clicked.connect(lambda: open_path(self.config.download_dir))
        header.add_action(btn_dir)
        btn_refresh = ghost_button("刷新统计", "refresh")
        btn_refresh.clicked.connect(self.refresh_all)
        header.add_action(btn_refresh)
        self.add(header)

        # ---------- 10 项 V3 统计 ----------
        grid = QGridLayout()
        grid.setSpacing(12)
        self.card_sites = StatCard("累计采集网站", "0", "globe", COLORS["accent"])
        self.card_pages = StatCard("累计采集网页", "0", "globe", COLORS["accent"])
        self.card_found = StatCard("累计发现图片", "0", "image", COLORS["cyan"])
        self.card_hd = StatCard("高清图片", "0", "spark", COLORS["cyan"])
        self.card_dup = StatCard("重复图片", "0", "sheet", COLORS["danger"])
        self.card_downloaded = StatCard("累计下载图片", "0", "check", COLORS["success"])
        self.card_today_found = StatCard("今日新增图片", "0", "spark", COLORS["purple"])
        self.card_speed = StatCard("当前下载速度", "0", "download", COLORS["cyan"], "KB/s")
        self.card_running = StatCard("当前活动任务", "0", "play", COLORS["warn"])
        self.card_disk = StatCard("磁盘占用空间", "0", "folder", COLORS["purple"], "MB")
        cards = [self.card_sites, self.card_pages, self.card_found, self.card_hd, self.card_dup,
                 self.card_downloaded, self.card_today_found, self.card_speed, self.card_running, self.card_disk]
        for i, card in enumerate(cards):
            card.setMinimumHeight(84)
            grid.addWidget(card, i // 5, i % 5)
        self.addLayout(grid)
        self.card_found.clicked.connect(lambda: self.request_navigate.emit(5))
        self.card_hd.clicked.connect(lambda: self.request_navigate.emit(2))
        self.card_dup.clicked.connect(lambda: self.request_navigate.emit(5))
        self.card_downloaded.clicked.connect(lambda: self.request_navigate.emit(5))
        self.card_running.clicked.connect(lambda: self.request_navigate.emit(6))

        # ---------- 快速采集 ----------
        hero = Card("快速采集", "输入网页地址直接开始；复杂采集可前往「网页采集」")
        row = QHBoxLayout()
        row.setSpacing(10)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://example.com/gallery  输入要采集的网页地址")
        self.url_edit.setMinimumHeight(42)
        self.url_edit.returnPressed.connect(self.start_crawl)
        row.addWidget(self.url_edit, 1)
        self.btn_start = primary_button("开始采集", "download")
        self.btn_start.setMinimumHeight(42)
        self.btn_start.setMinimumWidth(118)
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
        opts.setSpacing(12)
        opts.addWidget(QLabel("采集规则"))
        self.rule_combo = QComboBox()
        self.rule_combo.setMinimumWidth(170)
        self.rule_combo.currentIndexChanged.connect(self._on_rule_changed)
        opts.addWidget(self.rule_combo)
        opts.addWidget(QLabel("保存目录"))
        self.dir_edit = QLineEdit(str(self.config.download_dir))
        self.dir_edit.setReadOnly(True)
        self.dir_edit.setCursorPosition(0)
        opts.addWidget(self.dir_edit, 2)
        btn_browse = ghost_button("浏览", "folder")
        btn_browse.clicked.connect(self.browse_dir)
        opts.addWidget(btn_browse)
        opts.addWidget(QLabel("深度"))
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 5)
        self.depth_spin.setValue(int(self.config.get("depth") or 0))
        self.depth_spin.setFixedWidth(58)
        opts.addWidget(self.depth_spin)
        opts.addWidget(QLabel("并发"))
        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 32)
        self.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        self.conc_spin.setFixedWidth(58)
        opts.addWidget(self.conc_spin)
        hero.body.addLayout(opts)

        flags = QHBoxLayout()
        flags.setSpacing(16)
        self.chk_render = QCheckBox("JavaScript 渲染")
        self.chk_render.setChecked(bool(self.config.get("render_js")))
        self.chk_lazy = QCheckBox("懒加载滚动")
        self.chk_lazy.setChecked(True)
        self.chk_page = QCheckBox("自动翻页")
        self.chk_page.setChecked(bool(self.config.get("pagination")))
        self.chk_infinite = QCheckBox("无限滚动")
        self.chk_infinite.setChecked(bool(self.config.get("infinite_scroll")))
        self.chk_ai = QCheckBox("下载后 AI 识别")
        self.chk_ai.setChecked(bool(self.config.get("ai_auto")))
        self.chk_auto_dl = QCheckBox("采集后自动下载")
        self.chk_auto_dl.setChecked(True)
        for w in (self.chk_render, self.chk_lazy, self.chk_page, self.chk_infinite, self.chk_ai, self.chk_auto_dl):
            flags.addWidget(w)
        flags.addStretch(1)
        hero.body.addLayout(flags)
        tip = QLabel("仅采集您有权访问和使用的公开图片；软件遵循 robots.txt，不绕过验证码或登录验证")
        tip.setObjectName("Dim")
        hero.body.addWidget(tip)
        self.add(hero)

        # ---------- 趋势 ----------
        trend_card = Card("近 7 日趋势", "每日发现的图片与成功下载数量")
        self.trend = TrendChart()
        trend_card.body.addWidget(self.trend)
        self.add(trend_card)

        # ---------- 占比 ----------
        share = QHBoxLayout()
        share.setSpacing(12)
        fmt_card = Card("图片格式占比", "按已下载文件的真实格式统计")
        self.fmt_chart = DonutChart()
        fmt_card.body.addWidget(self.fmt_chart)
        share.addWidget(fmt_card, 1)
        cat_card = Card("图片分类占比", "AI 或本地规则识别后的分类结果")
        self.cat_chart = MiniBars()
        cat_card.body.addWidget(self.cat_chart)
        self.rate_label = QLabel("下载成功率 -")
        self.rate_label.setObjectName("Muted")
        cat_card.body.addWidget(self.rate_label)
        share.addWidget(cat_card, 1)
        self.addLayout(share)

        # ---------- 当前任务 ----------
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
        recent = Card("最近采集任务", "双击任意一行可进入下载任务页")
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
        self.table.horizontalHeader().resizeSection(2, 100)
        self.table.horizontalHeader().resizeSection(3, 130)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(lambda r, c: self.request_navigate.emit(6))
        recent.body.addWidget(self.table)
        more = ghost_button("查看全部任务", "download")
        more.clicked.connect(lambda: self.request_navigate.emit(6))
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
        self.refresh_rules()
        self.refresh_all()

    # ---------- 数据 ----------
    def refresh_rules(self) -> None:
        self._rules = db.list_rules()
        current = self.rule_combo.currentData()
        self.rule_combo.blockSignals(True)
        self.rule_combo.clear()
        self.rule_combo.addItem("自动匹配（按域名）", -1)
        for rule in self._rules:
            self.rule_combo.addItem(rule["name"], rule["id"])
        idx = self.rule_combo.findData(current if current is not None else -1)
        self.rule_combo.setCurrentIndex(max(0, idx))
        self.rule_combo.blockSignals(False)

    def _selected_rule(self) -> Dict[str, Any]:
        rid = self.rule_combo.currentData()
        if rid in (-1, None):
            return {}
        return next((r for r in self._rules if r["id"] == rid), {})

    def _on_rule_changed(self) -> None:
        rule = self._selected_rule()
        cfg = rule.get("config") or {}
        if not rule:
            return
        if "depth" in cfg:
            self.depth_spin.setValue(int(cfg["depth"]))
        self.chk_render.setChecked(bool(cfg.get("render_js", self.chk_render.isChecked())))
        self.chk_page.setChecked(bool(cfg.get("pagination", self.chk_page.isChecked())))
        self.chk_infinite.setChecked(bool(cfg.get("infinite_scroll", False)))

    def refresh_all(self) -> None:
        totals = db.v3_totals() if hasattr(db, "v3_totals") else db.totals()
        snap = self.manager.active_progress()
        running = self.manager.running_count()
        self.card_sites.set_value(str(totals.get("sites", 0)))
        self.card_pages.set_value(str(totals["pages"]))
        self.card_found.set_value(str(totals["found"]))
        self.card_hd.set_value(str(totals.get("hd", 0)))
        self.card_dup.set_value(str(totals.get("duplicates", 0)))
        self.card_downloaded.set_value(str(totals["downloaded"]))
        self.card_today_found.set_value(str(totals.get("today_found", 0)))
        bytes_done = totals["bytes"]
        if bytes_done >= 1024 ** 3:
            self.card_disk.set_value(f"{bytes_done / 1024 ** 3:.2f}")
            self.card_disk.set_suffix("GB")
        else:
            self.card_disk.set_value(f"{bytes_done / 1024 ** 2:.1f}")
            self.card_disk.set_suffix("MB")
        if running:
            self.card_speed.set_value(f"{snap.get('speed', 0) / 1024:.0f}")
        else:
            self.card_speed.set_value("0")

        # 7 日趋势
        days = db.daily_stats(7)
        by_day = {d["day"]: d for d in days}
        labels, found, downloaded = [], [], []
        for i in range(6, -1, -1):
            day = time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400))
            entry = by_day.get(day, {})
            labels.append(day[5:])
            found.append(int(entry.get("found") or 0))
            downloaded.append(int(entry.get("downloaded") or 0))
        self.trend.set_data(labels, [("发现图片", COLORS["cyan"], found), ("下载图片", COLORS["success"], downloaded)])

        palette = [COLORS["accent"], COLORS["cyan"], COLORS["success"], COLORS["warn"], COLORS["purple"], COLORS["danger"]]
        fmts = db.format_counts()
        self.fmt_chart.set_data([
            (str(f["fmt"]).upper(), f["c"], palette[i % len(palette)]) for i, f in enumerate(fmts[:6])
        ])
        cats = db.category_counts()
        self.cat_chart.set_data([(str(c["cat"]), c["c"]) for c in cats])
        rate = db.success_rate()
        self.rate_label.setText(
            f"下载成功率 {rate['rate']:.1f}%  ·  成功 {rate['ok']}  ·  失败 {rate['failed']}"
        )
        self.refresh_recent()

    # ---------- 操作 ----------
    def browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", str(self.config.download_dir))
        if path:
            self.dir_edit.setText(path)

    def start_crawl(self) -> None:
        from ..utils import normalize_url_input

        url = normalize_url_input(self.url_edit.text().strip())
        if not url:
            toast(self, "请输入有效的网页地址，例如 https://example.com", "warn")
            self.url_edit.setFocus()
            return
        if self.manager.running_count() >= int(self.config.get("max_parallel_tasks") or 2) + 4:
            toast(self, "同时运行的任务过多，请先在下载任务中暂停或停止部分任务", "warn")
            return
        settings = self.config.as_dict()
        rule = self._selected_rule()
        if not rule:
            rule = db.match_rule(url) or {}
        if rule:
            settings["rule"] = rule.get("config") or {}
            if rule.get("id"):
                db.touch_rule(rule["id"])
        settings.update({
            "depth": self.depth_spin.value(),
            "max_concurrent": self.conc_spin.value(),
            "download_dir": self.dir_edit.text(),
            "render_js": self.chk_render.isChecked(),
            "lazy_scroll": int(self.config.get("lazy_scroll") or 6) if self.chk_lazy.isChecked() else 0,
            "pagination": self.chk_page.isChecked(),
            "infinite_scroll": self.chk_infinite.isChecked(),
            "ai_auto": self.chk_ai.isChecked(),
        })
        try:
            task_id = self.manager.create_task(
                [url], settings=settings, save_dir=self.dir_edit.text(), depth=self.depth_spin.value()
            )
        except Exception as exc:
            toast(self, f"创建任务失败：{exc}", "error")
            return
        self.current_task_id = task_id
        task = db.get_task(task_id) or {}
        self.task_name_label.setText(task.get("name", ""))
        render_badge(self.status_badge, "crawling")
        self.progress.setValue(0)
        self.log_view.clear()
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] 任务已创建：{url}")
        self.manager.start(task_id, mode="full" if self.chk_auto_dl.isChecked() else "crawl")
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
                toast(self, "已暂停（正在下载的分块会完成）", "warn")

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
        finished = done + failed + skipped
        pct = int(finished * 100 / total) if total else 0
        self.progress.setValue(pct)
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
        self.card_running.set_value(str(self.manager.running_count()))
        if int(time.time()) % 10 == 0:
            totals = db.v3_totals() if hasattr(db, "v3_totals") else db.totals()
            self.card_downloaded.set_value(str(totals["downloaded"]))
            self.card_today_found.set_value(str(totals.get("today_found", 0)))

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
        self.card_found.set_value(str(db.totals()["found"]))
        self.progress_info.setText(f"已发现 {task.get('total', 0)} 张图片，准备下载…")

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
        self.refresh_all()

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
                render_badge(info["badge"], t.get("status", "pending"))
                item = self.table.item(info["row"], 3)
                if item:
                    item.setText(f"{t.get('total', 0)} / {t.get('done', 0)}")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_rules()
        self.refresh_all()
