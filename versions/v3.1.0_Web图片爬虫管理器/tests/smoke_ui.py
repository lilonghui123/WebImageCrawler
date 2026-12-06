"""无界面冒烟测试：创建主窗口、切换所有页面、检查布局无异常。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import config  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(qss(COLORS["accent"]))
    win = MainWindow(config)
    win.show()
    app.processEvents()

    for i in range(9):
        win.switch_page(i)
        app.processEvents()
        print(f"page {i}: ok -> {win.stack.currentWidget().__class__.__name__}")

    # 模拟首页输入
    win.home.url_edit.setText("https://example.com")
    app.processEvents()
    print("home url set:", win.home.url_edit.text())

    # 设置保存流程
    win.switch_page(7)
    win.settings.save()
    app.processEvents()
    print("settings saved, dir =", config.get("download_dir"))

    QTimer.singleShot(400, app.quit)
    code = app.exec()
    print("smoke test finished", code)
    return code


if __name__ == "__main__":
    sys.exit(main())

