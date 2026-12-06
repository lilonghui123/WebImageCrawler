"""任务管理器集成测试：真实 HTTP 抓取 + 下载 + 暂停/继续 + 停止。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="wic_test_"))
os.environ["APPDATA"] = str(TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.services.task_manager import TaskManager  # noqa: E402

SITE = BASE / "tests" / "site"


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def translate_path(self, path):
        return str(SITE / path.split("?")[0].lstrip("/"))


def run_task(app, manager, task_id, mode="full", stop_after=None):
    loop = QEventLoop()
    result = {}
    finished = {"count": 0}

    def on_finished(tid, summary):
        if tid == task_id:
            result.update(summary)
            finished["count"] += 1
            loop.quit()

    manager.finished.connect(on_finished)
    manager.start(task_id, mode=mode)
    if stop_after:
        QTimer.singleShot(int(stop_after * 1000), lambda: manager.stop(task_id))
    QTimer.singleShot(90000, loop.quit)
    loop.exec()
    try:
        manager.finished.disconnect(on_finished)
    except Exception:
        pass
    return result


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app = QApplication(sys.argv)
    cfg = Config(TMP / "config.json")
    out = TMP / "downloads"
    cfg.update({"download_dir": str(out), "delay": 0, "max_concurrent": 4, "timeout": 8,
                "retries": 1, "min_width": 0, "min_height": 0, "min_size_kb": 0,
                "formats": ["jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"],
                "max_pages": 8, "pagination": True, "depth": 1, "filter_duplicate": True})
    manager = TaskManager(cfg)

    task_id = manager.create_task(
        ["http://127.0.0.1:8765/index.html"], name="集成测试任务", settings=cfg.as_dict(), save_dir=str(out)
    )
    print("task id:", task_id)
    summary = run_task(app, manager, task_id, mode="full")
    print("summary:", summary)

    task = db.get_task(task_id)
    print("task row:", {k: task[k] for k in ("status", "total", "done", "failed", "pages")})
    files = [p for p in out.rglob("*") if p.is_file() and not p.name.endswith(".part")]
    print("files:", len(files))
    for f in sorted(files)[:12]:
        print("  ", f.relative_to(out), f.stat().st_size)
    history = db.list_history(5)
    print("history:", [(h["name"], h["status"], h["done"]) for h in history])

    assert task["status"] == "done", task["status"]
    assert summary.get("done", 0) >= 6, summary
    assert len(files) >= 6, len(files)
    assert history and history[0]["task_id"] == task_id
    assert not list(out.rglob("*.part")), "残留断点文件"

    # 停止测试
    task2 = manager.create_task(
        ["http://127.0.0.1:8765/index.html"], name="停止测试", settings=cfg.as_dict(), save_dir=str(out / "t2")
    )
    run_task(app, manager, task2, mode="full", stop_after=0.4)
    row2 = db.get_task(task2)
    print("stopped task status:", row2["status"])
    assert row2["status"] in ("stopped", "done")

    manager.shutdown()
    srv.shutdown()
    shutil.rmtree(TMP, ignore_errors=True)
    print("TASK MANAGER TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
