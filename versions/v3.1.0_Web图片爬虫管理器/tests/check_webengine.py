"""检测 QtWebEngine 内置浏览器能力。"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402

app = QApplication(sys.argv)
view = QWebEngineView()
view.resize(900, 600)
state = {"ok": False}


def on_load(ok: bool) -> None:
    state["ok"] = ok
    print("load ok:", ok, "title:", view.title())
    view.page().runJavaScript(
        "[...document.images].map(i=>i.src).join('|')",
        0,
        lambda r: (print("js result:", r), finish()),
    )


def finish() -> None:
    view.grab().save(str(BASE / "screenshots" / "webengine.png"))
    print("saved screenshot")
    QTimer.singleShot(200, app.quit)


view.loadFinished.connect(on_load)
html = """<html><head><meta charset='utf-8'><title>内置浏览器测试</title></head>
<body style='background:#111;color:#fff;font-family:sans-serif'>
<h1>Hello 内置浏览器</h1>
<img src='https://picsum.photos/id/10/300/200'>
</body></html>"""
view.setHtml(html, QUrl("https://example.com/"))
view.show()
QTimer.singleShot(15000, app.quit)
app.exec()
print("done", state)
