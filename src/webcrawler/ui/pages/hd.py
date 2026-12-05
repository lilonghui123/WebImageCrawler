"""V3 高清图片识别：网页结构分析、原图/缩略图关联、背景图与格式报告、高清资产库。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...config import Config
from ...crawler.fetcher import PageFetcher
from ...crawler.parser import analyze_structure, extract_images
from ...db import db
from ..theme import COLORS
from ..utils import human_size
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, toast
from .base import ScrollPage
from .preview import PreviewDialog


class AnalyzeWorker(QThread):
    done = Signal(dict, list)
    failed = Signal(str)

    def __init__(self, settings: Dict[str, Any], url: str, render: bool, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.url = url
        self.render = render

    def run(self) -> None:
        fetcher = PageFetcher(self.settings)
        try:
            html, final = fetcher.fetch_html(self.url, render=self.render)
            st = analyze_structure(html, final)
            cands = extract_images(html, final)
            rows = []
            for c in cands[:500]:
                rows.append({
                    "url": c.url,
                    "original_url": c.original_url or c.url,
                    "thumb_url": c.thumb_url,
                    "fmt": c.fmt,
                    "source": c.source,
                    "width": c.width,
                    "height": c.height,
                    "alt": c.alt,
                })
            self.done.emit({**st.report(), "final_url": final, "html_len": len(html)}, rows)
        except Exception as exc:
            self.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            try:
                fetcher.close()
            except Exception:
                pass


class HDPage(ScrollPage):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config
        self.manager = manager
        self._worker: AnalyzeWorker | None = None
        self._rows: List[Dict[str, Any]] = []

        header = PageHeader("高清图片识别", "分析网页结构，自动识别原图、缩略图、背景图、懒加载与格式分布")
        btn_hd = ghost_button("高清资源库", "spark")
        btn_hd.clicked.connect(self.load_hd)
        header.add_action(btn_hd)
        self.add(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.card_hd = StatCard("高清图片", "0", "spark", COLORS["cyan"])
        self.card_found = StatCard("已发现图片", "0", "image", COLORS["accent"])
        self.card_dup = StatCard("重复图片", "0", "sheet", COLORS["danger"])
        self.card_scored = StatCard("已评分图片", "0", "check", COLORS["success"])
        for c in (self.card_hd, self.card_found, self.card_dup, self.card_scored):
            c.setMinimumHeight(80)
            stats.addWidget(c)
        self.addLayout(stats)

        box = Card("网页结构分析", "输入网址后分析 DOM：原图地址、缩略图、背景图、懒加载、分页与格式")
        row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://example.com/gallery")
        self.url.setMinimumHeight(38)
        self.url.returnPressed.connect(self.analyze)
        row.addWidget(self.url, 1)
        self.btn = primary_button("开始分析", "search")
        self.btn.setMinimumHeight(38)
        self.btn.clicked.connect(self.analyze)
        row.addWidget(self.btn)
        btn_task = ghost_button("直接采集此页", "download")
        btn_task.clicked.connect(self.create_task)
        row.addWidget(btn_task)
        box.body.addLayout(row)

        info_row = QHBoxLayout()
        info_row.addWidget(QLabel("分析建议"))
        self.advice = QLabel("等待分析")
        self.advice.setStyleSheet(f"color:{COLORS['cyan']};")
        info_row.addWidget(self.advice, 1)
        self.count_label = QLabel("原图 0 · 缩略图 0 · 背景图 0")
        self.count_label.setObjectName("Muted")
        info_row.addWidget(self.count_label)
        box.body.addLayout(info_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["类型", "图片地址", "原图地址", "缩略图", "格式", "尺寸"])
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.Stretch)
        header_view.setSectionResizeMode(3, QHeaderView.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(300)
        box.body.addWidget(self.table)
        self.add(box, 1)

        report_box = Card("结构分析报告", "可复制的 JSON 报告，包含格式分布与采集建议")
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(180)
        self.report.setPlaceholderText("分析完成后在这里显示报告")
        report_box.body.addWidget(self.report)
        self.add(report_box)

        hd_box = Card("高清资源库", "按分辨率与质量评分筛选的高清图片，双击查看大图")
        self.hd_label = QLabel("0 张高清图片")
        self.hd_label.setObjectName("Muted")
        hd_box.add_header_widget(self.hd_label)
        self.hd_table = QTableWidget(0, 5)
        self.hd_table.setHorizontalHeaderLabels(["文件名", "分辨率", "大小", "质量分", "来源域名"])
        for i in range(5):
            self.hd_table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
        self.hd_table.verticalHeader().setVisible(False)
        self.hd_table.setMinimumHeight(220)
        self.hd_table.cellDoubleClicked.connect(self.open_hd)
        hd_box.body.addWidget(self.hd_table)
        self.add(hd_box)

        self.refresh_totals()
        self.load_hd()

    def refresh_totals(self) -> None:
        t = db.v3_totals() if hasattr(db, "v3_totals") else db.totals()
        self.card_hd.set_value(str(t.get("hd", 0)))
        self.card_found.set_value(str(t.get("found", 0)))
        self.card_dup.set_value(str(t.get("duplicates", 0)))
        try:
            scored = db.count_images(status="done", min_quality=0.01)
        except Exception:
            scored = 0
        self.card_scored.set_value(str(scored))

    def analyze(self) -> None:
        url = self.url.text().strip()
        if not url:
            toast(self, "请先输入网页地址", "warn")
            return
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
            self.url.setText(url)
        if self._worker and self._worker.isRunning():
            toast(self, "正在分析，请稍候", "info")
            return
        settings = self.config.as_dict()
        render = bool(settings.get("render_js"))
        self.btn.setEnabled(False)
        self.btn.setText("分析中…")
        self.advice.setText("正在抓取并分析页面结构…")
        self._worker = AnalyzeWorker(settings, url, render, self)
        self._worker.done.connect(self.on_done)
        self._worker.failed.connect(self.on_failed)
        self._worker.start()

    def on_done(self, report: Dict[str, Any], rows: List[Dict[str, Any]]) -> None:
        self.btn.setEnabled(True)
        self.btn.setText("开始分析")
        self._rows = rows
        self.advice.setText(report.get("recommendation", ""))
        self.count_label.setText(
            f"原图 {report.get('original_count', 0)} · 缩略图 {report.get('thumb_count', 0)}"
            f" · 背景图 {report.get('background_count', 0)} · 共 {len(rows)} 条"
        )
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(r.get("source") or "img"))
            self.table.setItem(i, 1, QTableWidgetItem(r.get("url") or ""))
            self.table.setItem(i, 2, QTableWidgetItem(r.get("original_url") or ""))
            self.table.setItem(i, 3, QTableWidgetItem(r.get("thumb_url") or ""))
            self.table.setItem(i, 4, QTableWidgetItem(str(r.get("fmt") or "").upper()))
            self.table.setItem(i, 5, QTableWidgetItem(
                f"{r.get('width') or 0}×{r.get('height') or 0}" if (r.get("width") or r.get("height")) else "未知"
            ))
        self.report.setPlainText(json.dumps(report, ensure_ascii=False, indent=2))
        toast(self, f"分析完成：发现 {len(rows)} 个图片候选", "success")

    def on_failed(self, message: str) -> None:
        self.btn.setEnabled(True)
        self.btn.setText("开始分析")
        self.advice.setText("分析失败")
        self.report.setPlainText(f"分析失败：{message}")
        toast(self, f"分析失败：{message}", "error")

    def create_task(self) -> None:
        url = self.url.text().strip()
        if not url:
            toast(self, "请先输入网页地址", "warn")
            return
        task_id = self.manager.create_task([url], name=f"高清采集 {url.split('//')[-1][:28]}")
        self.manager.start(task_id, mode="full")
        toast(self, "已创建采集任务，正在识别原图与高清资源", "success")
        self.request_navigate.emit(6)

    def load_hd(self) -> None:
        try:
            rows = db.search_images(hd_only=True, status="done", limit=200, order="quality_score DESC, id DESC")
        except Exception:
            rows = []
        self.hd_label.setText(f"{len(rows)} 张高清图片")
        self.hd_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.hd_table.setItem(i, 0, QTableWidgetItem(r.get("filename") or Path(r.get("path") or "").name))
            self.hd_table.setItem(i, 1, QTableWidgetItem(f"{r.get('width') or 0}×{r.get('height') or 0}"))
            self.hd_table.setItem(i, 2, QTableWidgetItem(human_size(r.get("size") or 0)))
            self.hd_table.setItem(i, 3, QTableWidgetItem(f"{float(r.get('quality_score') or 0):.0f}"))
            self.hd_table.setItem(i, 4, QTableWidgetItem(r.get("domain") or ""))
        self._hd_rows = rows

    def open_hd(self, row: int, _col: int) -> None:
        rows = getattr(self, "_hd_rows", [])
        if 0 <= row < len(rows):
            PreviewDialog(rows, row, parent=self).exec()
