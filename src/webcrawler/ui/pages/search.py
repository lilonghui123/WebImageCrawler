"""V3 图片搜索中心：关键词 / 内容 / 尺寸 / 格式 / 来源 / 日期 / 标签 / AI 分类 / 相似度。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services import semantic
from ..theme import COLORS
from ..utils import human_size
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, toast
from .base import Page
from .preview import PreviewDialog

PAGE_SIZE = 36


class SearchPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._rows: List[Dict[str, Any]] = []
        self.page = 0
        self.total = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)
        root.addWidget(PageHeader("图片搜索", "文字搜图 / 分类 / 尺寸 / 来源 / 标签多维检索，双击查看高清大图"))

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.card_results = StatCard("匹配结果", "0", "search", COLORS["accent"])
        self.card_hd = StatCard("其中高清", "0", "spark", COLORS["cyan"])
        self.card_avg = StatCard("平均质量分", "0", "check", COLORS["success"])
        for c in (self.card_results, self.card_hd, self.card_avg):
            c.setMinimumHeight(78)
            stats.addWidget(c)
        root.addLayout(stats)

        box = Card("搜索条件", "支持自然语言描述，如「蓝色汽车」「办公用品」「风景照片」")
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.query = QLineEdit()
        self.query.setPlaceholderText("输入关键词或图像描述，例如：蓝色汽车 / 电脑硬件 / 动物")
        self.query.setMinimumHeight(38)
        self.query.returnPressed.connect(self.do_search)
        row1.addWidget(self.query, 3)
        self.category = QComboBox()
        self.category.addItem("全部分类", "")
        for cat in db.category_counts():
            self.category.addItem(f"{cat.get('cat') or '未分类'}（{cat['c']}）", cat.get("cat") or "未分类")
        row1.addWidget(self.category)
        self.fmt = QComboBox()
        self.fmt.addItem("全部格式", "")
        for f in db.format_counts():
            self.fmt.addItem(str(f["fmt"]).upper(), f["fmt"])
        row1.addWidget(self.fmt)
        self.sort = QComboBox()
        for label, val in (("相关度", "relevance"), ("质量分", "quality"), ("文件大小", "size"), ("最新采集", "new")):
            self.sort.addItem(label, val)
        row1.addWidget(self.sort)
        btn = primary_button("搜索", "search")
        btn.setMinimumHeight(38)
        btn.clicked.connect(self.do_search)
        row1.addWidget(btn)
        box.body.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("来源"))
        self.domain = QLineEdit()
        self.domain.setPlaceholderText("域名，如 example.com")
        self.domain.setClearButtonEnabled(True)
        row2.addWidget(self.domain, 1)
        row2.addWidget(QLabel("标签"))
        self.tag = QLineEdit()
        self.tag.setPlaceholderText("标签名")
        row2.addWidget(self.tag, 1)
        row2.addWidget(QLabel("最小宽"))
        self.min_w = QSpinBox()
        self.min_w.setRange(0, 20000)
        self.min_w.setSingleStep(100)
        self.min_w.setSpecialValueText("不限")
        row2.addWidget(self.min_w)
        row2.addWidget(QLabel("质量≥"))
        self.min_q = QDoubleSpinBox()
        self.min_q.setRange(0, 100)
        self.min_q.setDecimals(0)
        self.min_q.setSpecialValueText("不限")
        row2.addWidget(self.min_q)
        self.hd_only = QCheckBox("仅高清")
        self.hd_only.setChecked(False)
        row2.addWidget(self.hd_only)
        btn_reset = ghost_button("重置", "refresh")
        btn_reset.clicked.connect(self.reset)
        row2.addWidget(btn_reset)
        box.body.addLayout(row2)
        root.addWidget(box)

        result_box = Card("结果", "瀑布网格预览，双击查看大图")
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        result_box.body.addWidget(self.grid_host)
        self.empty = QLabel("输入关键词后点击搜索，或直接浏览全部已下载图片")
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(160)
        result_box.body.addWidget(self.empty)

        nav = QHBoxLayout()
        self.btn_prev = ghost_button("上一页", "play")
        self.btn_prev.clicked.connect(lambda: self.turn(-1))
        self.page_label = QLabel("第 1 页")
        self.page_label.setObjectName("Muted")
        self.page_label.setAlignment(Qt.AlignCenter)
        self.btn_next = ghost_button("下一页", "play")
        self.btn_next.clicked.connect(lambda: self.turn(1))
        nav.addStretch(1)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.page_label)
        nav.addWidget(self.btn_next)
        nav.addStretch(1)
        result_box.body.addLayout(nav)
        root.addWidget(result_box, 1)

        self.do_search()

    # ---------- 查询 ----------
    def _filters(self) -> Dict[str, Any]:
        return {
            "category": self.category.currentData() or "",
            "fmt": self.fmt.currentData() or "",
            "domain": self.domain.text().strip(),
            "tag": self.tag.text().strip(),
            "min_width": self.min_w.value(),
            "hd_only": self.hd_only.isChecked(),
            "min_quality": float(self.min_q.value()),
        }

    def do_search(self) -> None:
        self.page = 0
        self.reload()

    def reset(self) -> None:
        self.query.clear()
        self.domain.clear()
        self.tag.clear()
        self.min_w.setValue(0)
        self.min_q.setValue(0)
        self.hd_only.setChecked(False)
        self.category.setCurrentIndex(0)
        self.fmt.setCurrentIndex(0)
        self.sort.setCurrentIndex(0)
        self.do_search()

    def reload(self) -> None:
        q = self.query.text().strip()
        filters = self._filters()
        sort = self.sort.currentData()
        try:
            if q:
                rows = semantic.search(db, q, filters, limit=500, offset=0, sort=sort)
                self.total = len(rows)
                self._rows = rows[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
            else:
                self.total = db.count_images(status="done", **filters)
                order = "id DESC" if sort in ("relevance", "new") else ("quality_score DESC" if sort == "quality" else "size DESC")
                self._rows = db.search_images(status="done", order=order, limit=PAGE_SIZE,
                                              offset=self.page * PAGE_SIZE, **filters)
        except Exception as exc:
            toast(self, f"搜索失败：{exc}", "error")
            self._rows, self.total = [], 0
        self.render()

    def render(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        hd = sum(1 for r in self._rows if r.get("is_hd"))
        scores = [float(r.get("quality_score") or 0) for r in self._rows if r.get("quality_score") is not None]
        self.card_results.set_value(str(self.total))
        self.card_hd.set_value(str(hd))
        self.card_avg.set_value(f"{sum(scores) / len(scores):.0f}" if scores else "0")
        self.empty.setVisible(not self._rows)
        for i, row in enumerate(self._rows):
            self.grid.addWidget(self.tile(row), i // 6, i % 6)
        pages = max(1, (self.total + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(self.page, pages - 1)
        self.page_label.setText(f"第 {self.page + 1} / {pages} 页 · 共 {self.total} 张")
        self.btn_prev.setEnabled(self.page > 0)
        self.btn_next.setEnabled(self.page + 1 < pages)

    def tile(self, row: Dict[str, Any]) -> QWidget:
        card = QWidget()
        card.setCursor(Qt.PointingHandCursor)
        card.setStyleSheet(
            f"QWidget{{background:{COLORS['card_soft']};border:1px solid {COLORS['border']};border-radius:9px;}}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        pic = QLabel()
        pic.setFixedHeight(108)
        pic.setAlignment(Qt.AlignCenter)
        path = row.get("path") or ""
        pm = QPixmap(path) if path and Path(path).exists() else QPixmap()
        if pm.isNull():
            pic.setText("无预览")
            pic.setObjectName("Dim")
        else:
            pic.setPixmap(pm.scaled(200, 108, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(pic)
        name = QLabel(row.get("filename") or Path(path).name or "未命名")
        name.setStyleSheet("font-size:11px; font-weight:600;")
        name.setToolTip(name.text())
        lay.addWidget(name)
        info = QLabel(
            f"{row.get('width') or 0}×{row.get('height') or 0} · {human_size(row.get('size') or 0)}"
            f"{' · HD' if row.get('is_hd') else ''}"
        )
        info.setObjectName("Dim")
        info.setStyleSheet("font-size:10px;")
        lay.addWidget(info)
        card.mouseDoubleClickEvent = lambda _e, r=row: self.open_preview(r)
        return card

    def open_preview(self, row: Dict[str, Any]) -> None:
        try:
            idx = self._rows.index(row)
        except ValueError:
            idx = 0
        PreviewDialog(self._rows, idx, on_download=self._download, parent=self).exec()

    def _download(self, rows: List[Dict[str, Any]]) -> None:
        ids = [int(r["id"]) for r in rows if r.get("id")]
        task_id = self.manager.create_task(
            [str(r.get("page_url") or r.get("url") or "") for r in rows[:1]] or ["https://example.com"],
            name=f"图片搜索补下载 {time.strftime('%m%d-%H%M')}",
        )
        db.update_task(task_id, status="ready")
        self.manager.start(task_id, mode="download", only_ids=ids)
        toast(self, f"已加入下载队列：{len(ids)} 张", "info")

    def turn(self, delta: int) -> None:
        pages = max(1, (self.total + PAGE_SIZE - 1) // PAGE_SIZE)
        new_page = max(0, min(self.page + delta, pages - 1))
        if new_page != self.page:
            self.page = new_page
            self.reload()
