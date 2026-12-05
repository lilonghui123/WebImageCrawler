"""UI 端到端测试：通过真实界面完成一次采集 + 下载，并截图。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="wic_ui_"))
os.environ["APPDATA"] = str(TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402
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
                "timeout": 8, "retries": 1, "depth": 0, "pagination": True,
                "filter_duplicate": True})
    win = MainWindow(cfg)
    win.resize(1440, 900)
    win.show()
    app.processEvents()

    win.switch_page(0)
    win.home.url_edit.setText("http://127.0.0.1:8765/index.html")
    win.home.depth_spin.setValue(0)
    win.home.conc_spin.setValue(4)
    win.home.start_crawl()
    print("started task:", win.home.current_task_id)

    ok = wait_until(lambda: win.manager.running_count() == 0 and win.home.current_task_id is not None
                    and (db.get_task(win.home.current_task_id) or {}).get("status") in ("done", "stopped", "error"),
                    app, 90)
    app.processEvents()
    task = db.get_task(win.home.current_task_id) or {}
    print("wait done:", ok, "status:", task.get("status"), "total:", task.get("total"),
          "done:", task.get("done"), "failed:", task.get("failed"))

    # 首页截图（有真实数据）
    for _ in range(20):
        app.processEvents()
        time.sleep(0.05)
    win.grab().save(str(OUT / "live_home.png"))

    win.switch_page(3)
    win.browse.set_task(win.home.current_task_id)
    for i in range(60):
        app.processEvents()
        time.sleep(0.05)
    win.grab().save(str(OUT / "live_browse.png"))

    win.switch_page(4)
    app.processEvents()
    win.grab().save(str(OUT / "live_tasks.png"))

    win.switch_page(5)
    app.processEvents()
    win.grab().save(str(OUT / "live_manage.png"))

    win.switch_page(6)
    app.processEvents()
    win.grab().save(str(OUT / "live_history.png"))

    win.switch_page(1)
    app.processEvents()
    win.grab().save(str(OUT / "live_crawl.png"))

    files = [p for p in (TMP / "downloads").rglob("*") if p.is_file()]
    print("downloaded files:", len(files))
    for f in sorted(files):
        print("  ", f.relative_to(TMP / "downloads"))

    for row in db.list_images(task_id=win.home.current_task_id):
        if row["status"] != "done":
            print("FAILED ROW:", row["url"], "->", row["status"], row["error"])

    assert task.get("done", 0) >= 5, task
    assert len(files) >= 5
    win.close()
    srv.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    print("UI E2E PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())


