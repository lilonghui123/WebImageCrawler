"""Edge 浏览器中心：Microsoft Edge WebView2（Chromium）完整浏览器 + 图片采集。

浏览器标签页、地址栏、配置文件、下载中心、右键菜单和右侧图片面板由随程序分发的
WebViewBrowserHost.exe（.NET 8 + 官方 WebView2 SDK）提供；Qt 负责页面容器、状态栏
和与爬虫下载管理器的安全 IPC。图片提取使用 WebView2 的 ExecuteScriptAsync，
不使用 QtWebEngine，也不会把 WebView2 Runtime 宣称为完整独立 Edge 应用。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QProcess, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...config import Config, data_dir
from ...db import db
from ...services.task_manager import TaskManager
from ..theme import COLORS
from ..utils import normalize_url_input
from ..widgets import PageHeader, ghost_button, primary_button, toast
from .base import Page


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


def webview_host_path() -> Optional[Path]:
    """定位 WebViewBrowserHost.exe：打包后在 _MEIPASS/webview，开发时在 webview_browser/publish。"""
    candidates: List[Path] = []
    base = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", "") else None
    if base:
        candidates += [base / "webview" / "WebViewBrowserHost.exe", base / "WebViewBrowserHost.exe"]
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / "webview_browser" / "publish" / "WebViewBrowserHost.exe")
        candidates.append(parent / "webview_browser" / "bin" / "Release" / "net8.0-windows" / "win-x64" / "WebViewBrowserHost.exe")
        if parent.name == "src":
            break
    candidates.append(Path.cwd() / "webview_browser" / "publish" / "WebViewBrowserHost.exe")
    fixed = Path(r"D:\网页爬虫图片\webview_browser\publish\WebViewBrowserHost.exe")
    candidates.append(fixed)
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


class BrowserPage(Page):
    extract_done = Signal(int, int, bool)   # task_id, count, auto_download

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self.view = None  # 兼容旧调用方；本页不再使用 QtWebEngine
        self._host_path = webview_host_path()
        self._proc: Optional[QProcess] = None
        self._started = False
        self._ready = False
        self._failed = False
        self._started_at = 0.0
        self._pending_url = ""
        self._page_url = ""
        self._page_title = ""
        self._stdout_buf = ""
        self._last_task_id: Optional[int] = None
        self._last_page = ""
        self._pending_auto = False
        self._use_webview = self._host_path is not None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        header = PageHeader(
            "Edge 浏览器中心",
            "Microsoft Edge WebView2（Chromium）完整浏览器：多标签、登录态、下载中心与网页图片采集",
        )
        self.btn_extract = ghost_button("提取到右侧面板", "image")
        self.btn_extract.clicked.connect(lambda: self.extract(auto=False))
        self.btn_extract_dl = primary_button("提取并下载", "download")
        self.btn_extract_dl.clicked.connect(lambda: self.extract(auto=True))
        header.add_action(self.btn_extract)
        header.add_action(self.btn_extract_dl)
        root.addWidget(header)

        self.container = QFrame()
        self.container.setObjectName("Card")
        self.container.setStyleSheet(
            f"#Card{{background:{COLORS['bg_alt']};border:1px solid {COLORS['border']};border-radius:10px;}}"
        )
        cont_lay = QVBoxLayout(self.container)
        cont_lay.setContentsMargins(1, 1, 1, 1)
        cont_lay.setSpacing(0)
        self._cont_lay = cont_lay

        self.host_widget = QWidget(self.container)
        self.host_widget.setObjectName("WebView2Host")
        self.host_widget.setStyleSheet("background:#121418;")
        self.host_widget.setAttribute(Qt.WA_NativeWindow, True)
        self.host_widget.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.host_widget.setAttribute(Qt.WA_DontCreateNativeAncestors, False)
        self.host_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.host_widget.setMinimumSize(480, 320)
        cont_lay.addWidget(self.host_widget)
        root.addWidget(self.container, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"color:{COLORS['text_dim']}; font-size:10px;")
        footer.addWidget(self.status_dot)
        self.status_label = QLabel("正在启动 Edge WebView2 浏览器…")
        self.status_label.setObjectName("Dim")
        footer.addWidget(self.status_label, 1)
        self.hint_label = QLabel("标签页 / 地址栏 / 下载中心 / 右键图片菜单均在浏览器内")
        self.hint_label.setObjectName("Dim")
        footer.addWidget(self.hint_label)
        root.addLayout(footer)

        self._poll = QTimer(self)
        self._poll.setInterval(1200)
        self._poll.timeout.connect(self._poll_status)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)
        if not self._use_webview:
            self._show_missing_host()

    # ---------- 宿主生命周期 ----------
    def _show_missing_host(self) -> None:
        self.status_dot.setStyleSheet(f"color:{COLORS['danger']}; font-size:10px;")
        self.status_label.setText("未找到 WebViewBrowserHost.exe，请重新安装或重新打包")
        self.btn_extract.setEnabled(False)
        self.btn_extract_dl.setEnabled(False)
        label = QLabel(
            "缺少 Edge WebView2 浏览器宿主组件。\n"
            "本程序不会回退到 QtWebEngine；请使用安装包修复安装，或确认 webview_browser\\publish 目录存在。"
        )
        label.setAlignment(Qt.AlignCenter)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        self._cont_lay.addWidget(label)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._use_webview and not self._started:
            QTimer.singleShot(120, self._start_host)

    def _start_host(self) -> None:
        if self._started or self._host_path is None:
            return
        self._started = True
        self._started_at = time.time()
        hwnd = int(self.host_widget.winId())
        target = self._pending_url or BING_HOME
        profile = str(self.config.get("browser_profile") or "Default")
        args = [
            "--parent-hwnd", str(hwnd),
            "--url", target,
            "--data-dir", str(data_dir() / "webview2"),
            "--profile", profile,
        ]
        fixed = str(self.config.get("webview2_fixed_runtime") or "").strip()
        if fixed and Path(fixed).is_dir():
            args += ["--fixed-runtime", fixed]
        if str(self.config.get("browser_incognito") or "").lower() in ("1", "true", "yes"):
            args.append("--incognito")

        proc = QProcess(self)
        proc.setProgram(str(self._host_path))
        proc.setArguments(args)
        proc.setProcessChannelMode(QProcess.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.started.connect(lambda: self.status_label.setText("WebView2 正在初始化…"))
        proc.errorOccurred.connect(self._on_host_error)
        proc.finished.connect(self._on_host_finished)
        self._proc = proc
        self.status_label.setText("正在启动 Microsoft Edge WebView2 …")
        self.status_dot.setStyleSheet(f"color:{COLORS['warn']}; font-size:10px;")
        proc.start()
        if not proc.waitForStarted(5000):
            self._on_host_error()
            return
        self._poll.start()

    def _on_host_error(self, *_args) -> None:
        if self._ready:
            return
        self._failed = True
        msg = self._proc.errorString() if self._proc else "无法启动"
        self.status_dot.setStyleSheet(f"color:{COLORS['danger']}; font-size:10px;")
        self.status_label.setText(f"浏览器宿主启动失败：{msg}")
        toast(self, f"Edge WebView2 启动失败：{msg}", "error")

    def _on_host_finished(self, *_args) -> None:
        self._ready = False
        self._poll.stop()
        if not self._failed:
            self.status_dot.setStyleSheet(f"color:{COLORS['text_dim']}; font-size:10px;")
            self.status_label.setText("Edge 浏览器已关闭 · 重新进入本页可再次启动")

    def _poll_status(self) -> None:
        if self._ready or self._failed:
            return
        if self._proc is None or self._proc.state() == QProcess.NotRunning:
            return
        if time.time() - self._started_at > 30:
            self._failed = True
            self.status_dot.setStyleSheet(f"color:{COLORS['danger']}; font-size:10px;")
            self.status_label.setText("WebView2 初始化超时，请检查 Runtime 或重新进入本页")
            self._poll.stop()

    # ---------- IPC ----------
    def _send(self, payload: Dict[str, Any]) -> bool:
        if self._proc is None or self._proc.state() == QProcess.NotRunning:
            return False
        try:
            data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            self._proc.write(data)
            self._proc.waitForBytesWritten(800)
            return True
        except Exception:
            return False

    def _read_stdout(self) -> None:
        if self._proc is None:
            return
        text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buf += text
        while "\n" in self._stdout_buf:
            line, self._stdout_buf = self._stdout_buf.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                self._handle_event(json.loads(line))
            except Exception:
                continue

    def _read_stderr(self) -> None:
        if self._proc is None:
            return
        text = bytes(self._proc.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if text:
            # 只记录宿主运行诊断，绝不记录网页密码/Cookie
            print("[WebViewBrowser]", text[-800:])

    def _handle_event(self, data: Dict[str, Any]) -> None:
        event = str(data.get("event") or "")
        if event == "ready":
            self._ready = True
            self._failed = False
            self._poll.stop()
            self.status_dot.setStyleSheet(f"color:{COLORS['success']}; font-size:10px;")
            version = str(data.get("version") or "").split(" ")[0]
            profile = str(data.get("profile") or "Default")
            self.status_label.setText(f"WebView2 已就绪 · {version} · 配置文件 {profile}")
            if self._pending_url:
                url, self._pending_url = self._pending_url, ""
                self._send({"cmd": "navigate", "url": url})
            return
        if event == "state":
            self._page_url = str(data.get("url") or "")
            self._page_title = str(data.get("title") or "")
            if self._page_url:
                host = urllib.parse.urlsplit(self._page_url).netloc
                title = self._page_title.strip() or host
                self.status_label.setText(f"已加载 · {title[:58]} · {host}")
            return
        if event == "images":
            count = int(data.get("count") or 0)
            self._page_url = str(data.get("url") or self._page_url)
            self._page_title = str(data.get("title") or self._page_title)
            self.btn_extract.setEnabled(True)
            self.btn_extract_dl.setEnabled(True)
            self.status_label.setText(f"已提取 {count} 张图片 · 右侧面板可勾选后发送")
            if count == 0:
                toast(self, "当前网页未发现可采集图片，可滚动加载后重试", "warn")
            return
        if event == "selection":
            urls = [str(u) for u in (data.get("urls") or []) if str(u).lower().startswith(("http://", "https://"))]
            action = str(data.get("action") or "download_selected")
            if not urls:
                return
            page_url = str(data.get("page_url") or self._page_url)
            title = str(data.get("page_title") or self._page_title)
            auto = action in ("download_all", "download_one", "library")
            self._ingest(urls, auto=auto, page_url=page_url, title=title)
            return
        if event == "profile":
            profile = str(data.get("profile") or "Default")
            self.status_label.setText(f"已切换浏览器配置文件：{profile}")
            return
        if event == "error":
            msg = str(data.get("message") or "未知错误")
            self.status_dot.setStyleSheet(f"color:{COLORS['danger']}; font-size:10px;")
            self.status_label.setText(msg[:160])
            self.btn_extract.setEnabled(True)
            self.btn_extract_dl.setEnabled(True)
            return

    # ---------- 对外操作 ----------
    def load_home(self) -> None:
        self.open_url(BING_HOME)

    def navigate(self) -> None:
        self.open_url(self._pending_url or BING_HOME)

    def open_url(self, url: str) -> None:
        url = (url or "").strip()
        if not url:
            return
        if not url.startswith(("http://", "https://", "file://", "about:")):
            url = bing_target(url)
        self._pending_url = url
        if self._ready:
            self._pending_url = ""
            self._send({"cmd": "navigate", "url": url})
            self.status_label.setText(f"正在打开 {url} …")
        elif not self._started:
            self._start_host()

    def go_back(self) -> None:
        self._send({"cmd": "back"})

    def go_forward(self) -> None:
        self._send({"cmd": "forward"})

    def reload_page(self) -> None:
        self._send({"cmd": "reload"})

    def extract(self, auto: bool = False) -> None:
        if not self._ready:
            toast(self, "WebView2 正在启动，请稍候再提取", "warn")
            return
        self._pending_auto = bool(auto)
        self.btn_extract.setEnabled(False)
        self.btn_extract_dl.setEnabled(False)
        self.status_label.setText("正在通过 WebView2 分析当前网页图片…")
        self._send({"cmd": "extract", "auto": bool(auto)})
        QTimer.singleShot(12000, self._restore_extract_buttons)

    def _restore_extract_buttons(self) -> None:
        self.btn_extract.setEnabled(True)
        self.btn_extract_dl.setEnabled(True)

    # ---------- 图片入库 ----------
    def _ingest(self, urls: List[str], auto: bool, page_url: str, title: str) -> None:
        if not urls:
            return
        # 去重并保留顺序
        seen = set()
        uniq: List[str] = []
        for u in urls:
            if u not in seen:
                seen.add(u)
                uniq.append(u)
        page_url = page_url or self._page_url
        title = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or urllib.parse.urlsplit(page_url).netloc).strip() or "网页"
        settings = self.config.as_dict()
        settings["depth"] = 0
        name = f"浏览器 · {title[:40]} · {time.strftime('%H-%M')}"
        folder = Path(self.config.download_dir) / name

        reuse = self._last_task_id if (self._last_page == page_url and self._last_task_id) else None
        task = db.get_task(reuse) if reuse else None
        if task:
            task_id = int(reuse)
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
        total = int((db.get_task(task_id) or {}).get("total", 0))
        self.status_label.setText(f"已发送 {len(uniq)} 张图片（新增 {added}）· 任务「{name}」")
        self.extract_done.emit(task_id, total, auto)

    # ---------- 关闭 ----------
    def shutdown(self) -> None:
        self._poll.stop()
        if self._proc is None:
            return
        if self._proc.state() != QProcess.NotRunning:
            try:
                self._send({"cmd": "shutdown"})
            except Exception:
                pass
            if not self._proc.waitForFinished(2500):
                pid = int(self._proc.processId() or 0)
                if pid:
                    try:
                        subprocess.run(
                            ["taskkill", "/PID", str(pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            timeout=5,
                        )
                    except Exception:
                        pass
                self._proc.kill()
                self._proc.waitForFinished(1200)
