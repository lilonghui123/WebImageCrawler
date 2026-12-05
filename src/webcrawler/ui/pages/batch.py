"""批量下载页：直接导入图片地址，专业多线程下载、限速、筛选与断点续传。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ..theme import COLORS
from ..utils import open_path
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, toast
from .base import Page

IMG_EXT = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "svg", "avif", "tiff"}


class BatchDownloadPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.task_id: int | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 24)
        root.setSpacing(14)

        header = PageHeader("批量下载", "粘贴图片直链或从文件导入，按队列批量下载")
        btn_dir = ghost_button("打开目录", "folder")
        btn_dir.clicked.connect(lambda: open_path(self.config.download_dir))
        btn_tasks_top = ghost_button("下载任务", "clock")
        btn_tasks_top.clicked.connect(lambda: self.request_navigate.emit(5))
        header.add_action(btn_tasks_top)
        header.add_action(btn_dir)
        root.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(16)

        left = QWidget()
        left.setFixedWidth(452)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(14)

        form = Card("下载列表")
        self.url_input = QPlainTextEdit()
        self.url_input.setPlaceholderText("https://example.com/a.jpg\nhttps://example.com/b.png\n每行一个图片地址")
        self.url_input.setFixedHeight(140)
        form.body.addWidget(self.url_input)
        row = QHBoxLayout()
        row.setSpacing(8)
        btn_import = ghost_button("从文件导入", "plus")
        btn_import.clicked.connect(self.import_file)
        btn_clear = ghost_button("清空", "trash")
        btn_clear.clicked.connect(self.url_input.clear)
        row.addWidget(btn_import)
        row.addWidget(btn_clear)
        row.addStretch(1)
        self.count_label = QLabel("0 个地址")
        self.count_label.setObjectName("Muted")
        row.addWidget(self.count_label)
        form.body.addLayout(row)
        self.url_input.textChanged.connect(self.update_count)
        lv.addWidget(form)

        dest = Card("保存与并发")
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)
        g.addWidget(QLabel("保存目录"), 0, 0)
        self.dir_edit = QLineEdit(str(self.config.download_dir))
        self.dir_edit.setCursorPosition(0)
        g.addWidget(self.dir_edit, 0, 1, 1, 2)
        btn_browse = ghost_button("", "folder")
        btn_browse.setFixedWidth(38)
        btn_browse.clicked.connect(self.browse_dir)
        g.addWidget(btn_browse, 0, 3)
        g.addWidget(QLabel("下载线程"), 1, 0)
        self.threads = QSpinBox()
        self.threads.setRange(1, 32)
        self.threads.setValue(int(self.config.get("max_concurrent") or 8))
        g.addWidget(self.threads, 1, 1)
        g.addWidget(QLabel("限速"), 1, 2)
        self.speed = QSpinBox()
        self.speed.setRange(0, 102400)
        self.speed.setSuffix(" KB/s")
        self.speed.setSpecialValueText("不限速")
        self.speed.setValue(int(self.config.get("speed_limit") or 0))
        g.addWidget(self.speed, 1, 3)
        dest.body.addLayout(g)
        self.chk_integrity = QCheckBox("校验图片完整性")
        self.chk_integrity.setChecked(bool(self.config.get("verify_integrity", True)))
        self.chk_dedupe = QCheckBox("相似图感知去重")
        self.chk_dedupe.setChecked(bool(self.config.get("perceptual_dedupe")))
        self.chk_retry = QCheckBox("失败自动重试")
        self.chk_retry.setChecked(bool(self.config.get("retries", 3)))
        flags = QGridLayout()
        flags.setHorizontalSpacing(10)
        flags.setVerticalSpacing(6)
        flags.addWidget(self.chk_integrity, 0, 0)
        flags.addWidget(self.chk_dedupe, 0, 1)
        flags.addWidget(self.chk_retry, 1, 0, 1, 2)
        dest.body.addLayout(flags)
        lv.addWidget(dest)

        filt = Card("图片质量筛选")
        g2 = QGridLayout()
        g2.setHorizontalSpacing(10)
        g2.addWidget(QLabel("最小宽度"), 0, 0)
        self.min_w = QSpinBox()
        self.min_w.setRange(0, 10000)
        self.min_w.setSuffix(" px")
        self.min_w.setValue(int(self.config.get("min_width") or 0))
        g2.addWidget(self.min_w, 0, 1)
        g2.addWidget(QLabel("最小高度"), 0, 2)
        self.min_h = QSpinBox()
        self.min_h.setRange(0, 10000)
        self.min_h.setSuffix(" px")
        self.min_h.setValue(int(self.config.get("min_height") or 0))
        g2.addWidget(self.min_h, 0, 3)
        g2.addWidget(QLabel("最小大小"), 1, 0)
        self.min_kb = QSpinBox()
        self.min_kb.setRange(0, 102400)
        self.min_kb.setSuffix(" KB")
        self.min_kb.setValue(int(self.config.get("min_size_kb") or 0))
        g2.addWidget(self.min_kb, 1, 1)
        g2.addWidget(QLabel("超时"), 1, 2)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 300)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(int(self.config.get("timeout") or 20))
        g2.addWidget(self.timeout, 1, 3)
        filt.body.addLayout(g2)
        tips = QLabel("支持 JPEG/PNG/WEBP/GIF/BMP/SVG；断点续传需服务器支持 Range；不会绕过网站验证")
        tips.setObjectName("Dim")
        tips.setWordWrap(True)
        filt.body.addWidget(tips)
        lv.addWidget(filt)

        btns = QHBoxLayout()
        self.btn_start = primary_button("开始下载", "download")
        self.btn_start.clicked.connect(self.start_download)
        self.btn_stop = ghost_button("停止", "stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_download)
        self.btn_tasks = ghost_button("下载任务", "clock")
        self.btn_tasks.clicked.connect(lambda: self.request_navigate.emit(5))
        btns.addWidget(self.btn_start, 2)
        btns.addWidget(self.btn_stop)
        btns.addWidget(self.btn_tasks)
        lv.addLayout(btns)
        lv.addStretch(1)
        body.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(14)
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.s_total = StatCard("队列图片", "0", "sheet", COLORS["accent"])
        self.s_done = StatCard("已下载", "0", "check", COLORS["success"])
        self.s_fail = StatCard("失败", "0", "close", COLORS["danger"])
        self.s_speed = StatCard("实时速度", "0", "download", COLORS["cyan"], "KB/s")
        for s in (self.s_total, self.s_done, self.s_fail, self.s_speed):
            s.setMinimumHeight(84)
            stats.addWidget(s)
        rv.addLayout(stats)

        prog = Card("下载进度", "任务与界面分离，可随时切换到其他页面")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(10)
        prog.body.addWidget(self.progress)
        self.progress_info = QLabel("等待开始")
        self.progress_info.setObjectName("Muted")
        prog.body.addWidget(self.progress_info)
        rv.addWidget(prog)

        log_card = Card("下载日志")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setStyleSheet(
            f"background:{COLORS['bg_alt']};border:1px solid {COLORS['border']};border-radius:8px;"
            f"font-size:12px;color:{COLORS['text_sub']};"
        )
        log_card.body.addWidget(self.log_view)
        rv.addWidget(log_card, 1)
        body.addWidget(right, 1)
        root.addLayout(body, 1)

        self.manager.log.connect(self.on_log)
        self.manager.progress.connect(self.on_progress)
        self.manager.finished.connect(self.on_finished)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self.refresh_speed)
        self._tick.start(900)
        self.update_count()

    # ---------- 表单 ----------
    def update_count(self) -> None:
        count = len(self.urls())
        self.count_label.setText(f"{count} 个地址")

    def urls(self) -> List[str]:
        return [l.strip() for l in self.url_input.toPlainText().splitlines() if l.strip()]

    def browse_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", self.dir_edit.text())
        if path:
            self.dir_edit.setText(path)

    def import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入地址列表", str(self.config.download_dir),
                                              "文本文件 (*.txt *.csv);;所有文件 (*.*)")
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8", errors="ignore")
        except Exception as exc:
            toast(self, f"读取失败：{exc}", "error")
            return
        existing = self.url_input.toPlainText().strip()
        self.url_input.setPlainText((existing + "\n" + text).strip())
        toast(self, f"已导入 {len(text.splitlines())} 行", "success")

    def start_download(self) -> None:
        urls = []
        for line in self.urls():
            if not line.lower().startswith(("http://", "https://")):
                continue
            ext = Path(urlparse(line).path).suffix.lstrip(".").lower()
            if ext and ext not in IMG_EXT:
                continue
            urls.append(line)
        if not urls:
            toast(self, "没有可下载的图片地址（需以 http/https 开头）", "warn")
            return
        save_dir = self.dir_edit.text().strip() or str(self.config.download_dir)
        settings = self.config.as_dict()
        settings.update({
            "max_concurrent": self.threads.value(),
            "speed_limit": self.speed.value(),
            "verify_integrity": self.chk_integrity.isChecked(),
            "perceptual_dedupe": self.chk_dedupe.isChecked(),
            "min_width": self.min_w.value(),
            "min_height": self.min_h.value(),
            "min_size_kb": self.min_kb.value(),
            "timeout": self.timeout.value(),
            "render_js": False,
            "pagination": False,
        })
        try:
            task_id = self.manager.create_task(
                urls, name=f"批量下载 · {time.strftime('%m-%d %H:%M')}", settings=settings, save_dir=save_dir
            )
            db.update_task(task_id, kind="batch")
            items = []
            for u in urls:
                ext = Path(urlparse(u).path).suffix.lstrip(".").lower()
                items.append({"url": u, "filename": Path(urlparse(u).path).name, "fmt": ext})
            added = db.add_images(task_id, items)
        except Exception as exc:
            toast(self, f"创建下载任务失败：{exc}", "error")
            return
        self.task_id = task_id
        self.log_view.clear()
        self.progress.setValue(0)
        self.progress_info.setText(f"已加入 {added} 个图片地址")
        self.manager.start(task_id, mode="download")
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        toast(self, f"下载已开始，共 {added} 张，线程 {self.threads.value()}", "info")

    def stop_download(self) -> None:
        if self.task_id:
            self.manager.stop(self.task_id)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        toast(self, "已停止下载", "warn")

    # ---------- 事件 ----------
    def on_log(self, task_id: int, level: str, message: str) -> None:
        if task_id != self.task_id:
            return
        mark = {"error": "✕", "warn": "!", "info": "·"}.get(level, "·")
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {mark} {message}")
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def on_progress(self, snap: Dict[str, Any]) -> None:
        if snap.get("task_id") != self.task_id:
            return
        total = snap.get("total", 0)
        done = snap.get("done", 0)
        failed = snap.get("failed", 0)
        skipped = snap.get("skipped", 0)
        self.s_total.set_value(str(total))
        self.s_done.set_value(str(done))
        self.s_fail.set_value(str(failed + skipped))
        finished = done + failed + skipped
        self.progress.setValue(int(finished * 100 / total) if total else 0)
        self.progress_info.setText(
            f"已处理 {finished} / {total}  ·  成功 {done}  ·  失败 {failed}  ·  跳过 {skipped}"
            f"  ·  速度 {snap.get('speed', 0) / 1024:.0f} KB/s"
        )

    def refresh_speed(self) -> None:
        snap = self.manager.active_progress()
        if snap.get("task_id") == self.task_id:
            self.s_speed.set_value(f"{snap.get('speed', 0) / 1024:.0f}")

    def on_finished(self, task_id: int, summary: Dict[str, Any]) -> None:
        if task_id != self.task_id:
            return
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        status = summary.get("status")
        if status == "done":
            toast(self, f"批量下载完成：{summary.get('done', 0)} 张", "success")
        elif status == "error":
            toast(self, "下载任务出错，请查看日志", "error")
        self.progress_info.setText(
            f"任务结束：成功 {summary.get('done', 0)}，失败 {summary.get('failed', 0)}，"
            f"跳过 {summary.get('skipped', 0)}"
        )
