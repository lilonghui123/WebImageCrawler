"""图片高清预览对话框。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...config import CACHE_DIR
from .. import icons
from ..theme import COLORS
from ..thumbs import remote_to_pixmap
from ..utils import human_speed, open_path, reveal_file
from ..widgets import ghost_button, primary_button, toast


class RemotePreviewWorker(QThread):
    loaded = Signal(object)

    def __init__(self, url: str, parent=None) -> None:
        super().__init__(parent)
        self.url = url

    def run(self) -> None:
        pm = None
        try:
            pm = remote_to_pixmap(self.url, CACHE_DIR)
        except Exception:
            pm = None
        self.loaded.emit(pm)


class PreviewDialog(QDialog):
    def __init__(self, rows: List[Dict], index: int = 0, on_download=None, parent=None) -> None:
        super().__init__(parent)
        self.rows = rows
        self.index = max(0, min(index, len(rows) - 1)) if rows else 0
        self.on_download = on_download
        self._worker: Optional[RemotePreviewWorker] = None
        self._pixmap: Optional[QPixmap] = None
        self.setWindowTitle("图片预览")
        self.resize(1120, 760)
        self.setMinimumSize(880, 620)

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(16)

        # 图片区
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(420, 320)
        self.view.setStyleSheet(f"background:{COLORS['bg_alt']}; border-radius:10px; color:{COLORS['text_sub']};")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(self.view)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        root.addWidget(self.scroll, 1)

        nav = QHBoxLayout()
        self.btn_prev = ghost_button("上一张", "play")
        self.btn_prev.clicked.connect(lambda: self.step(-1))
        self.btn_next = ghost_button("下一张", "play")
        self.btn_next.clicked.connect(lambda: self.step(1))
        self.counter = QLabel("0 / 0")
        self.counter.setObjectName("Muted")
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.counter)
        nav.addWidget(self.btn_next)
        nav.addStretch(1)

        left = QVBoxLayout()
        left.addWidget(self.scroll, 1)
        left.addLayout(nav)
        left_widget = QWidget()
        left_widget.setLayout(left)
        root.addWidget(left_widget, 1)

        # 信息区
        panel = QWidget()
        panel.setFixedWidth(320)
        info = QVBoxLayout(panel)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(10)
        title = QLabel("图片信息")
        title.setObjectName("SectionTitle")
        info.addWidget(title)

        self.name_label = QLabel("")
        self.name_label.setWordWrap(True)
        self.name_label.setStyleSheet("font-size:15px; font-weight:600;")
        info.addWidget(self.name_label)

        self.meta = QLabel("")
        self.meta.setObjectName("Muted")
        self.meta.setWordWrap(True)
        info.addWidget(self.meta)

        self.path_label = QLabel("")
        self.path_label.setObjectName("Dim")
        self.path_label.setWordWrap(True)
        info.addWidget(self.path_label)

        self.url_label = QLabel("")
        self.url_label.setObjectName("Dim")
        self.url_label.setWordWrap(True)
        self.url_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.addWidget(self.url_label)
        info.addStretch(1)

        self.btn_open = primary_button("打开图片", "external")
        self.btn_open.clicked.connect(self.open_file)
        self.btn_folder = ghost_button("打开所在文件夹", "folder")
        self.btn_folder.clicked.connect(self.open_folder)
        self.btn_download = ghost_button("下载此图", "download")
        self.btn_download.clicked.connect(self.download)
        self.btn_copy = ghost_button("复制图片地址", "sheet")
        self.btn_copy.clicked.connect(self.copy_url)
        for b in (self.btn_open, self.btn_folder, self.btn_download, self.btn_copy):
            b.setMinimumHeight(36)
            info.addWidget(b)
        close_btn = ghost_button("关闭", "close")
        close_btn.clicked.connect(self.accept)
        close_btn.setMinimumHeight(36)
        info.addWidget(close_btn)
        root.addWidget(panel)

        self.setStyleSheet(f"QDialog{{background:{COLORS['bg']};}}")
        self.load_current()

    # ---------- 数据 ----------
    @property
    def row(self) -> Dict:
        return self.rows[self.index] if self.rows else {}

    def load_current(self) -> None:
        row = self.row
        if not row:
            return
        name = row.get("filename") or Path(row.get("path") or "").name or "未命名"
        self.name_label.setText(name)
        w, h = row.get("width") or 0, row.get("height") or 0
        size = row.get("size") or 0
        meta = []
        if w and h:
            meta.append(f"{w} × {h} 像素")
        if row.get("fmt"):
            meta.append(str(row["fmt"]).upper())
        if size:
            meta.append(_size_text(size))
        meta.append({"done": "已下载", "pending": "待下载", "failed": "下载失败", "skipped": "已跳过"}.get(row.get("status", ""), row.get("status", "")))
        self.meta.setText("  ·  ".join(meta))
        path = row.get("path") or ""
        self.path_label.setText(f"本地路径：{path}" if path else "本地路径：尚未下载")
        self.url_label.setText(f"图片地址：{row.get('url', '')}")
        self.counter.setText(f"{self.index + 1} / {len(self.rows)}")
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(self.index < len(self.rows) - 1)
        self.btn_open.setEnabled(bool(path) and Path(path).exists())
        self.btn_folder.setEnabled(bool(path) and Path(path).exists())
        self.btn_download.setVisible(row.get("status") != "done")
        self.show_image(row)

    def show_image(self, row: Dict) -> None:
        path = row.get("path") or ""
        if path and Path(path).exists():
            pm = QPixmap(path)
            if not pm.isNull():
                self._set_pixmap(pm)
                return
        if row.get("url", "").startswith("file:///"):
            p = Path(row["url"].replace("file:///", ""))
            pm = QPixmap(str(p))
            if not pm.isNull():
                self._set_pixmap(pm)
                return
        self.view.setPixmap(QPixmap())
        self.view.setText("正在加载网络预览…" if row.get("url") else "暂无预览")
        self.load_remote(row.get("url", ""))

    def load_remote(self, url: str) -> None:
        if not url.startswith("http"):
            self.view.setText("该图片暂无法预览，请先下载")
            return
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
        self._worker = RemotePreviewWorker(url, self)
        self._worker.loaded.connect(self.on_remote_loaded)
        self._worker.start()

    def on_remote_loaded(self, pm) -> None:
        if pm is None:
            self.view.setText("网络图片加载失败，可能已被删除或需要登录")
            return
        if isinstance(pm, QPixmap) and not pm.isNull():
            self._set_pixmap(pm)

    def _set_pixmap(self, pm: QPixmap) -> None:
        self._pixmap = pm
        area = self.scroll.viewport().size()
        scaled = pm.scaled(max(area.width() - 8, 300), max(area.height() - 8, 300), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.view.setText("")
        self.view.setPixmap(scaled)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._pixmap:
            self._set_pixmap(self._pixmap)

    # ---------- 操作 ----------
    def step(self, delta: int) -> None:
        new_index = self.index + delta
        if 0 <= new_index < len(self.rows):
            self.index = new_index
            self.load_current()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Left:
            self.step(-1)
        elif event.key() == Qt.Key_Right:
            self.step(1)
        elif event.key() == Qt.Key_Escape:
            self.accept()
        else:
            super().keyPressEvent(event)

    def open_file(self) -> None:
        path = self.row.get("path") or ""
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_folder(self) -> None:
        path = self.row.get("path") or ""
        if path:
            reveal_file(path)

    def copy_url(self) -> None:
        QApplication.clipboard().setText(self.row.get("url", ""))
        toast(self, "图片地址已复制", "success")

    def download(self) -> None:
        if self.on_download:
            self.on_download([self.row])
            toast(self, "已加入下载队列", "info")


def _size_text(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"
