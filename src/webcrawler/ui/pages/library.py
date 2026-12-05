"""图片资源库：分类 / 收藏 / 标签筛选，批量转格式、压缩、重命名与导出。"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.analysis import compress_image, convert_image, rename_target
from ...services.image_store import ImageStore
from ..theme import COLORS
from ..utils import human_size, open_path, reveal_file
from ..widgets import Card, PageHeader, StatCard, danger_button, ghost_button, toast
from .base import Page
from .preview import PreviewDialog


class BatchWorker(QThread):
    progress = Signal(int, int)
    finished_all = Signal(int, int)
    log = Signal(str)

    def __init__(self, action: str, rows: List[Dict[str, Any]], **kwargs) -> None:
        super().__init__()
        self.action = action
        self.rows = rows
        self.kwargs = kwargs
        self.ok = 0
        self.failed = 0

    def run(self) -> None:
        from PIL import Image

        total = len(self.rows)
        for i, row in enumerate(self.rows, 1):
            src = Path(row.get("path") or "")
            try:
                if not src.exists():
                    raise FileNotFoundError("文件不存在")
                if self.action == "convert":
                    if src.suffix.lower().lstrip(".") in (self.kwargs["fmt"], "jpeg" if self.kwargs["fmt"] == "jpg" else ""):
                        self.ok += 1
                        self.progress.emit(i, total)
                        continue
                    dest = convert_image(src, src.parent, self.kwargs["fmt"], self.kwargs.get("quality", 88))
                elif self.action == "compress":
                    dest = compress_image(src, src.parent, self.kwargs.get("quality", 82),
                                          self.kwargs.get("max_side", 0) or 0)
                elif self.action == "rename":
                    name = rename_target(row, self.kwargs["template"], i)
                    dest = src.parent / name
                    n = 1
                    while dest.exists() and dest.resolve() != src.resolve():
                        dest = src.parent / f"{Path(name).stem}_{n}{Path(name).suffix}"
                        n += 1
                    if src.resolve() != dest.resolve():
                        shutil.move(str(src), str(dest))
                else:
                    raise ValueError(self.action)
                if dest is None:
                    raise RuntimeError("该格式不支持此操作")
                if dest and dest.exists() and dest.resolve() != src.resolve():
                    st = dest.stat()
                    with Image.open(dest) as im:
                        w, h = im.size
                    db.update_image(int(row["id"]), path=str(dest), filename=dest.name,
                                    size=st.st_size, fmt=dest.suffix.lstrip(".").lower(), width=w, height=h)
                self.ok += 1
            except Exception as exc:
                self.failed += 1
                self.log.emit(f"#{row.get('id')} 失败：{exc}")
            self.progress.emit(i, total)
        self.finished_all.emit(self.ok, self.failed)


class WaterfallCard(QFrame):
    """瀑布流卡片：按图片宽高比自适应高度，双击打开预览。"""

    activated = Signal(int)

    def __init__(self, row: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.image_id = int(row["id"])
        self.setObjectName("WaterfallCard")
        self.setStyleSheet(
            f"QFrame#WaterfallCard{{background:{COLORS['card']};border:1px solid {COLORS['border']};"
            "border-radius:10px;} QLabel{background:transparent;border:none;}"
        )
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 6)
        lay.setSpacing(2)

        path = row.get("path") or ""
        pm = QPixmap(path) if path else QPixmap()
        h = 120
        if not pm.isNull() and pm.width() > 0:
            h = max(100, min(300, int(236 * pm.height() / pm.width())))
            pm = pm.scaled(236, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        img = QLabel()
        img.setFixedHeight(h)
        img.setFixedWidth(236)
        img.setAlignment(Qt.AlignCenter)
        img.setStyleSheet("border-top-left-radius:9px;border-top-right-radius:9px;")
        if not pm.isNull():
            img.setPixmap(pm.copy(0, 0, min(236, pm.width()), min(h, pm.height())))
        else:
            img.setText("图片缺失")
            img.setStyleSheet("color:#8b96ab;background:#111726;")
        lay.addWidget(img)

        name = QLabel(str(row.get("filename") or Path(path).name))
        name.setStyleSheet(f"color:{COLORS['text']};padding:4px 8px 0 8px;font-size:12px;")
        name.setToolTip(path)
        lay.addWidget(name)
        meta = QLabel(
            f"{row.get('width') or 0}×{row.get('height') or 0} · "
            f"{human_size(row.get('size') or 0)} · {row.get('ai_category') or '未分类'}"
        )
        meta.setStyleSheet("color:#8b96ab;padding:0 8px 2px 8px;font-size:11px;")
        lay.addWidget(meta)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.activated.emit(self.image_id)
        super().mouseDoubleClickEvent(event)


class WaterfallView(QScrollArea):
    """多列瀑布流 + 滚动到底自动加载更多。"""

    activated = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._rows: List[Dict[str, Any]] = []
        self._shown = 0
        self._cols: List[QVBoxLayout] = []
        self._heights: List[int] = []
        self._container: QWidget | None = None
        self.verticalScrollBar().valueChanged.connect(self._maybe_more)

    def reset(self, rows: List[Dict[str, Any]]) -> None:
        self._rows = rows
        self._shown = 0
        if self._container is not None:
            self._container.deleteLater()
        self._container = QWidget()
        self._container.setStyleSheet("background:transparent;")
        outer = QHBoxLayout(self._container)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(10)
        self._cols = []
        self._heights = []
        for _ in range(4):
            col = QVBoxLayout()
            col.setSpacing(10)
            outer.addLayout(col, 1)
            self._cols.append(col)
            self._heights.append(0)
        self.setWidget(self._container)
        self._append(36)

    def _append(self, count: int) -> None:
        chunk = self._rows[self._shown:self._shown + count]
        for row in chunk:
            idx = min(range(len(self._heights)), key=lambda i: self._heights[i])
            card = WaterfallCard(row)
            card.activated.connect(self.activated.emit)
            self._cols[idx].addWidget(card)
            self._heights[idx] += 190 if (row.get("width") or 0) else 150
        self._shown += len(chunk)
        if self._shown >= len(self._rows):
            for col in self._cols:
                if col.count() == 0 or not col.itemAt(col.count() - 1).spacerItem():
                    col.addStretch(1)
        else:
            self._maybe_more()

    def _maybe_more(self, *_args) -> None:
        bar = self.verticalScrollBar()
        if self._shown < len(self._rows) and bar.value() >= bar.maximum() - 240:
            self._append(36)


class LibraryPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._rows: List[Dict[str, Any]] = []
        self._worker: BatchWorker | None = None
        self._pix_cache: Dict[str, QPixmap] = {}
        self._select_all = False

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(12)

        header = PageHeader("图片资源库", "按分类、收藏与标签管理已下载图片，支持批量处理")
        btn_manage = ghost_button("批量管理", "folder")
        btn_manage.clicked.connect(lambda: self.request_navigate.emit(14))
        btn_dir = ghost_button("打开目录", "external")
        btn_dir.clicked.connect(lambda: open_path(self.config.download_dir))
        self.btn_grid = ghost_button("网格视图", "grid")
        self.btn_grid.clicked.connect(lambda: self.toggle_view("grid"))
        self.btn_flow = ghost_button("瀑布流", "magnet")
        self.btn_flow.clicked.connect(lambda: self.toggle_view("waterfall"))
        self.btn_table = ghost_button("表格视图", "sheet")
        self.btn_table.clicked.connect(lambda: self.toggle_view("table"))
        btn_dup = ghost_button("重复图片清理", "magnet")
        btn_dup.clicked.connect(self.clean_duplicates)
        header.add_action(btn_manage)
        header.add_action(btn_dir)
        header.add_action(self.btn_grid)
        header.add_action(self.btn_flow)
        header.add_action(self.btn_table)
        header.add_action(btn_dup)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.s_total = StatCard("图片总数", "0", "grid", COLORS["accent"])
        self.s_fav = StatCard("收藏图片", "0", "spark", COLORS["warn"])
        self.s_cat = StatCard("已分类", "0", "spark", COLORS["purple"])
        self.s_size = StatCard("占用空间", "0", "folder", COLORS["cyan"], "MB")
        for s in (self.s_total, self.s_fav, self.s_cat, self.s_size):
            s.setMinimumHeight(82)
            stats.addWidget(s)
        root.addLayout(stats)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.cat_combo = QComboBox()
        self.cat_combo.addItem("全部分类", "")
        for cat in ("人物", "动物", "风景", "建筑", "商品", "插画", "其他"):
            self.cat_combo.addItem(cat, cat)
        self.cat_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.cat_combo)
        self.fav_combo = QComboBox()
        self.fav_combo.addItem("全部图片", None)
        self.fav_combo.addItem("仅收藏", True)
        self.fav_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.fav_combo)
        self.tag_combo = QComboBox()
        self.tag_combo.addItem("全部标签", "")
        self.tag_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.tag_combo)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索文件名 / 关键词 / 描述…")
        self.search.returnPressed.connect(self.reload)
        bar.addWidget(self.search, 1)
        self.count_label = QLabel("0 张")
        self.count_label.setObjectName("Muted")
        bar.addWidget(self.count_label)
        root.addLayout(bar)

        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.btn_sel = ghost_button("全选", "check")
        self.btn_sel.clicked.connect(self.toggle_select_all)
        self.btn_fav = ghost_button("切换收藏", "spark")
        self.btn_fav.clicked.connect(self.toggle_favorite)
        self.btn_tag = ghost_button("设置标签", "sheet")
        self.btn_tag.clicked.connect(self.set_tags)
        self.btn_rename = ghost_button("批量重命名", "sheet")
        self.btn_rename.clicked.connect(self.batch_rename)
        self.btn_convert = ghost_button("转换格式", "refresh")
        self.btn_convert.clicked.connect(self.batch_convert)
        self.btn_compress = ghost_button("批量压缩", "download")
        self.btn_compress.clicked.connect(self.batch_compress)
        self.btn_export = ghost_button("导出", "external")
        self.btn_export.clicked.connect(self.export_selected)
        self.btn_delete = danger_button("删除", "trash")
        self.btn_delete.clicked.connect(self.delete_selected)
        for b in (self.btn_sel, self.btn_fav, self.btn_tag, self.btn_rename, self.btn_convert,
                  self.btn_compress, self.btn_export, self.btn_delete):
            ops.addWidget(b)
        ops.addStretch(1)
        root.addLayout(ops)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFixedHeight(6)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        table_card = Card()
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["", "预览", "文件名", "分类", "标签", "尺寸 / 大小", "收藏"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setIconSize(QSize(52, 52))
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 34)
        hv.resizeSection(1, 68)
        hv.resizeSection(2, 250)
        hv.resizeSection(3, 80)
        hv.resizeSection(4, 160)
        hv.resizeSection(5, 150)
        hv.resizeSection(6, 56)
        hv.setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self.open_row)
        table_card.body.addWidget(self.table)
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setIconSize(QSize(168, 118))
        self.grid.setGridSize(QSize(190, 172))
        self.grid.setSpacing(6)
        self.grid.setWordWrap(True)
        self.grid.setVisible(False)
        self.grid.itemDoubleClicked.connect(self.open_grid_item)
        self.waterfall = WaterfallView()
        self.waterfall.activated.connect(self.open_by_id)
        self.waterfall.setVisible(False)
        table_card.body.addWidget(self.grid, 1)
        table_card.body.addWidget(self.waterfall, 1)
        root.addWidget(table_card, 1)

        self.reload()
        self.toggle_view("grid")

    # ---------- 数据 ----------
    def reload(self) -> None:
        self.refresh_tags()
        rows = db.list_images_ext(
            status="done",
            category=self.cat_combo.currentData() or "",
            favorite=self.fav_combo.currentData(),
            tag=self.tag_combo.currentData() or "",
            keyword=self.search.text().strip(),
            order="id DESC",
            limit=2000,
        )
        self._rows = rows
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Unchecked)
            check.setData(Qt.UserRole, row["id"])
            self.table.setItem(r, 0, check)
            path = row.get("path") or ""
            icon_item = QTableWidgetItem()
            pix = self._pix_cache.get(path)
            if pix is None and path:
                pm = QPixmap(path)
                if not pm.isNull():
                    pix = pm.scaled(52, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self._pix_cache[path] = pix
            if pix is not None:
                icon_item.setIcon(QIcon(pix))
            self.table.setItem(r, 1, icon_item)
            name = row.get("filename") or Path(path).name
            name_item = QTableWidgetItem(name)
            name_item.setToolTip(path)
            self.table.setItem(r, 2, name_item)
            self.table.setItem(r, 3, QTableWidgetItem(row.get("ai_category") or "未分类"))
            self.table.setItem(r, 4, QTableWidgetItem((row.get("tags") or "").replace(",", " ")))
            wh = f"{row.get('width')}×{row.get('height')} · {human_size(row.get('size') or 0)}"
            self.table.setItem(r, 5, QTableWidgetItem(wh))
            self.table.setItem(r, 6, QTableWidgetItem("★" if row.get("favorite") else "☆"))
            self.table.setRowHeight(r, 56)
        self.table.setUpdatesEnabled(True)
        self.grid.clear()
        for row in rows:
            path = row.get("path") or ""
            pm = QPixmap(path) if path else QPixmap()
            icon = QIcon(pm.scaled(168, 118, Qt.KeepAspectRatio, Qt.SmoothTransformation)) if not pm.isNull() else QIcon()
            item = QListWidgetItem(
                icon,
                f"{row.get('filename') or Path(path).name}\n{row.get('width') or 0}×{row.get('height') or 0}"
                f" · {row.get('ai_category') or '未分类'}",
            )
            item.setData(Qt.UserRole, int(row["id"]))
            item.setToolTip(path)
            self.grid.addItem(item)
        self.count_label.setText(f"{len(rows)} 张")
        if self.waterfall.isVisible():
            self.waterfall.reset(rows)
        self.refresh_stats()

    def toggle_view(self, mode: str = "grid") -> None:
        if isinstance(mode, bool):  # 兼容旧调用
            mode = "grid" if mode else "table"
        self.grid.setVisible(mode == "grid")
        self.table.setVisible(mode == "table")
        self.waterfall.setVisible(mode == "waterfall")
        self.btn_grid.setEnabled(mode != "grid")
        self.btn_flow.setEnabled(mode != "waterfall")
        self.btn_table.setEnabled(mode != "table")
        if mode == "waterfall":
            self.waterfall.reset(self._rows)

    def open_by_id(self, image_id: int) -> None:
        for i, row in enumerate(self._rows):
            if int(row["id"]) == int(image_id):
                PreviewDialog(self._rows, i, parent=self).exec()
                return

    def open_grid_item(self, item: QListWidgetItem) -> None:
        self.open_by_id(int(item.data(Qt.UserRole)))

    def clean_duplicates(self) -> None:
        try:
            groups = db.duplicate_groups(500)
        except Exception as exc:
            toast(self, f"读取重复分组失败：{exc}", "error")
            return
        if not groups:
            toast(self, "没有发现重复图片", "info")
            return
        extra = sum(int(g["count"]) - 1 for g in groups)
        total = sum(int(g.get("bytes") or 0) for g in groups)
        if QMessageBox.question(
            self, "重复图片清理",
            f"发现 {len(groups)} 组重复，共 {extra} 张多余副本，约 {human_size(total)}。\n"
            "每组保留最早一张，删除其余文件与数据库记录，是否继续？",
        ) != QMessageBox.Yes:
            return
        removed = 0
        for g in groups:
            items = g.get("items") or []
            for row in items[1:]:
                path = Path(row.get("path") or "")
                try:
                    if path.exists() and self.config.download_dir in path.parents:
                        path.unlink()
                    db.delete_images([int(row["id"])])
                    removed += 1
                except Exception:
                    continue
        toast(self, f"已清理 {removed} 张重复图片", "success")
        self.reload()

    def refresh_tags(self) -> None:
        current = self.tag_combo.currentData()
        self.tag_combo.blockSignals(True)
        self.tag_combo.clear()
        self.tag_combo.addItem("全部标签", "")
        for t in db.list_tags():
            self.tag_combo.addItem(f"#{t}", t)
        idx = self.tag_combo.findData(current if current is not None else "")
        self.tag_combo.setCurrentIndex(max(0, idx))
        self.tag_combo.blockSignals(False)

    def refresh_stats(self) -> None:
        done = db.list_images_ext(status="done", limit=100000)
        self.s_total.set_value(str(len(done)))
        self.s_fav.set_value(str(sum(1 for r in done if r.get("favorite"))))
        self.s_cat.set_value(str(sum(1 for r in done if r.get("ai_category"))))
        total = sum(int(r.get("size") or 0) for r in done)
        if total >= 1024 ** 3:
            self.s_size.set_value(f"{total / 1024 ** 3:.2f}")
            self.s_size.set_suffix("GB")
        else:
            self.s_size.set_value(f"{total / 1024 ** 2:.1f}")

    def selected_rows(self) -> List[Dict[str, Any]]:
        selected = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item and item.checkState() == Qt.Checked and r < len(self._rows):
                selected.append(self._rows[r])
        return selected

    def toggle_select_all(self) -> None:
        self._select_all = not self._select_all
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item:
                item.setCheckState(Qt.Checked if self._select_all else Qt.Unchecked)
        self.table.blockSignals(False)
        self.btn_sel.setText("取消全选" if self._select_all else "全选")

    # ---------- 操作 ----------
    def toggle_favorite(self) -> None:
        rows = self.selected_rows() or self._rows
        if not rows:
            toast(self, "没有可收藏的图片", "warn")
            return
        value = not all(r.get("favorite") for r in rows)
        db.set_favorite([int(r["id"]) for r in rows], value)
        toast(self, ("已加入收藏 " if value else "已取消收藏 ") + f"{len(rows)} 张", "success")
        self.reload()

    def set_tags(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要打标签的图片", "warn")
            return
        text, ok = QInputDialog.getText(self, "设置标签", "标签（多个用英文逗号分隔）：",
                                       text=rows[0].get("tags") or "")
        if not ok:
            return
        db.set_tags([int(r["id"]) for r in rows], text.strip())
        toast(self, f"已为 {len(rows)} 张图片设置标签", "success")
        self.reload()

    def batch_rename(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要重命名的图片", "warn")
            return
        template, ok = QInputDialog.getText(
            self, "批量重命名",
            "命名模板：{name} 原名、{index} 序号、{date} 日期、{site} 网站、{width}/{height} 尺寸、{category} 分类、{ext} 扩展名",
            text="{name}_{index}",
        )
        if not ok or not template.strip():
            return
        self._run("rename", rows, template=template.strip())

    def batch_convert(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要转换的图片", "warn")
            return
        fmt, ok = QInputDialog.getItem(self, "转换格式", "目标格式：", ["webp", "jpg", "png"], 0, False)
        if not ok:
            return
        quality, ok = QInputDialog.getInt(self, "转换格式", "JPEG/WEBP 质量（1-100）：", 88, 1, 100)
        if not ok:
            return
        self._run("convert", rows, fmt=fmt, quality=quality)

    def batch_compress(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要压缩的图片", "warn")
            return
        max_side, ok = QInputDialog.getInt(self, "批量压缩", "最长边像素（0 表示仅重新压缩，不缩放）：", 1920, 0, 12000)
        if not ok:
            return
        quality, ok = QInputDialog.getInt(self, "批量压缩", "输出质量（1-100）：", 82, 1, 100)
        if not ok:
            return
        self._run("compress", rows, max_side=max_side, quality=quality)

    def _run(self, action: str, rows: List[Dict[str, Any]], **kwargs) -> None:
        if self._worker and self._worker.isRunning():
            toast(self, "已有批处理任务在运行", "warn")
            return
        self.progress.setVisible(True)
        self.progress.setValue(0)
        for b in (self.btn_rename, self.btn_convert, self.btn_compress):
            b.setEnabled(False)
        self._worker = BatchWorker(action, rows, **kwargs)
        self._worker.progress.connect(lambda cur, total: self.progress.setValue(int(cur * 100 / max(1, total))))
        self._worker.finished_all.connect(self._on_batch_done)
        self._worker.start()

    def _on_batch_done(self, ok: int, failed: int) -> None:
        self.progress.setVisible(False)
        for b in (self.btn_rename, self.btn_convert, self.btn_compress):
            b.setEnabled(True)
        self._pix_cache.clear()
        toast(self, f"批处理完成：成功 {ok} 张" + (f"，失败 {failed} 张" if failed else ""),
              "success" if not failed else "warn")
        self.reload()

    def export_selected(self) -> None:
        rows = self.selected_rows() or self._rows
        if not rows:
            toast(self, "没有可导出的图片", "warn")
            return
        folder = QFileDialog.getExistingDirectory(self, "选择导出目录", str(self.config.download_dir))
        if not folder:
            return
        res, zip_path = ImageStore.export(rows, Path(folder), make_zip=False)
        toast(self, f"已导出 {res.ok} 张图片", "success")
        open_path(folder)

    def delete_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要删除的图片", "warn")
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除图片")
        box.setText(f"确定删除选中的 {len(rows)} 张图片吗？")
        box.setInformativeText("本地文件与数据库记录都会被删除，不可撤销。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            res = ImageStore.delete(rows, remove_file=True)
            toast(self, f"已删除 {res.ok} 张图片", "success")
            self.reload()

    def open_row(self, r: int, c: int) -> None:
        if 0 <= r < len(self._rows):
            path = self._rows[r].get("path") or ""
            if path:
                reveal_file(path)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()
