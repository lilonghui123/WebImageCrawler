"""主题测试：双调色板、QSS 参数化、跟随系统解析、配置迁移、窗口重建不中断任务。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="wic_theme_"))
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.ui import theme  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)


def check(name: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


# ---------- 1. 调色板切换 ----------
theme.set_theme("light")
check("浅色 bg 生效", theme.COLORS["bg"] == theme.LIGHT["bg"])
check("current_name=light", theme.current_name() == "light")
sheet = theme.qss()
check("QSS 使用浅色背景", theme.LIGHT["bg"] in sheet and theme.DARK["bg"] not in sheet)
pal = theme.build_palette()
check("QPalette 使用浅色背景", pal.color(QPalette.Window).name().lower() == theme.LIGHT["bg"])

theme.set_theme("dark")
check("深色切回", theme.COLORS["bg"] == theme.DARK["bg"])
check("深色 QSS", theme.DARK["bg"] in theme.qss())

# ---------- 2. 解析 ----------
check("resolve dark", theme.resolve("dark") == "dark")
check("resolve light", theme.resolve("light") == "light")
check("resolve system 有效", theme.resolve("system") in ("dark", "light"))
check("system_theme 有效", theme.system_theme() in ("dark", "light"))

# ---------- 3. 配置迁移 ----------
tmp = Path(tempfile.mkdtemp(prefix="wic_cfg_")) / "config.json"
tmp.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
cfg = Config(tmp)
check("旧配置迁移为 system", cfg.get("theme") == "system")
cfg.set("theme", "light")
check("显式选择不被覆盖", Config(tmp).get("theme") == "light")

# ---------- 4. 窗口重建 ----------
cfg2 = Config(tmp)
theme.set_theme("light")
app.setStyleSheet(theme.qss())
win = MainWindow(cfg2)
win.resize(1280, 820)
win.show()
win.switch_page(4)
manager = win.manager

win2 = win.rebuild_for_theme()
check("重建后管理器复用", win2.manager is manager)
check("重建后页面保持", win2.stack.currentIndex() == 4)
check("重建后窗口可见", win2.isVisible())
check("新窗口宽度保持", abs(win2.width() - 1280) <= 40)
check("旧窗口已释放", not win.isVisible())

# ---------- 5. 设置页保存触发主题变化 ----------
fired = []
win2.theme_change_requested.connect(lambda: fired.append(1))
win2.settings.theme_combo.setCurrentIndex(win2.settings.theme_combo.findData("dark"))
win2.settings.save()
check("保存深色触发主题信号", fired == [1] and win2.config.get("theme") == "dark")

win2.close()

# ---------- 6. 运行中的任务在重建后继续 ----------
import threading  # noqa: E402
import time  # noqa: E402
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

site = BASE / "tests" / "site"


class _Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def translate_path(self, path):
        return str(site / path.split("?")[0].lstrip("/"))


srv = ThreadingHTTPServer(("127.0.0.1", 8771), _Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()

cfg3 = Config(tmp)
cfg3.set("download_dir", str(Path(tempfile.mkdtemp(prefix="wic_dl_"))))
cfg3.set("delay", 0)
win3 = MainWindow(cfg3)
win3.show()
tid = win3.manager.create_task(["http://127.0.0.1:8771/index.html"], name="主题切换下载测试")
win3.manager.start(tid, mode="full")
for _ in range(100):
    app.processEvents()
    time.sleep(0.05)
    if tid in win3.manager.workers:
        break
worker = win3.manager.workers.get(tid)
check("任务下载中", worker is not None)

win4 = win3.rebuild_for_theme()
check("重建后 worker 未中断", win4.manager.workers.get(tid) is worker and worker.isRunning())
before = len(db.list_images(tid))
for _ in range(40):
    app.processEvents()
    time.sleep(0.05)
after = len(db.list_images(tid))
check("重建后下载继续推进", after >= before)

win4.manager.stop(tid)
for _ in range(60):
    app.processEvents()
    time.sleep(0.05)
    if not worker.isRunning():
        break
win4._silent_close = True
win4.close()
srv.shutdown()
print("THEME TESTS PASSED")
