"""图片浏览页：缩略图网格、筛选、多选、批量下载与高清预览。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.task_manager import TaskManager
from .. import icons
from ..theme import COLORS
from ..thumbs import ThumbnailLoader
from ..utils import human_size, open_path, reveal_file
from ..widgets import EmptyState, PageHeader, danger_button, ghost_button, primary_button, toast
from .base import Page
from .preview import PreviewDialog


def _placeholder(size: QSize, color: str = COLORS["text_dim"]) -> QPixmap:
    pm = QPixmap(size)
    pm.fill(QColor(COLORS["card_soft"]))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    ic = icons.icon("image", color, 34).pixmap(QSize(34, 34))
    x = (size.width() - 34) // 2
    y = (size.height() - 34) // 2
    p.drawPixmap(x, y, ic)
    p.end()
    return pm


class BrowsePage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.current_task_id: Optional[int] = None
        self.loader = ThumbnailLoader(threads=6, parent=self)
        self.loader.loaded.connect(self._on_thumb)
        self._items: Dict[int, QListWidgetItem] = {}
        self._queue: List[tuple] = []
        self._thumb_size = 300
        self._loading_rows: List[Dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)

        header = PageHeader("图片浏览", "缩略图网格展示采集结果，可多选批量下载或查看高清大图")
        self.btn_download = primary_button("下载选中", "download")
        self.btn_download.clicked.connect(self.download_selected)
        self.btn_select_all = ghost_button("全选", "check")
        self.btn_select_all.clicked.connect(self.select_all)
        self.btn_invert = ghost_button("反选", "refresh")
        self.btn_invert.clicked.connect(self.invert_selection)
        self.btn_refresh = ghost_button("刷新", "refresh")
        self.btn_refresh.clicked.connect(lambda: self.reload(force=True))
        for b in (self.btn_select_all, self.btn_invert, self.btn_refresh, self.btn_download):
            header.add_action(b)
        root.addWidget(header)

        # 筛选栏
        bar = QWidget()
        bar.setObjectName("Card")
        bar.setStyleSheet(f"#Card{{background:{COLORS['card']};border:1px solid {COLORS['border']};border-radius:10px;}}")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(14, 10, 14, 10)
        bar_lay.setSpacing(10)

        self.task_combo = QComboBox()
        self.task_combo.setMinimumWidth(220)
        self.task_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar_lay.addWidget(QLabel("任务"))
        bar_lay.addWidget(self.task_combo)

        self.status_combo = QComboBox()
        for text, key in [("全部状态", ""), ("已下载", "done"), ("待下载", "pending"), ("已跳过", "skipped"), ("失败", "failed")]:
            self.status_combo.addItem(text, key)
        self.status_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar_lay.addWidget(self.status_combo)

        self.fmt_combo = QComboBox()
        for text, key in [("全部格式", ""), ("JPG", "jpg"), ("PNG", "png"), ("WEBP", "webp"), ("GIF", "gif"), ("BMP", "bmp"), ("SVG", "svg")]:
            self.fmt_combo.addItem(text, key)
        self.fmt_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar_lay.addWidget(self.fmt_combo)

        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索文件名或图片地址…")
        self.search.returnPressed.connect(lambda: self.reload())
        self.search.textChanged.connect(self._search_debounce)
        bar_lay.addWidget(self.search, 1)

        bar_lay.addWidget(QLabel("缩略图"))
        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(150, 260)
        self.size_slider.setValue(196)
        self.size_slider.setFixedWidth(110)
        self.size_slider.valueChanged.connect(self._on_zoom)
        bar_lay.addWidget(self.size_slider)
        root.addWidget(bar)

        # 网格
        self.grid = QListWidget()
        self.grid.setObjectName("ImageGrid")
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setSpacing(6)
        self.grid.setIconSize(QSize(168, 118))
        self.grid.setGridSize(QSize(208, 188))
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.itemSelectionChanged.connect(self._update_selection_label)
        self.grid.itemDoubleClicked.connect(self.preview_item)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._context_menu)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.verticalScrollBar().setSingleStep(40)
        root.addWidget(self.grid, 1)

        self.empty = EmptyState("还没有图片", "在首页或网页采集页开始一次采集，结果会显示在这里", "image")
        self.empty.setParent(self.grid.viewport())
        self.empty.hide()
        self.empty.setGeometry(0, 60, 600, 200)

        bottom = QHBoxLayout()
        self.summary_label = QLabel("共 0 张")
        self.summary_label.setObjectName("Muted")
        bottom.addWidget(self.summary_label)
        bottom.addStretch(1)
        self.selection_label = QLabel("已选 0 张")
        self.selection_label.setObjectName("Muted")
        bottom.addWidget(self.selection_label)
        root.addLayout(bottom)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(lambda: self.reload())
        self._thumb_timer = QTimer(self)
        self._thumb_timer.timeout.connect(self._load_next_batch)
        self._thumb_timer.start(60)

        self.manager.tasks_changed.connect(self.refresh_tasks)
        self.manager.finished.connect(lambda *_: self.refresh_tasks())
        self.manager.single_done.connect(self._on_single_done)
        self.manager.image_updated.connect(self._on_image_updated)
        self.refresh_tasks()

    # ---------- 任务列表 ----------
    def refresh_tasks(self) -> None:
        current = self.task_combo.currentData()
        self.task_combo.blockSignals(True)
        self.task_combo.clear()
        self.task_combo.addItem("全部任务", -1)
        for t in db.list_tasks(200):
            self.task_combo.addItem(f"{t['name']}（{t.get('total', 0)}）", t["id"])
        idx = self.task_combo.findData(current if current is not None else (self.current_task_id or -1))
        self.task_combo.setCurrentIndex(max(idx, 0))
        self.task_combo.blockSignals(False)
        self.reload()

    def set_task(self, task_id: int) -> None:
        self.current_task_id = task_id
        self.refresh_tasks()
        idx = self.task_combo.findData(task_id)
        if idx >= 0:
            self.task_combo.setCurrentIndex(idx)

    def _search_debounce(self) -> None:
        self._search_timer.start(350)

    # ---------- 加载 ----------
    def reload(self, force: bool = False) -> None:
        task_id = self.task_combo.currentData()
        status = self.status_combo.currentData()
        fmt = self.fmt_combo.currentData()
        keyword = self.search.text().strip()
        rows = db.list_images(
            task_id=None if task_id in (-1, None) else int(task_id),
            status=status or None,
            fmt=fmt or None,
            keyword=keyword,
            order="id DESC",
            limit=3000,
        )
        self._loading_rows = rows
        self.grid.setUpdatesEnabled(False)
        self.grid.clear()
        self._items.clear()
        self._queue.clear()
        icon_size = self.grid.iconSize()
        placeholder = QIcon(_placeholder(icon_size))
        for row in rows:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, row)
            name = row.get("filename") or _name_from_url(row.get("url", ""))
            fmt_text = (row.get("fmt") or "-").upper()
            size_text = human_size(row.get("size") or 0) if row.get("size") else "—"
            w, h = row.get("width") or 0, row.get("height") or 0
            dim = f"{w}×{h}" if w else "—"
            item.setText(f"{_elide(name, 26)}\n{fmt_text} · {dim} · {size_text}")
            item.setToolTip(f"{name}\n{row.get('url','')}")
            item.setIcon(placeholder)
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
            item.setSizeHint(QSize(self.grid.gridSize().width() - 8, self.grid.gridSize().height() - 8))
            self.grid.addItem(item)
            self._items[row["id"]] = item
            if row.get("status") == "done" and row.get("path") and Path(row["path"]).exists():
                self._queue.append((item, row["path"]))
        self.grid.setUpdatesEnabled(True)
        self.summary_label.setText(f"共 {len(rows)} 张" + ("（最多显示 3000 张）" if len(rows) >= 3000 else ""))
        self._update_selection_label()
        self.empty.setVisible(not rows)
        if not rows:
            self.empty.setGeometry(0, 40, max(self.grid.width() - 40, 300), 200)
        self._thumb_timer.start(40)

    def _load_next_batch(self) -> None:
        if not self._queue:
            self._thumb_timer.stop()
            return
        batch, self._queue = self._queue[:8], self._queue[8:]
        for item, path in batch:
            cached = self.loader.cached(path, self._thumb_size)
            if cached is not None:
                item.setIcon(QIcon(cached))
            else:
                self.loader.request(path, self._thumb_size)

    def _on_thumb(self, path: str, pm: QPixmap) -> None:
        for row_id, item in self._items.items():
            row = item.data(Qt.UserRole)
            if row and row.get("path") == path:
                item.setIcon(QIcon(pm.scaled(self.grid.iconSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation)))

    def _on_zoom(self, value: int) -> None:
        icon_h = int(value * 0.6)
        self.grid.setIconSize(QSize(value, icon_h))
        self.grid.setGridSize(QSize(value + 12, icon_h + 68))
        for item in self._items.values():
            item.setSizeHint(QSize(value + 4, icon_h + 62))

    # ---------- 选择 ----------
    def selected_rows(self) -> List[Dict[str, Any]]:
        rows = []
        for item in self.grid.selectedItems():
            row = item.data(Qt.UserRole)
            if row:
                rows.append(row)
        return rows

    def select_all(self) -> None:
        self.grid.selectAll()

    def invert_selection(self) -> None:
        selected = {id(i) for i in self.grid.selectedItems()}
        self.grid.blockSignals(True)
        for i in range(self.grid.count()):
            item = self.grid.item(i)
            if id(item) in selected:
                item.setSelected(False)
            else:
                item.setSelected(True)
        self.grid.blockSignals(False)
        self._update_selection_label()

    def _update_selection_label(self) -> None:
        self.selection_label.setText(f"已选 {len(self.grid.selectedItems())} 张")

    # ---------- 操作 ----------
    def download_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要下载的图片", "warn")
            return
        pending = [r for r in rows if r.get("status") != "done"]
        if not pending:
            toast(self, "选中的图片都已下载", "info")
            return
        task_id = pending[0].get("task_id")
        task = db.get_task(task_id) if task_id else None
        save_dir = Path(task.get("save_dir")) if task and task.get("save_dir") else self.config.download_dir
        self.manager.download_ids(pending, save_dir)
        toast(self, f"已加入下载队列：{len(pending)} 张", "info")

    def preview_item(self, item: QListWidgetItem) -> None:
        row = item.data(Qt.UserRole)
        rows = self._loading_rows or [r.data(Qt.UserRole) for r in self._items.values()]
        try:
            index = rows.index(row)
        except ValueError:
            index = 0
        dlg = PreviewDialog(rows, index, on_download=self._download_rows, parent=self)
        dlg.exec()

    def _download_rows(self, rows: List[Dict[str, Any]]) -> None:
        task_id = rows[0].get("task_id")
        task = db.get_task(task_id) if task_id else None
        save_dir = Path(task.get("save_dir")) if task and task.get("save_dir") else self.config.download_dir
        self.manager.download_ids(rows, save_dir)

    def _context_menu(self, pos) -> None:
        item = self.grid.itemAt(pos)
        if not item:
            return
        row = item.data(Qt.UserRole)
        menu = QMenu(self)
        act_preview = menu.addAction(icons.icon("image", COLORS["text_sub"], 16), "查看高清大图")
        act_download = menu.addAction(icons.icon("download", COLORS["text_sub"], 16), "下载此图")
        act_open = menu.addAction(icons.icon("external", COLORS["text_sub"], 16), "打开本地文件")
        act_folder = menu.addAction(icons.icon("folder", COLORS["text_sub"], 16), "打开所在文件夹")
        menu.addSeparator()
        act_copy = menu.addAction(icons.icon("sheet", COLORS["text_sub"], 16), "复制图片地址")
        action = menu.exec(self.grid.mapToGlobal(pos))
        if action == act_preview:
            self.preview_item(item)
        elif action == act_download:
            self._download_rows([row])
        elif action == act_open and row.get("path"):
            open_path(row["path"])
        elif action == act_folder and row.get("path"):
            reveal_file(row["path"])
        elif action == act_copy:
            from PySide6.QtWidgets import QApplication

            QApplication.clipboard().setText(row.get("url", ""))
            toast(self, "图片地址已复制", "success")

    def _on_single_done(self, image_id: int, status: str, path: str) -> None:
        row = db.get_image(image_id)
        if not row:
            return
        item = self._items.get(image_id)
        if item:
            item.setData(Qt.UserRole, row)
            name = row.get("filename") or _name_from_url(row.get("url", ""))
            fmt_text = (row.get("fmt") or "-").upper()
            size_text = human_size(row.get("size") or 0) if row.get("size") else "—"
            w, h = row.get("width") or 0, row.get("height") or 0
            item.setText(f"{_elide(name, 26)}\n{fmt_text} · {w}×{h} · {size_text}")
            if status == "done" and path and Path(path).exists():
                cached = self.loader.cached(path, self._thumb_size)
                if cached:
                    item.setIcon(QIcon(cached))
                else:
                    self._queue.append((item, path))
                    self._thumb_timer.start(40)
        if status == "done":
            toast(self, "图片下载完成", "success")

    def _on_image_updated(self, image_id: int, row: Dict[str, Any]) -> None:
        item = self._items.get(image_id)
        if item:
            item.setData(Qt.UserRole, row)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.empty.setGeometry(0, 40, max(self.grid.width() - 40, 300), 200)


def _name_from_url(url: str) -> str:
    from urllib.parse import unquote, urlsplit

    seg = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    return seg or "未命名图片"


def _elide(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
