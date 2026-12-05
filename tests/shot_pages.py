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
from webcrawler.ui import theme  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402

THEME = os.environ.get("WIC_THEME", "dark").lower()
OUT = BASE / "screenshots"
OUT.mkdir(exist_ok=True)


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    theme.set_theme(THEME)
    app.setPalette(theme.build_palette())
    app.setStyleSheet(theme.qss())

    # 预置演示数据，令截图更接近真实使用（写入临时 APPDATA，不影响用户数据）
    from webcrawler.db import db

    if not db.list_tasks(1):
        tid = db.create_task("示例站点 · gallery", ["https://picsum.photos/gallery"], {}, str(BASE / "Downloads" / "demo"))
        names = ["photo1.jpg", "photo2.png", "photo3.webp", "big.bmp", "vector.svg",
                 "icon.gif", "tiny.png", "photo1.jpg"]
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
        db.update_task(tid, status="done", total=12, done=11, failed=1, speed=0, pages=147)
        for row in db.list_images(task_id=tid, limit=50):
            src = BASE / "tests" / "site" / "images" / Path(row["url"]).name
            if src.exists():
                db.update_image(row["id"], path=str(src), size=src.stat().st_size)
        # V2 演示数据：分类、标签、收藏、规则、流程、每日统计
        cats = ["人物", "动物", "风景", "建筑", "商品", "插画", "其他"]
        for i, row in enumerate(db.list_images(task_id=tid, limit=50)):
            db.update_image_ai(row["id"], cats[i % len(cats)], f"示例,图片{i + 1},高清",
                               f"{cats[i % len(cats)]}类示例图片，用于界面预览", 0.82, "")
            if i % 4 == 0:
                db.set_favorite([row["id"]], True)
            db.set_tags([row["id"]], "精选" if i % 3 == 0 else "示例")
            try:
                from webcrawler.services import semantic as _sem

                p = Path(row.get("path") or "")
                if p.exists():
                    m = _sem.quality_metrics(p)
                    db.update_quality(int(row["id"]), m["score"], m["blur"], 1 if m["is_hd"] else 0)
                    emb = _sem.visual_embedding(p)
                    if emb:
                        db.set_embedding(int(row["id"]), emb)
            except Exception:
                pass
        import time as _time
        for day_offset in range(6, -1, -1):
            day = _time.strftime("%Y-%m-%d", _time.localtime(_time.time() - day_offset * 86400))
            db.bump_daily(pages=12 + (6 - day_offset) * 3, found=1 + (6 - day_offset),
                          downloaded=1 + (6 - day_offset), nbytes=(6 + day_offset) * 1024 * 1024, day=day)
        db.add_rule("示例图片站", "picsum.photos",
                    {"render_js": True, "lazy_scroll": 6, "pagination": True, "depth": 1})
        db.add_workflow("每日壁纸采集", {
            "urls": ["https://picsum.photos/gallery"],
            "steps": ["extract", "filter", "dedupe", "ai", "download", "archive"],
            "options": {"render_js": True, "pagination": True},
            "archive": "category",
        }, "daily:03:00")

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

    only = os.environ.get("WIC_ONLY_PAGE")
    pages = [int(only)] if only else list(range(len(win.pages)))
    for i in pages:
        win.switch_page(i)
        app.processEvents()
        if i == 12:
            loaded = []
            win.browser.view.loadFinished.connect(lambda ok: loaded.append(bool(ok)))
            win.browser.view.setUrl(QUrl("http://127.0.0.1:8765/index.html"))
            import time

            end = time.time() + 15
            while time.time() < end and not loaded:
                app.processEvents()
                time.sleep(0.05)
            # 等待 Chromium 合成层完成首帧绘制
            for _ in range(30):
                app.processEvents()
                time.sleep(0.1)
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
        prefix = "" if THEME == "dark" else f"{THEME}_"
        path = OUT / f"{prefix}page_{i}.png"
        pix.save(str(path))
        print("saved", path, pix.size().width(), pix.size().height())
        if i == 5:
            # 额外保存瀑布流视图，展示资源库的第二种浏览方式
            win.library.toggle_view("waterfall")
            for _ in range(8):
                app.processEvents()
                time.sleep(0.05)
            pix = win.grab()
            extra = OUT / f"{prefix}page_5_waterfall.png"
            pix.save(str(extra))
            print("saved", extra, pix.size().width(), pix.size().height())
            win.library.toggle_view("grid")

    srv.shutdown()
    app.quit()


if __name__ == "__main__":
    main()



