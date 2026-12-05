"""内置浏览器端到端测试：真实加载网页 → 渲染后提取图片 → 自动下载落盘。"""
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

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.ui.main_window import PAGE_BROWSER, PAGE_BROWSE, MainWindow  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402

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

    # 1) 通过导航进入内置浏览器
    win.switch_page(PAGE_BROWSER)
    page = win.browser
    print("browser page:", page.__class__.__name__, "view:", bool(page.view))

    # 2) 真实加载网页
    page.open_url("http://127.0.0.1:8765/index.html")
    loaded = wait_until(lambda: page.view.url().toString().endswith("index.html")
                        and page.view.title() != "", app, 40)
    print("loaded:", loaded, "title:", page.view.title(), "url:", page.view.url().toString())
    assert loaded and page.view.url().toString().endswith("index.html")

    # 3) 提取图片（不下载）
    page.extract(auto=False)
    ok = wait_until(lambda: page.btn_extract.isEnabled(), app, 30)
    assert ok, "extract timeout"
    tasks = db.list_tasks(5)
    assert tasks, "未创建任务"
    task_id = tasks[0]["id"]
    rows = db.list_images(task_id=task_id)
    print("extracted images:", len(rows), "task:", tasks[0]["name"])
    for r in rows[:6]:
        print("   ", r["url"])
    assert len(rows) >= 6, len(rows)
    assert all(r["url"].startswith("http") for r in rows)

    # 4) 截图
    win.switch_page(PAGE_BROWSE)
    win.browse.set_task(task_id)
    for _ in range(30):
        app.processEvents()
        time.sleep(0.02)
    win.grab().save(str(OUT / "live_browser_extract.png"))

    win.switch_page(PAGE_BROWSER)
    for _ in range(30):
        app.processEvents()
        time.sleep(0.02)
    win.grab().save(str(OUT / "live_browser.png"))

    # 5) 提取并下载：验证真正落盘
    page.extract(auto=True)
    wait_until(lambda: page.btn_extract.isEnabled(), app, 30)
    done = wait_until(lambda: win.manager.running_count() == 0
                      and (db.get_task(task_id) or {}).get("status") in ("done", "error", "stopped"),
                      app, 90)
    app.processEvents()
    task = db.get_task(task_id) or {}
    files = [p for p in (TMP / "downloads").rglob("*") if p.is_file()]
    print("download finished:", done, "status:", task.get("status"),
          "done:", task.get("done"), "failed:", task.get("failed"), "files:", len(files))
    for f in sorted(files):
        print("   ", f.name)
    assert task.get("done", 0) >= 4, task
    assert len(files) >= 4

    win.close()
    srv.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    print("BROWSER E2E PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
