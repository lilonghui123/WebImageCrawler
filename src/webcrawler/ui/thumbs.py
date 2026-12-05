"""异步缩略图加载：避免大批量图片加载时卡住界面。"""
from __future__ import annotations

import sys
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Dict, Optional, Tuple

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap


class _ThumbSignals(QObject):
    done = Signal(str, QImage, int)


class _ThumbTask(QRunnable):
    def __init__(self, path: str, size: int, signals: _ThumbSignals) -> None:
        super().__init__()
        self.path = path
        self.size = size
        self.signals = signals

    def run(self) -> None:
        try:
            reader = QImageReader(self.path)
            reader.setAutoTransform(True)
            original = reader.size()
            if original.isValid():
                scale = min(self.size / max(original.width(), 1), self.size / max(original.height(), 1), 1.0)
                target = QSize(max(1, int(original.width() * scale)), max(1, int(original.height() * scale)))
                reader.setScaledSize(target)
            img = reader.read()
            if img.isNull():
                # SVG 等格式回退
                img = QImage(self.path)
            if not img.isNull():
                if img.width() > self.size or img.height() > self.size:
                    img = img.scaled(self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.signals.done.emit(self.path, img, self.size)
        except Exception:
            pass


class ThumbnailLoader(QObject):
    """带内存缓存的缩略图加载器（最多 6 线程）。"""

    loaded = Signal(str, QPixmap)

    def __init__(self, threads: int = 6, cache_limit: int = 600, parent=None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(threads)
        self._cache: "OrderedDict[Tuple[str, int], QPixmap]" = OrderedDict()
        self._pending: set = set()
        self._cache_limit = cache_limit
        self._signals = _ThumbSignals()
        self._signals.done.connect(self._on_done)

    def cached(self, path: str, size: int) -> Optional[QPixmap]:
        return self._cache.get((path, size))

    def request(self, path: str, size: int = 300) -> None:
        key = (path, size)
        if key in self._cache or key in self._pending:
            return
        if not path or not Path(path).exists():
            return
        self._pending.add(key)
        self.pool.start(_ThumbTask(path, size, self._signals))

    def _on_done(self, path: str, img: QImage, size: int) -> None:
        key = (path, size)
        self._pending.discard(key)
        pm = QPixmap.fromImage(img)
        self._cache[key] = pm
        while len(self._cache) > self._cache_limit:
            self._cache.popitem(last=False)
        self.loaded.emit(path, pm)

    def clear(self) -> None:
        self._cache.clear()


def remote_to_pixmap(url: str, cache_dir: Path, timeout: int = 20) -> Optional[QPixmap]:
    """下载网络图片到缓存并返回 QPixmap（用于未下载图片的预览）。"""
    import hashlib

    cache_dir.mkdir(parents=True, exist_ok=True)
    name = hashlib.md5(url.encode("utf-8")).hexdigest()
    ext = Path(url.split("?")[0]).suffix or ".jpg"
    target = cache_dir / (name + ext)
    if not target.exists():
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 WebImageCrawler/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        target.write_bytes(data)
    pm = QPixmap(str(target))
    return pm if not pm.isNull() else None
