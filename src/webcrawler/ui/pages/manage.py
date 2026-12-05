"""图片管理页：批量重命名、删除、移动、导出、去重与本地扫描。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...db import db
from ...services.image_store import ImageStore
from ...services.task_manager import TaskManager
from ..theme import COLORS
from ..utils import human_size, open_path, reveal_file
from ..widgets import PageHeader, StatCard, danger_button, ghost_button, primary_button, toast
from .base import Page


class ManagePage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._rows: List[Dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("图片管理", "对已下载的图片进行重命名、去重、移动与导出")
        self.btn_open = ghost_button("打开下载目录", "folder")
        self.btn_open.clicked.connect(lambda: open_path(self.config.download_dir))
        self.btn_scan = ghost_button("导入本地文件夹", "plus")
        self.btn_scan.clicked.connect(self.scan_folder)
        header.add_action(self.btn_scan)
        header.add_action(self.btn_open)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.card_total = StatCard("图片总数", "0", "image", COLORS["accent"])
        self.card_disk = StatCard("本地占用", "0", "folder", COLORS["purple"], "MB")
        self.card_dup = StatCard("重复图片", "0", "magnet", COLORS["warn"])
        self.card_fail = StatCard("下载失败", "0", "close", COLORS["danger"])
        for c in (self.card_total, self.card_disk, self.card_dup, self.card_fail):
            c.setMinimumHeight(84)
            stats.addWidget(c)
        root.addLayout(stats)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.task_combo = QComboBox()
        self.task_combo.setMinimumWidth(200)
        self.task_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.task_combo)
        self.fmt_combo = QComboBox()
        for text, key in [("全部格式", ""), ("JPG", "jpg"), ("PNG", "png"), ("WEBP", "webp"), ("GIF", "gif"), ("BMP", "bmp")]:
            self.fmt_combo.addItem(text, key)
        self.fmt_combo.currentIndexChanged.connect(lambda _: self.reload())
        bar.addWidget(self.fmt_combo)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("搜索文件名…")
        self.search.returnPressed.connect(lambda: self.reload())
        bar.addWidget(self.search, 1)
        self.sel_all = ghost_button("全选", "check")
        self.sel_all.clicked.connect(self.toggle_select_all)
        bar.addWidget(self.sel_all)
        self.count_label = QLabel("0 张")
        self.count_label.setObjectName("Muted")
        bar.addWidget(self.count_label)
        root.addLayout(bar)

        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.btn_rename = ghost_button("批量重命名", "sheet")
        self.btn_rename.clicked.connect(self.rename_selected)
        self.btn_move = ghost_button("移动到…", "move")
        self.btn_move.clicked.connect(self.move_selected)
        self.btn_export = ghost_button("导出到…", "external")
        self.btn_export.clicked.connect(self.export_selected)
        self.btn_zip = ghost_button("导出 ZIP", "sheet")
        self.btn_zip.clicked.connect(lambda: self.export_selected(make_zip=True))
        self.btn_dedupe = ghost_button("一键去重", "magnet")
        self.btn_dedupe.clicked.connect(self.dedupe)
        self.btn_delete = danger_button("删除选中", "trash")
        self.btn_delete.clicked.connect(self.delete_selected)
        for b in (self.btn_rename, self.btn_move, self.btn_export, self.btn_zip, self.btn_dedupe, self.btn_delete):
            ops.addWidget(b)
        ops.addStretch(1)
        root.addLayout(ops)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["文件名", "格式", "尺寸", "大小", "来源任务", "保存路径"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 300)
        hv.resizeSection(1, 70)
        hv.resizeSection(2, 110)
        hv.resizeSection(3, 90)
        hv.resizeSection(4, 200)
        hv.setSectionResizeMode(5, QHeaderView.Stretch)
        hv.setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self.open_row)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

        self.manager.tasks_changed.connect(self.refresh_tasks)
        self.manager.single_done.connect(lambda *_: self.reload())
        self.refresh_tasks()

    # ---------- 数据 ----------
    def refresh_tasks(self) -> None:
        current = self.task_combo.currentData()
        self.task_combo.blockSignals(True)
        self.task_combo.clear()
        self.task_combo.addItem("全部任务", -1)
        for t in db.list_tasks(200):
            self.task_combo.addItem(t["name"], t["id"])
        idx = self.task_combo.findData(current if current is not None else -1)
        self.task_combo.setCurrentIndex(max(idx, 0))
        self.task_combo.blockSignals(False)
        self.reload()

    def reload(self) -> None:
        task_id = self.task_combo.currentData()
        fmt = self.fmt_combo.currentData()
        rows = db.list_images(
            task_id=None if task_id in (-1, None) else int(task_id),
            status="done",
            fmt=fmt or None,
            keyword=self.search.text().strip(),
            order="id DESC",
            limit=5000,
        )
        self._rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        task_names = {t["id"]: t["name"] for t in db.list_tasks(300)}
        for r, row in enumerate(rows):
            name_item = QTableWidgetItem(row.get("filename") or Path(row.get("path", "")).name)
            name_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            name_item.setCheckState(Qt.Unchecked)
            name_item.setData(Qt.UserRole, row["id"])
            name_item.setToolTip(row.get("path", ""))
            self.table.setItem(r, 0, name_item)
            self.table.setItem(r, 1, QTableWidgetItem((row.get("fmt") or "-").upper()))
            wh = f"{row.get('width')}×{row.get('height')}" if row.get("width") else "-"
            self.table.setItem(r, 2, QTableWidgetItem(wh))
            self.table.setItem(r, 3, QTableWidgetItem(human_size(row.get("size") or 0)))
            self.table.setItem(r, 4, QTableWidgetItem(task_names.get(row.get("task_id"), "本地导入")))
            path_item = QTableWidgetItem(row.get("path", ""))
            path_item.setToolTip(row.get("path", ""))
            self.table.setItem(r, 5, path_item)
        self.table.blockSignals(False)
        stats = db.stats()
        self.card_total.set_value(str(stats["done"]))
        self.card_fail.set_value(str(stats["failed"]))
        total_bytes = sum(int(r.get("size") or 0) for r in rows)
        self.card_disk.set_value(f"{total_bytes / 1024 / 1024:.1f}")
        self.count_label.setText(f"{len(rows)} 张")

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        pass

    def selected_rows(self) -> List[Dict[str, Any]]:
        selected = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item and item.checkState() == Qt.Checked and r < len(self._rows):
                selected.append(self._rows[r])
        return selected

    def toggle_select_all(self) -> None:
        check = self.sel_all.text() == "全选"
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item:
                item.setCheckState(Qt.Checked if check else Qt.Unchecked)
        self.table.blockSignals(False)
        self.sel_all.setText("取消全选" if check else "全选")

    # ---------- 操作 ----------
    def rename_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要重命名的图片", "warn")
            return
        pattern, ok = QInputDialog.getText(
            self,
            "批量重命名",
            "命名规则（可用变量：{name} 原名、{index} 序号、{date} 日期、{w} 宽、{h} 高）：",
            text="{name}",
        )
        if not ok or not pattern.strip():
            return
        res = ImageStore.rename(rows, pattern.strip())
        self.reload()
        toast(self, f"重命名完成：成功 {res.ok}，失败 {res.failed}", "success" if res.failed == 0 else "warn")

    def move_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要移动的图片", "warn")
            return
        folder = QFileDialog.getExistingDirectory(self, "选择目标文件夹", str(self.config.download_dir))
        if not folder:
            return
        res = ImageStore.move(rows, Path(folder))
        self.reload()
        toast(self, f"已移动 {res.ok} 张图片", "success")

    def export_selected(self, make_zip: bool = False) -> None:
        rows = self.selected_rows() or self._rows
        if not rows:
            toast(self, "没有可导出的图片", "warn")
            return
        folder = QFileDialog.getExistingDirectory(self, "选择导出目录", str(self.config.download_dir))
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res, zip_path = ImageStore.export(rows, Path(folder), make_zip=make_zip)
        finally:
            QApplication.restoreOverrideCursor()
        if zip_path:
            toast(self, f"已导出 {res.ok} 张并打包：{Path(zip_path).name}", "success")
            open_path(folder)
        else:
            toast(self, f"已导出 {res.ok} 张图片到 {folder}", "success")
            open_path(folder)

    def delete_selected(self) -> None:
        rows = self.selected_rows()
        if not rows:
            toast(self, "请先勾选需要删除的图片", "warn")
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除图片")
        box.setText(f"确定删除选中的 {len(rows)} 张图片吗？")
        box.setInformativeText("本地文件与数据库记录都会被删除，该操作不可撤销。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() == QMessageBox.Yes:
            res = ImageStore.delete(rows, remove_file=True)
            self.reload()
            toast(self, f"已删除 {res.ok} 张图片", "success")

    def dedupe(self) -> None:
        rows = db.list_images(status="done", order="id ASC", limit=5000)
        if not rows:
            toast(self, "没有可去重的图片", "info")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res, dup = ImageStore.dedupe(rows)
        finally:
            QApplication.restoreOverrideCursor()
        self.reload()
        self.card_dup.set_value(str(dup))
        toast(self, f"去重完成：删除重复图片 {dup} 张", "success" if dup else "info")

    def scan_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择要导入的图片文件夹", str(self.config.download_dir))
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            added, skipped = ImageStore.scan_folder(Path(folder))
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh_tasks()
        toast(self, f"已导入 {added} 张图片", "success")

    def open_row(self, r: int, c: int) -> None:
        if 0 <= r < len(self._rows):
            path = self._rows[r].get("path", "")
            if path:
                reveal_file(path)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()
