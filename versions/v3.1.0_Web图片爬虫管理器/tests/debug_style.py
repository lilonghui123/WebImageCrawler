"""样式调试：进度条 / 下拉框 / 工具按钮渲染检查。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from webcrawler.ui import icons  # noqa: E402
from webcrawler.ui.theme import COLORS, qss  # noqa: E402

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(qss(COLORS["accent"]))
w = QWidget()
w.resize(700, 420)
lay = QVBoxLayout(w)
lay.setContentsMargins(30, 30, 30, 30)
lay.setSpacing(16)

b1 = QProgressBar()
b1.setValue(0)
b1.setFixedHeight(10)
lay.addWidget(QLabel("value 0"))
lay.addWidget(b1)

b2 = QProgressBar()
b2.setValue(45)
b2.setFixedHeight(10)
lay.addWidget(QLabel("value 45"))
lay.addWidget(b2)

b3 = QProgressBar()
b3.setRange(0, 100)
b3.setValue(70)
b3.setFixedHeight(8)
b3.setTextVisible(False)
b3.setStyleSheet(
    "QProgressBar{background:#0c1119;border:none;border-radius:4px;}"
    "QProgressBar::chunk{background:#4f8cff;border-radius:4px;}"
)
lay.addWidget(QLabel("inline styled"))
lay.addWidget(b3)

row = QHBoxLayout()
combo = QComboBox()
combo.addItems(["全部任务", "示例站点"])
row.addWidget(combo)
spin = QSpinBox()
spin.setValue(8)
row.addWidget(spin)
btn = QToolButton()
btn.setIcon(icons.icon("pause", COLORS["text_sub"], 16))
btn.setFixedSize(30, 30)
btn.setStyleSheet("QToolButton{background:transparent;border:1px solid #27303f;border-radius:7px;padding:0px;}")
row.addWidget(btn)
btn2 = QToolButton()
btn2.setIcon(icons.icon("stop", COLORS["danger"], 16))
btn2.setFixedSize(30, 30)
row.addWidget(btn2)
row.addStretch(1)
lay.addLayout(row)

w.show()
app.processEvents()
pix = w.grab()
pix.save(str(BASE / "screenshots" / "debug_style.png"))
print("saved", pix.size())
app.quit()
