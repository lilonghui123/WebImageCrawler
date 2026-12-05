"""内置 Bing 浏览器：QtWebEngine 渲染真实网页，地址栏可直接 Bing 搜索并从 DOM 提取图片。"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ...config import Config, data_dir
from ...db import db
from ...services.task_manager import TaskManager
from .. import icons
from ..theme import COLORS
from ..utils import normalize_url_input
from ..widgets import IconButton, PageHeader, ghost_button, primary_button, toast
from .base import Page

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView

    WEBENGINE_AVAILABLE = True
except Exception:  # pragma: no cover
    WEBENGINE_AVAILABLE = False
    QWebEngineView = None  # type: ignore
    QWebEnginePage = None  # type: ignore
    QWebEngineProfile = None  # type: ignore


EXTRACT_JS = r"""
(function () {
  const urls = new Set();
  const add = (u) => {
    if (!u) return;
    u = String(u).trim();
    if (!u || u.startsWith('data:') || u.startsWith('blob:') || u.startsWith('javascript:')) return;
    try { urls.add(new URL(u, document.baseURI).href); } catch (e) {}
  };
  const parseSet = (v) => {
    if (!v) return;
    v.split(',').forEach((part) => {
      const bits = part.trim().split(/\s+/);
      if (bits[0]) add(bits[0]);
    });
  };
  document.querySelectorAll('img').forEach((img) => {
    add(img.currentSrc);
    add(img.getAttribute('src'));
    ['data-src', 'data-original', 'data-lazy-src', 'data-lazy', 'data-echo', 'data-url',
     'data-image', 'data-actualsrc', 'data-original-src', 'data-hi-res-src', 'data-large-src']
      .forEach((a) => add(img.getAttribute(a)));
    parseSet(img.getAttribute('srcset'));
    parseSet(img.getAttribute('data-srcset'));
  });
  document.querySelectorAll('source').forEach((s) => {
    parseSet(s.getAttribute('srcset'));
    add(s.getAttribute('src'));
  });
  document.querySelectorAll('meta[property="og:image"], meta[name="twitter:image"]')
    .forEach((m) => add(m.getAttribute('content')));
  let scanned = 0;
  const all = document.querySelectorAll('*');
  for (const el of all) {
    if (scanned++ > 4000) break;
    const bg = window.getComputedStyle(el).backgroundImage;
    if (bg && bg !== 'none' && bg.indexOf('url(') >= 0) {
      const matches = bg.match(/url\((['"]?)([^'")]+)\1\)/g) || [];
      matches.forEach((m) => add(m.replace(/^url\(['"]?/, '').replace(/['"]?\)$/, '')));
    }
  }
  return JSON.stringify(Array.from(urls));
})()
"""


BING_HOME = "https://cn.bing.com/?mkt=zh-CN"
BING_SEARCH = "https://cn.bing.com/search?q={query}&mkt=zh-CN"


def _looks_like_url(text: str) -> bool:
    text = (text or "").strip()
    if not text or " " in text:
        return False
    if text.startswith(("http://", "https://", "file://", "about:")):
        return True
    return bool(re.match(r"^(?:[\w-]+\.)+[a-zA-Z]{2,}(?::\d+)?(?:/.*)?$", text))


def bing_target(text: str) -> str:
    """地址栏同时承担网址与 Bing 搜索：像网址就直接访问，否则走 Bing。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    if _looks_like_url(raw):
        return raw if raw.startswith(("http://", "https://", "file://", "about:")) else "https://" + raw
    return BING_SEARCH.format(query=urllib.parse.quote(raw))


class BrowserPage(Page):
    extract_done = Signal(int, int, bool)   # task_id, count, auto_download
    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.view: Optional[QWebEngineView] = None
        self._pending_auto = False
        self._is_home = True
        self._last_task_id: Optional[int] = None
        self._last_page = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        header = PageHeader("Bing 内置浏览器", "QtWebEngine + Bing 内核：地址栏直接搜索或访问网页，所见即所得提取真实图片")
        self.btn_extract = ghost_button("提取图片", "image")
        self.btn_extract.clicked.connect(lambda: self.extract(auto=False))
        self.btn_extract_dl = primary_button("提取并下载", "download")
        self.btn_extract_dl.clicked.connect(lambda: self.extract(auto=True))
        header.add_action(self.btn_extract)
        header.add_action(self.btn_extract_dl)
        root.addWidget(header)

        # 地址栏
        bar = QFrame()
        bar.setObjectName("Card")
        bar.setStyleSheet(
            f"#Card{{background:{COLORS['card']};border:1px solid {COLORS['border']};border-radius:10px;}}"
        )
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(8, 6, 10, 6)
        bar_lay.setSpacing(4)

        self.btn_back = IconButton("back", "后退")
        self.btn_back.clicked.connect(self.go_back)
        self.btn_forward = IconButton("forward", "前进")
        self.btn_forward.clicked.connect(self.go_forward)
        self.btn_reload = IconButton("refresh", "刷新")
        self.btn_reload.clicked.connect(self.reload_page)
        self.btn_home = IconButton("home", "Bing 首页")
        self.btn_home.clicked.connect(self.load_home)
        for b in (self.btn_back, self.btn_forward, self.btn_reload, self.btn_home):
            bar_lay.addWidget(b)

        self.url_edit = QLineEdit()
        self.url_edit.setObjectName("Search")
        self.url_edit.setPlaceholderText("Bing 搜索：输入关键词并回车；或输入网址，例如 https://example.com/gallery")
        self.url_edit.returnPressed.connect(self.navigate)
        self.url_edit.setMinimumHeight(34)
        bar_lay.addWidget(self.url_edit, 1)

        self.btn_go = primary_button("搜索 / 访问", "external")
        self.btn_go.setFixedHeight(34)
        self.btn_go.clicked.connect(self.navigate)
        bar_lay.addWidget(self.btn_go)

        self.chk_auto = QCheckBox("提取后自动下载")
        bar_lay.addWidget(self.chk_auto)
        root.addWidget(bar)

        # 加载进度
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(3)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar{background:transparent;border:none;border-radius:0px;}"
            f"QProgressBar::chunk{{background:{COLORS['accent']};border-radius:0px;}}"
        )
        self.progress.hide()
        root.addWidget(self.progress)

        # 浏览器视图
        self.container = QFrame()
        self.container.setObjectName("Card")
        self.container.setStyleSheet(
            f"#Card{{background:{COLORS['bg_alt']};border:1px solid {COLORS['border']};border-radius:10px;}}"
        )
        cont_lay = QVBoxLayout(self.container)
        cont_lay.setContentsMargins(1, 1, 1, 1)
        cont_lay.setSpacing(0)

        if WEBENGINE_AVAILABLE:
            self.view = QWebEngineView()
            profile = QWebEngineProfile.defaultProfile()
            profile.setHttpUserAgent(str(config.get("user_agent")))
            profile.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
            try:
                profile.setCachePath(str(data_dir() / "webengine" / "cache"))
                profile.setPersistentStoragePath(str(data_dir() / "webengine" / "storage"))
            except Exception:
                pass
            page = self.view.page()
            page.setBackgroundColor(QColor(COLORS["bg_alt"]))
            settings = page.settings()
            settings.setAttribute(QWebEngineSettings.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.LocalStorageEnabled, True)
            settings.setAttribute(QWebEngineSettings.ScrollAnimatorEnabled, True)
            settings.setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
            page.profile().downloadRequested.connect(self._on_download_requested)
            self.view.loadFinished.connect(self._on_loaded)
            self.view.loadProgress.connect(self._on_progress)
            self.view.urlChanged.connect(self._on_url_changed)
            self.view.titleChanged.connect(lambda *_: self._update_status())
            cont_lay.addWidget(self.view)
        else:
            hint = QLabel("内置浏览器组件（QtWebEngine）未安装，无法使用网页预览与渲染提取。")
            hint.setAlignment(Qt.AlignCenter)
            hint.setObjectName("Muted")
            cont_lay.addWidget(hint)
            self.btn_extract.setEnabled(False)
            self.btn_extract_dl.setEnabled(False)
        root.addWidget(self.container, 1)

        # 状态条
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"color:{COLORS['text_dim']}; font-size:10px;")
        footer.addWidget(self.status_dot)
        self.status_label = QLabel("就绪 · 输入网址开始浏览")
        self.status_label.setObjectName("Dim")
        footer.addWidget(self.status_label, 1)
        self.hint_label = QLabel("提示：可先用浏览器确认图片，再一键提取下载")
        self.hint_label.setObjectName("Dim")
        footer.addWidget(self.hint_label)
        root.addLayout(footer)

        if self.view is not None:
            self.load_home()

    # ---------- 导航 ----------
    def load_home(self) -> None:
        if self.view is None:
            return
        self._is_home = False
        self.url_edit.setText(BING_HOME)
        self.view.setUrl(QUrl(BING_HOME))
        self.status_label.setText("正在打开 Bing 首页 …")

    def navigate(self) -> None:
        if self.view is None:
            return
        target = bing_target(self.url_edit.text())
        if not target:
            toast(self, "请输入关键词或网址", "warn")
            return
        self._is_home = False
        self.url_edit.setText(target)
        self.view.setUrl(QUrl(target))
        if "bing.com/search" in target:
            self.status_label.setText(f"Bing 搜索中：{self.url_edit.text()}")
        else:
            self.status_label.setText(f"正在加载 {target} …")

    def open_url(self, url: str) -> None:
        self.url_edit.setText(url)
        self.navigate()

    def go_back(self) -> None:
        if self.view and self.view.history().canGoBack():
            self.view.back()

    def go_forward(self) -> None:
        if self.view and self.view.history().canGoForward():
            self.view.forward()

    def reload_page(self) -> None:
        if self.view:
            self.view.reload()

    # ---------- 事件 ----------
    def _on_progress(self, value: int) -> None:
        if value <= 0 or value >= 100:
            self.progress.hide()
        else:
            self.progress.show()
            self.progress.setValue(value)

    def _on_url_changed(self, url: QUrl) -> None:
        if url.toString() and url.toString() != "about:blank":
            self.url_edit.setText(url.toString())

    def _on_loaded(self, ok: bool) -> None:
        self.progress.hide()
        self.progress.setValue(100)
        self.btn_back.setEnabled(bool(self.view and self.view.history().canGoBack()))
        self.btn_forward.setEnabled(bool(self.view and self.view.history().canGoForward()))
        if ok:
            self.status_dot.setStyleSheet(f"color:{COLORS['success']}; font-size:10px;")
            self.status_label.setText("加载完成 · 可直接提取页面图片")
            self._update_status()
        else:
            self.status_dot.setStyleSheet(f"color:{COLORS['danger']}; font-size:10px;")
            self.status_label.setText("页面加载失败：请检查网址、网络或代理设置")

    def _update_status(self) -> None:
        if self.view is None:
            return
        title = (self.view.title() or "").strip()
        host = urllib.parse.urlsplit(self.view.url().toString()).netloc
        if title:
            self.status_label.setText(f"加载完成 · {title[:60]}  ·  {host}")

    def _on_download_requested(self, item) -> None:
        item.cancel()
        toast(self, "浏览器内不支持直接下载附件，请用「提取图片」保存网页图片", "info")

    # ---------- 提取 ----------
    def extract(self, auto: bool = False) -> None:
        if self.view is None:
            return
        if self._is_home or self.view.url().toString() in ("", "about:blank"):
            toast(self, "请先打开一个网页", "warn")
            return
        self._pending_auto = auto or self.chk_auto.isChecked()
        self.btn_extract.setEnabled(False)
        self.btn_extract_dl.setEnabled(False)
        self.status_label.setText("正在从渲染后的页面提取图片…")
        self.view.page().runJavaScript(EXTRACT_JS, 0, self._on_extracted)

    def _on_extracted(self, result: Any) -> None:
        self.btn_extract.setEnabled(True)
        self.btn_extract_dl.setEnabled(True)
        raw: Any = result
        if isinstance(result, str):
            try:
                raw = json.loads(result) if result.strip() else []
            except Exception:
                raw = [result] if result.startswith("http") else []
        urls: List[str] = []
        if isinstance(raw, list):
            for u in raw:
                if isinstance(u, str) and u.lower().startswith(("http://", "https://")):
                    urls.append(u)
        # 去重并保留顺序
        seen = set()
        uniq = []
        for u in urls:
            if u not in seen:
                seen.add(u)
                uniq.append(u)
        if not uniq:
            self.status_label.setText("当前页面没有找到可提取的图片")
            toast(self, "当前页面未发现图片，可滚动页面加载更多后重试", "warn")
            return

        page_url = self.view.url().toString() if self.view else ""
        title = ((self.view.title() if self.view else "") or urllib.parse.urlsplit(page_url).netloc)[:40]
        title = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title).strip() or "网页"
        settings = self.config.as_dict()
        settings["depth"] = 0
        name = f"浏览器 · {title} · {time.strftime('%H-%M')}"
        folder = Path(self.config.download_dir) / name

        # 同一页面重复提取时复用任务，避免产生大量重复任务
        reuse = self._last_task_id if (self._last_page == page_url and self._last_task_id) else None
        task = db.get_task(reuse) if reuse else None
        if task:
            task_id = reuse
            name = task["name"]
        else:
            try:
                task_id = self.manager.create_task([page_url], name=name, settings=settings, save_dir=str(folder))
            except Exception as exc:
                self.status_label.setText(f"创建任务失败：{exc}")
                toast(self, f"创建任务失败：{exc}", "error")
                return
            self._last_task_id = task_id
            self._last_page = page_url
        rows = [
            {"url": u, "fmt": "", "page_url": page_url, "referer": page_url, "status": "pending"}
            for u in uniq
        ]
        added = db.add_images(task_id, rows)
        db.refresh_task_counts(task_id)
        total = (db.get_task(task_id) or {}).get("total", 0)
        self.status_label.setText(f"已提取 {total} 张图片（新增 {added}）· 任务「{name}」")
        self.extract_done.emit(task_id, total, self._pending_auto)
        if not self._pending_auto:
            toast(self, f"已提取 {total} 张图片，可在图片浏览中勾选下载", "success")
