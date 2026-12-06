"""Edge WebView2 浏览器端到端测试：真实加载 → 提取 10 张图片 → 自动下载落盘。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="wic_browser_"))
os.environ["APPDATA"] = str(TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.ui.main_window import PAGE_BROWSER, PAGE_LIBRARY, MainWindow  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402
from webcrawler.ui.winshot import capture_window  # noqa: E402

SITE = BASE / "tests" / "site"
OUT = BASE / "screenshots"
OUT.mkdir(exist_ok=True)


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def translate_path(self, path):
        return str(SITE / path.split("?")[0].lstrip("/"))


def wait_until(predicate, app, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.05)
    return False


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(qss(COLORS["accent"]))

    cfg = Config(TMP / "config.json")
    cfg.update({"download_dir": str(TMP / "downloads"), "max_concurrent": 4, "delay": 0,
                "timeout": 8, "retries": 1, "filter_duplicate": True, "min_width": 0,
                "min_height": 0, "min_size": 0})
    win = MainWindow(cfg)
    win.resize(1440, 900)
    win.show()
    app.processEvents()

    win.switch_page(PAGE_BROWSER)
    page = win.browser
    print("browser page:", page.__class__.__name__, "host:", page._host_path)
    assert page._use_webview, "WebViewBrowserHost.exe 缺失"
    assert wait_until(lambda: page._ready, app, 40), "WebView2 启动超时"

    page.open_url("http://127.0.0.1:8765/index.html")
    loaded = wait_until(lambda: page._page_url.endswith("index.html"), app, 40)
    print("loaded:", loaded, "title:", page._page_title, "url:", page._page_url)
    assert loaded

    # 提取并下载：宿主右侧面板“下载全部”会通过 IPC 发送 selection
    page.extract(auto=True)
    ok = wait_until(lambda: page._last_task_id is not None, app, 40)
    assert ok, "extract timeout"
    task_id = int(page._last_task_id)
    task = db.get_task(task_id) or {}
    rows = db.list_images(task_id=task_id)
    print("extracted images:", len(rows), "task:", task.get("name"))
    assert len(rows) >= 8, len(rows)

    done = wait_until(lambda: win.manager.running_count() == 0
                      and (db.get_task(task_id) or {}).get("status") in ("done", "error", "stopped"),
                      app, 120)
    app.processEvents()
    task = db.get_task(task_id) or {}
    files = [p for p in (TMP / "downloads").rglob("*") if p.is_file()]
    print("download finished:", done, "status:", task.get("status"),
          "done:", task.get("done"), "failed:", task.get("failed"), "files:", len(files))
    assert task.get("done", 0) >= 6, task
    assert len(files) >= 6

    win.switch_page(PAGE_BROWSER)
    for _ in range(30):
        app.processEvents()
        time.sleep(0.05)
    capture_window(win, OUT / "webview_browser_e2e.png")

    win.switch_page(PAGE_LIBRARY)
    win.library.reload()
    for _ in range(30):
        app.processEvents()
        time.sleep(0.03)
    win.grab().save(str(OUT / "webview_library_e2e.png"))

    win.close()
    app.processEvents()
    srv.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    print("WEBVIEW2 BROWSER E2E PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
