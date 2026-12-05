"""Web 图片爬虫管理器 —— 程序入口。"""
from __future__ import annotations

import logging
import os
import sys
import traceback
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QIcon, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from webcrawler import APP_NAME, APP_VERSION  # noqa: E402
from webcrawler.config import LOG_DIR, config  # noqa: E402
from webcrawler.ui import icons  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402


def setup_logging() -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            handlers=[
                logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"),
                logging.StreamHandler(),
            ],
        )
    except Exception:
        logging.basicConfig(level=logging.INFO)


def excepthook(exc_type, exc_value, exc_tb) -> None:
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    logging.error("未捕获的异常:\n%s", text)
    try:
        box = QMessageBox()
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("程序出现异常")
        box.setText("程序遇到了一个未处理的错误，已记录到日志。")
        box.setDetailedText(text)
        box.exec()
    except Exception:
        pass


def main() -> int:
    setup_logging()
    sys.excepthook = excepthook

    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WebImageCrawler.App.1")
        except Exception:
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("WebImageCrawler")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(icons.app_logo(128)))

    font = QFont("Microsoft YaHei UI", 10)
    app.setFont(font)

    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(COLORS["bg"]))
    palette.setColor(QPalette.WindowText, QColor(COLORS["text"]))
    palette.setColor(QPalette.Base, QColor(COLORS["bg_alt"]))
    palette.setColor(QPalette.AlternateBase, QColor(COLORS["card_soft"]))
    palette.setColor(QPalette.Text, QColor(COLORS["text"]))
    palette.setColor(QPalette.Button, QColor(COLORS["card"]))
    palette.setColor(QPalette.ButtonText, QColor(COLORS["text"]))
    palette.setColor(QPalette.Highlight, QColor(COLORS["accent"]))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor(COLORS["card"]))
    palette.setColor(QPalette.ToolTipText, QColor(COLORS["text"]))
    palette.setColor(QPalette.PlaceholderText, QColor(COLORS["text_dim"]))
    app.setPalette(palette)

    app.setStyleSheet(qss(config.get("accent") or COLORS["accent"]))

    window = MainWindow(config)
    window.show()
    logging.info("%s V%s 启动完成", APP_NAME, APP_VERSION)

    # 自检截图（仅由环境变量触发，正常使用不生效）
    shot = os.environ.get("WIC_SHOT")
    if shot:
        from PySide6.QtCore import QTimer

        page = int(os.environ.get("WIC_SHOT_PAGE", "0") or 0)

        def _capture() -> None:
            window.switch_page(page)
            url = os.environ.get("WIC_SHOT_URL")
            delay = 600
            if url and page == 2:
                window.browser.open_url(url)
                delay = 6000
            QTimer.singleShot(
                delay,
                lambda: (
                    window.grab().save(shot),
                    logging.info("自检截图已保存：%s", shot),
                    app.quit(),
                ),
            )

        QTimer.singleShot(1500, _capture)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
