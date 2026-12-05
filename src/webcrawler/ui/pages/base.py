"""页面基类：统一内边距与可滚动容器。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

from ..theme import COLORS


class Page(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")


class ScrollPage(Page):
    """内容可纵向滚动的页面。"""

    def __init__(self, margins=(28, 22, 28, 24), spacing: int = 16, parent=None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}"
        )
        self.content = QWidget()
        self.content.setObjectName("Page")
        self.layout = QVBoxLayout(self.content)
        self.layout.setContentsMargins(*margins)
        self.layout.setSpacing(spacing)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll)
        self.scroll.verticalScrollBar().setSingleStep(48)

    def add(self, widget: QWidget, stretch: int = 0) -> None:
        self.layout.addWidget(widget, stretch)

    def addLayout(self, layout, stretch: int = 0) -> None:  # noqa: N802
        self.layout.addLayout(layout, stretch)


class Divider(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background:{COLORS['border']};")
