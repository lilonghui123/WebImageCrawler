"""渲染各页面截图，用于视觉检查。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
# 使用临时配置目录，避免演示数据写入用户真实数据库
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wic_shots_")
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import config  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402

OUT = BASE / "screenshots"
OUT.mkdir(exist_ok=True)


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(qss(COLORS["accent"]))

    # 预置演示数据，令截图更接近真实使用（写入临时 APPDATA，不影响用户数据）
    from webcrawler.db import db

    if not db.list_tasks(1):
        tid = db.create_task("示例站点 · gallery", ["https://picsum.photos/gallery"], {}, str(BASE / "Downloads" / "demo"))
        names = ["photo1.jpg", "photo2.png", "photo3.webp", "big.bmp", "vector.svg",
                 "icon.gif", "tiny.png", "placeholder.gif"]
        rows = []
        for i in range(12):
            name = names[i % len(names)]
            src = BASE / "tests" / "site" / "images" / name
            w = h = 0
            try:
                from PIL import Image

                with Image.open(src) as im:
                    w, h = im.size
            except Exception:
                pass
            rows.append({
                "url": f"http://127.0.0.1:8765/images/{name}",
                "filename": f"gallery_{i + 1:02d}_{name}",
                "fmt": name.rsplit(".", 1)[-1],
                "width": w, "height": h,
                "page_url": "https://picsum.photos/gallery",
                "status": "done",
                "path": str(src),
            })
        db.add_images(tid, rows)
        db.refresh_task_counts(tid)
        db.update_task(tid, status="done", total=12, done=11, failed=1, speed=0)

    win = MainWindow(config)
    win.resize(1440, 900)
    win.show()
    app.processEvents()

    from PySide6.QtCore import QUrl

    # 本地站点，供内置浏览器截图使用
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    site = BASE / "tests" / "site"

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def translate_path(self, path):
            return str(site / path.split("?")[0].lstrip("/"))

    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    for i in range(9):
        win.switch_page(i)
        app.processEvents()
        if i == 2:
            win.browser.view.setUrl(QUrl("http://127.0.0.1:8765/index.html"))
            import time

            end = time.time() + 10
            while time.time() < end and win.browser.view.url().toString() in ("", "about:blank", "about:blank#blocked"):
                app.processEvents()
                time.sleep(0.05)
            end = time.time() + 5
            while time.time() < end and not win.browser.view.title():
                app.processEvents()
                time.sleep(0.05)
            for _ in range(20):
                app.processEvents()
                time.sleep(0.03)
        else:
            # 给页面的定时刷新留出时间，避免表格/统计为空
            import time

            end = time.time() + 0.6
            while time.time() < end:
                app.processEvents()
                time.sleep(0.05)
        for _ in range(3):
            app.processEvents()
        pix = win.grab()
        path = OUT / f"page_{i}.png"
        pix.save(str(path))
        print("saved", path, pix.size().width(), pix.size().height())

    srv.shutdown()
    app.quit()


if __name__ == "__main__":
    main()
