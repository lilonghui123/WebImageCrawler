"""生成应用图标 app.ico（由 ui.icons 的渐变 Logo 渲染）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import QSize, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.ui.icons import app_logo  # noqa: E402

ICON_DIR = BASE / "assets"


def main() -> None:
    app = QApplication(sys.argv)
    ICON_DIR.mkdir(exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for s in sizes:
        pix = app_logo(s)
        img = pix.toImage().convertToFormat(QImage.Format_ARGB32)
        images.append(img)

    target = ICON_DIR / "app.ico"
    # Qt 的 ICO 写入器默认写单尺寸，先写 256 再追加小尺寸
    images[-1].save(str(target), "ICO")
    for img in images[:-1]:
        img.save(str(target), "ICO")

    png = ICON_DIR / "app.png"
    images[-1].save(str(png), "PNG")
    print("icon:", target, "png:", png)
    app.quit()


if __name__ == "__main__":
    main()
