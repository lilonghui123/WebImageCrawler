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

# 打包后使用随程序分发的 Chromium 内核，避免用户额外安装 Playwright 浏览器
if getattr(sys, "frozen", False):
    _runtime = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    _browsers = _runtime / "browsers"
    if _browsers.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_browsers))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from webcrawler import APP_NAME, APP_VERSION  # noqa: E402
from webcrawler.config import LOG_DIR, config  # noqa: E402
from webcrawler.ui import icons, theme  # noqa: E402
from webcrawler.ui.main_window import MainWindow  # noqa: E402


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


def apply_theme(app: QApplication) -> str:
    """按配置解析主题并应用到整个应用，返回实际生效的主题名。"""
    mode = str(config.get("theme") or "system")
    name = theme.set_theme(theme.resolve(mode))
    app.setPalette(theme.build_palette())
    app.setStyleSheet(theme.qss())
    logging.info("主题已应用：%s（配置：%s）", name, mode)
    return name


def main() -> int:
    setup_logging()
    sys.excepthook = excepthook

    # 打包验证：--render-test URL 用内置 Chromium 真实渲染并打印长度
    if "--render-test" in sys.argv:
        from webcrawler.crawler.fetcher import PageFetcher

        target = sys.argv[sys.argv.index("--render-test") + 1]
        fetcher = PageFetcher({"render_js": True, "timeout": 30, "robots": False})
        try:
            html, _final = fetcher.fetch_html(target, render=True)
            message = f"RENDER_OK len={len(html)}"
        except Exception as exc:
            message = f"RENDER_FAIL {exc}"
        finally:
            fetcher.close()
        Path("render_test.txt").write_text(message, encoding="utf-8")
        print(message)
        return 0 if message.startswith("RENDER_OK") else 2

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

    palette_applied = apply_theme(app)
    logging.info("启动主题：%s", palette_applied)

    window = MainWindow(config)
    window.show()
    logging.info("%s V%s 启动完成", APP_NAME, APP_VERSION)

    # ---------- 主题即时切换 ----------
    def on_theme_request() -> None:
        nonlocal window
        apply_theme(app)
        window = window.rebuild_for_theme()
        window.theme_change_requested.connect(on_theme_request)
        logging.info("主题已切换为：%s", theme.current_name())

    def on_system_scheme_changed(*_args) -> None:
        if str(config.get("theme") or "system").lower() != "system":
            return
        if theme.system_theme() != theme.current_name():
            on_theme_request()

    window.theme_change_requested.connect(on_theme_request)
    try:
        app.styleHints().colorSchemeChanged.connect(on_system_scheme_changed)
    except Exception as exc:  # 旧版 Qt 无此信号时仅保留手动切换
        logging.warning("无法监听系统配色变化：%s", exc)

    # 自检截图（仅由环境变量触发，正常使用不生效）
    shot = os.environ.get("WIC_SHOT")
    if shot:
        from PySide6.QtCore import QTimer

        page = int(os.environ.get("WIC_SHOT_PAGE", "0") or 0)
        shot2 = os.environ.get("WIC_SHOT_THEME")

        def _capture() -> None:
            window.switch_page(page)
            url = os.environ.get("WIC_SHOT_URL")
            delay = 600
            if url and page in (12,):
                window.browser.open_url(url)
                delay = 6000
            elif page == 12 and getattr(window.browser, "_use_webview", False):
                delay = 8000

            def _save_first(retry: int = 0) -> None:
                if (
                    page == 12
                    and getattr(window.browser, "_use_webview", False)
                    and not window.browser._ready
                    and retry < 20
                ):
                    QTimer.singleShot(1000, lambda: _save_first(retry + 1))
                    return
                saved = False
                if page == 12 and getattr(window.browser, "_use_webview", False):
                    from webcrawler.ui.winshot import capture_window

                    saved = capture_window(window, shot)
                if not saved:
                    window.grab().save(shot)
                logging.info("自检截图已保存：%s", shot)
                if not shot2:
                    app.quit()
                    return
                # 触发一次真实的主题切换，验证运行时重建路径
                config.set("theme", shot2)
                window.theme_change_requested.emit()

                def _save_second() -> None:
                    saved2 = False
                    if page == 12 and getattr(window.browser, "_use_webview", False):
                        from webcrawler.ui.winshot import capture_window

                        saved2 = capture_window(window, shot)
                    if not saved2:
                        window.grab().save(shot)
                    logging.info("主题切换后截图已保存：%s（%s）", shot, theme.current_name())
                    app.quit()

                QTimer.singleShot(1500, _save_second)

            QTimer.singleShot(delay, _save_first)

        QTimer.singleShot(1500, _capture)

    code = app.exec()
    # Edge 子进程/原生窗口可能让 Python 解释器在 Qt 事件循环结束后继续挂起；
    # 关闭流程已由 aboutToQuit -> BrowserPage.shutdown 完成，这里直接结束进程。
    os._exit(code)


if __name__ == "__main__":
    sys.exit(main())
