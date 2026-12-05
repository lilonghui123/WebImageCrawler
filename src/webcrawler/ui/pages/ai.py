"""智能图片识别页：AI/本地分类、关键词与描述生成、相似图检测。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.analysis import CATEGORIES, ImageAnalyzer, best_of, group_similar
from ...services import semantic
from ..theme import COLORS
from ..widgets import Card, PageHeader, StatCard, ghost_button, primary_button, toast
from .base import Page


class AnalyzeWorker(QThread):
    progress = Signal(int, int)
    one_done = Signal(int)
    log = Signal(str)
    finished_all = Signal(int, int)

    def __init__(self, config: Config, rows: List[Dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.rows = rows

    def run(self) -> None:
        analyzer = ImageAnalyzer(self.config)
        mode = "远程 AI" if analyzer.remote_ready else "本地规则"
        self.log.emit(f"识别引擎：{mode}，待处理 {len(self.rows)} 张")
        ok = failed = 0
        for i, row in enumerate(self.rows, 1):
            path = Path(row.get("path") or "")
            if not path.exists():
                failed += 1
            else:
                try:
                    res = analyzer.analyze(path, row.get("url", ""), row.get("page_url", ""))
                    db.update_image_ai(int(row["id"]), res.category, ", ".join(res.keywords),
                                       res.description, res.score, res.phash)
                    ok += 1
                    self.one_done.emit(int(row["id"]))
                except Exception as exc:
                    failed += 1
                    self.log.emit(f"识别失败 #{row['id']}：{exc}")
            self.progress.emit(i, len(self.rows))
        self.finished_all.emit(ok, failed)


class QualityWorker(QThread):
    progress = Signal(int, int)
    log = Signal(str)
    finished_all = Signal(int, int)

    def run(self) -> None:
        rows = db.list_unscored() if hasattr(db, "list_unscored") else []
        unembedded = db.list_unembedded() if hasattr(db, "list_unembedded") else []
        seen = {int(r["id"]) for r in rows}
        rows = list(rows) + [r for r in unembedded if int(r["id"]) not in seen]
        ok = failed = 0
        total = len(rows)
        for i, row in enumerate(rows, 1):
            path = Path(row.get("path") or "")
            try:
                if not path.exists():
                    raise FileNotFoundError(path.name or "文件不存在")
                m = semantic.quality_metrics(path)
                db.update_quality(int(row["id"]), m["score"], m["blur"], int(bool(m["is_hd"])))
                emb = semantic.visual_embedding(path)
                if emb:
                    db.set_embedding(int(row["id"]), emb)
                ok += 1
            except Exception as exc:
                failed += 1
                self.log.emit(f"质量评分失败 #{row.get('id')}：{exc}")
            self.progress.emit(i, total)
        self.finished_all.emit(ok, failed)


class AIPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._rows: List[Dict[str, Any]] = []
        self._worker: AnalyzeWorker | None = None
        self._quality_worker: QualityWorker | None = None
        self._pix_cache: Dict[str, QPixmap] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("AI 图片中心", "自动分类、生成关键词与描述、质量评分与视觉向量检索；AI 不可用时自动使用本地规则")
        self.btn_classify = primary_button("识别未分类图片", "spark")
        self.btn_classify.clicked.connect(lambda: self.start_analyze(only_new=True))
        self.btn_all = ghost_button("全部重新识别", "refresh")
        self.btn_all.clicked.connect(lambda: self.start_analyze(only_new=False))
        self.btn_similar = ghost_button("相似图检测", "magnet")
        self.btn_similar.clicked.connect(self.detect_similar)
        self.btn_quality = ghost_button("质量评分 / 向量索引", "chart")
        self.btn_quality.clicked.connect(self.start_quality)
        self.btn_text_search = ghost_button("文字搜图", "search")
        self.btn_text_search.clicked.connect(lambda: self.request_navigate.emit(4))
        for b in (self.btn_classify, self.btn_all, self.btn_similar, self.btn_quality, self.btn_text_search):
            header.add_action(b)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.s_done = StatCard("已识别图片", "0", "spark", COLORS["accent"])
        self.s_pending = StatCard("待识别图片", "0", "image", COLORS["warn"])
        self.s_cat = StatCard("分类数量", "0", "grid", COLORS["purple"])
        self.s_dup = StatCard("相似重复", "0", "magnet", COLORS["danger"])
        for s in (self.s_done, self.s_pending, self.s_cat, self.s_dup):
            s.setMinimumHeight(84)
            stats.addWidget(s)
        root.addLayout(stats)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.cat_combo = QComboBox()
        self.cat_combo.addItem("全部分类", "")
        for cat in CATEGORIES:
            self.cat_combo.addItem(cat, cat)
        self.cat_combo.addItem("未分类", "__none__")
        self.cat_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.cat_combo)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索文件名 / 关键词 / 描述…")
        self.search.returnPressed.connect(self.reload)
        bar.addWidget(self.search, 1)
        self.engine_label = QLabel("本地规则可用")
        self.engine_label.setObjectName("Muted")
        bar.addWidget(self.engine_label)
        root.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(8)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        table_card = Card("识别结果", "双击行可打开图片所在位置")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["预览", "文件名", "分类", "关键词", "描述", "置信度"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 76)
        hv.resizeSection(1, 230)
        hv.resizeSection(2, 88)
        hv.resizeSection(3, 240)
        hv.resizeSection(5, 80)
        hv.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setIconSize(QSize(56, 56))
        self.table.cellDoubleClicked.connect(self.open_row)
        table_card.body.addWidget(self.table)
        root.addWidget(table_card, 1)

        self.status = QLabel("提示：识别只读取本地已下载图片，不会上传原图；启用远程 AI 时图片会发送到您配置的接口")
        self.status.setObjectName("Dim")
        root.addWidget(self.status)

        self.reload()

    # ---------- 数据 ----------
    def update_engine_label(self) -> None:
        self.engine_label.setText("远程 AI 已配置" if ImageAnalyzer(self.config).remote_ready else "本地规则可用（AI 未启用）")

    def reload(self) -> None:
        cat = self.cat_combo.currentData()
        keyword = self.search.text().strip()
        rows = db.list_images_ext(status="done", category=cat or None, keyword=keyword, order="id DESC", limit=400)
        if cat == "__none__":
            rows = [r for r in rows if not (r.get("ai_category") or "")]
        self._rows = rows
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            path = row.get("path") or ""
            icon = QTableWidgetItem()
            pix = self._pix_cache.get(path)
            if pix is None and path:
                pm = QPixmap(path)
                if not pm.isNull():
                    pix = pm.scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self._pix_cache[path] = pix
            if pix is not None:
                icon.setIcon(QIcon(pix))
            self.table.setItem(r, 0, icon)
            self.table.setItem(r, 1, QTableWidgetItem(row.get("filename") or Path(path).name))
            self.table.setItem(r, 2, QTableWidgetItem(row.get("ai_category") or "未分类"))
            kw_item = QTableWidgetItem(row.get("ai_keywords") or "")
            kw_item.setToolTip(row.get("ai_keywords") or "")
            self.table.setItem(r, 3, kw_item)
            desc_item = QTableWidgetItem(row.get("ai_desc") or "")
            desc_item.setToolTip(row.get("ai_desc") or "")
            self.table.setItem(r, 4, desc_item)
            score = row.get("ai_score") or 0
            self.table.setItem(r, 5, QTableWidgetItem(f"{float(score) * 100:.0f}%" if score else "-"))
            self.table.setRowHeight(r, 60)
        self.table.setUpdatesEnabled(True)
        self.refresh_stats()

    def refresh_stats(self) -> None:
        totals = db.totals()
        done = db.list_images_ext(status="done", limit=100000)
        classified = sum(1 for r in done if r.get("ai_category"))
        cats = {r.get("ai_category") for r in done if r.get("ai_category")}
        self.s_done.set_value(str(classified))
        self.s_pending.set_value(str(max(0, totals["downloaded"] - classified)))
        self.s_cat.set_value(str(len(cats)))
        self.s_dup.set_value(str(db.list_images_ext(status="skipped", limit=100000).__len__()))
        self.update_engine_label()

    # ---------- 操作 ----------
    def start_analyze(self, only_new: bool = True) -> None:
        if self._worker and self._worker.isRunning():
            toast(self, "识别任务正在运行，请稍候", "warn")
            return
        rows = db.list_images_ext(status="done", limit=100000)
        if only_new:
            rows = [r for r in rows if not r.get("ai_category")]
        rows = [r for r in rows if (r.get("path") or "") and Path(r["path"]).exists()]
        if not rows:
            toast(self, "没有需要识别的图片", "info")
            return
        if len(rows) > 2000:
            rows = rows[:2000]
            toast(self, "单次最多识别 2000 张，已截取前 2000 张", "warn")
        self._pix_cache.clear()
        self.progress.setVisible(True)
        self.progress.setValue(0)
        for b in (self.btn_classify, self.btn_all, self.btn_similar):
            b.setEnabled(False)
        self.status.setText(f"正在识别 {len(rows)} 张图片…")
        self._worker = AnalyzeWorker(self.config, rows, self)
        self._worker.progress.connect(self.on_progress)
        self._worker.log.connect(lambda msg: self.status.setText(msg))
        self._worker.finished_all.connect(self.on_finished)
        self._worker.start()

    def on_progress(self, current: int, total: int) -> None:
        self.progress.setValue(int(current * 100 / max(1, total)))
        self.status.setText(f"识别中 {current} / {total}")

    def on_finished(self, ok: int, failed: int) -> None:
        self.progress.setVisible(False)
        for b in (self.btn_classify, self.btn_all, self.btn_similar):
            b.setEnabled(True)
        self.status.setText(f"识别完成：成功 {ok} 张，失败 {failed} 张")
        toast(self, f"识别完成：成功 {ok} 张" + (f"，失败 {failed} 张" if failed else ""),
              "success" if not failed else "warn")
        self.reload()

    def start_quality(self) -> None:
        if self._quality_worker and self._quality_worker.isRunning():
            toast(self, "质量评分正在运行", "warn")
            return
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.btn_quality.setEnabled(False)
        self._quality_worker = QualityWorker(self)
        self._quality_worker.progress.connect(self.on_progress)
        self._quality_worker.log.connect(lambda msg: self.status.setText(msg))
        self._quality_worker.finished_all.connect(self.on_quality_done)
        self._quality_worker.start()
        self.status.setText("正在计算清晰度、分辨率、质量分与视觉向量…")

    def on_quality_done(self, ok: int, failed: int) -> None:
        self.progress.setVisible(False)
        self.btn_quality.setEnabled(True)
        self.status.setText(f"质量评分完成：成功 {ok} 张，失败 {failed} 张")
        toast(self, f"质量评分完成：{ok} 张已建立向量索引", "success" if not failed else "warn")
        self.reload()

    def detect_similar(self) -> None:
        rows = db.list_hashed(20000)
        missing = [r for r in rows if not r.get("phash")]
        if missing:
            toast(self, "部分图片缺少指纹，请先执行一次识别以生成指纹", "warn")
        groups = group_similar(rows, int(self.config.get("similar_threshold") or 6))
        duplicates = sum(len(g) - 1 for g in groups)
        if not groups:
            toast(self, "未发现相似图片", "info")
            return
        box = QMessageBox(self)
        box.setWindowTitle("相似图检测")
        box.setText(f"发现 {len(groups)} 组相似图片，共 {duplicates} 张重复")
        box.setInformativeText("是否保留每组中分辨率最高的一张，把其余图片标记为「已跳过」？原文件不会被删除。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.Yes)
        if box.exec() != QMessageBox.Yes:
            return
        marked = 0
        for group in groups:
            keep = best_of(group)
            for row in group:
                if row["id"] != keep["id"]:
                    db.update_image(int(row["id"]), status="skipped", error="相似图片（手动检测）")
                    marked += 1
        toast(self, f"已标记 {marked} 张重复图片", "success")
        self.reload()

    def open_row(self, r: int, c: int) -> None:
        from ..utils import reveal_file

        if 0 <= r < len(self._rows):
            path = self._rows[r].get("path") or ""
            if path:
                reveal_file(path)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()
