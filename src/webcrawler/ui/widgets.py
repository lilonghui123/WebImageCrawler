"""通用 UI 组件：卡片、统计卡、页头、状态徽章、轻提示、空状态。"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .theme import COLORS, tint

# 状态 -> (文案, 调色板键名, 背景透明度)；颜色在渲染时读取，切换主题后自动跟随
STATUS_MAP = {
    "pending": ("等待中", "text_sub", 0.14),
    "crawling": ("采集中", "accent", 0.18),
    "downloading": ("下载中", "cyan", 0.18),
    "running": ("运行中", "accent", 0.18),
    "paused": ("已暂停", "warn", 0.18),
    "stopped": ("已停止", "text_sub", 0.14),
    "done": ("已完成", "success", 0.18),
    "completed": ("已完成", "success", 0.18),
    "error": ("出错", "danger", 0.18),
}
STATUS_FALLBACK = ("", "text_sub", 0.14)


def _badge_style(status: str) -> tuple:
    text, key, alpha = STATUS_MAP.get(status, (status,) + STATUS_FALLBACK[1:])
    color = COLORS.get(key, COLORS["text_sub"])
    return text, color, tint(color, alpha)


def status_badge(status: str) -> QLabel:
    label = QLabel(_badge_style(status)[0])
    render_badge(label, status)
    return label


def render_badge(label: QLabel, status: str) -> None:
    text, color, bg = _badge_style(status)
    label.setText(text)
    label.setStyleSheet(
        f"background:{bg}; color:{color}; border-radius:9px; padding:2px 10px; font-size:11px;"
        f" font-weight:600;"
    )


class Card(QFrame):
    """带标题的圆角卡片容器。"""

    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(18, 16, 18, 16)
        self._outer.setSpacing(12)
        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        self._title_box = QVBoxLayout()
        self._title_box.setSpacing(2)
        if title:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("SectionTitle")
            self._title_box.addWidget(self.title_label)
        if subtitle:
            self.subtitle_label = QLabel(subtitle)
            self.subtitle_label.setObjectName("Muted")
            self._title_box.addWidget(self.subtitle_label)
        if title or subtitle:
            self.header.addLayout(self._title_box)
            self.header.addStretch(1)
            self._outer.addLayout(self.header)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        self._outer.addLayout(self.body, 1)

    def add_header_widget(self, widget: QWidget) -> None:
        self.header.addWidget(widget)


class StatCard(QFrame):
    clicked = Signal()

    def __init__(
        self,
        label: str,
        value: str = "0",
        icon_name: str = "image",
        color: str = COLORS["accent"],
        suffix: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setMinimumHeight(92)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        icon_wrap = QLabel()
        icon_wrap.setFixedSize(42, 42)
        icon_wrap.setPixmap(icons.icon(icon_name, color, 22).pixmap(QSize(22, 22)))
        icon_wrap.setAlignment(Qt.AlignCenter)
        icon_wrap.setStyleSheet(
            f"background:{_alpha(color, 0.12)}; border-radius:11px;"
        )
        lay.addWidget(icon_wrap)

        box = QVBoxLayout()
        box.setSpacing(1)
        value_row = QHBoxLayout()
        value_row.setSpacing(4)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("StatValue")
        value_row.addWidget(self.value_label)
        self.suffix_label = QLabel(suffix)
        self.suffix_label.setObjectName("Muted")
        self.suffix_label.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
        self.suffix_label.setContentsMargins(0, 0, 0, 5)
        value_row.addWidget(self.suffix_label)
        value_row.addStretch(1)
        box.addLayout(value_row)
        self.name_label = QLabel(label)
        self.name_label.setObjectName("StatLabel")
        box.addWidget(self.name_label)
        lay.addLayout(box, 1)
        self._color = color

    def set_value(self, text: str) -> None:
        self.value_label.setText(str(text))

    def set_suffix(self, text: str) -> None:
        self.suffix_label.setText(text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class PageHeader(QWidget):
    def __init__(self, title: str, desc: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.title = QLabel(title)
        self.title.setObjectName("PageTitle")
        row.addWidget(self.title)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)
        lay.addLayout(row)
        self.desc = QLabel(desc)
        self.desc.setObjectName("PageDesc")
        self.desc.setVisible(bool(desc))
        lay.addWidget(self.desc)

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget)


class IconButton(QToolButton):
    def __init__(self, icon_name: str, tooltip: str = "", size: int = 18, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("IconOnly")
        self.setIcon(icons.icon(icon_name, COLORS["text_sub"], size))
        self.setIconSize(QSize(size, size))
        self.setCursor(Qt.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        self.setFixedSize(size + 14, size + 14)


class EmptyState(QWidget):
    def __init__(self, title: str, subtitle: str = "", icon_name: str = "image", parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.icon(icon_name, COLORS["text_dim"], 44).pixmap(QSize(44, 44)))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        t = QLabel(title)
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(f"color:{COLORS['text_sub']}; font-size:14px; font-weight:600;")
        lay.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setAlignment(Qt.AlignCenter)
            s.setWordWrap(True)
            s.setObjectName("Dim")
            lay.addWidget(s)


class Toast(QLabel):
    """轻提示：从底部浮现，2 秒后淡出。"""

    _active: list = []

    def __init__(self, parent: QWidget, text: str, kind: str = "info") -> None:
        super().__init__(text, parent)
        colors = {
            "info": COLORS["accent"],
            "success": COLORS["success"],
            "warn": COLORS["warn"],
            "error": COLORS["danger"],
        }
        accent = colors.get(kind, colors["info"])
        bg = tint(COLORS["card_hover"], 0.97)
        self.setStyleSheet(
            f"background:{bg}; color:{COLORS['text']}; border:1px solid {accent};"
            f"border-radius:10px; padding:10px 18px; font-size:13px;"
        )
        self.setAlignment(Qt.AlignCenter)
        self.adjustSize()
        self.setWindowFlags(Qt.Widget)
        self._opacity = QGraphicsOpacityEffect(self)
        parent_effect_ok = True
        try:
            self.setGraphicsEffect(self._opacity)
        except Exception:
            parent_effect_ok = False
        if parent_effect_ok:
            self._opacity.setOpacity(0.0)
            self._anim = QPropertyAnimation(self._opacity, b"opacity", self)
            self._anim.setDuration(180)
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.setEasingCurve(QEasingCurve.OutCubic)
            self._anim.start()
        self.show()
        self._reposition()
        QTimer.singleShot(2400, self._fade_out)

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        self.adjustSize()
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 36
        self.move(max(x, 12), max(y, 12))
        self.raise_()

    def _fade_out(self) -> None:
        effect = self.graphicsEffect()
        if isinstance(effect, QGraphicsOpacityEffect):
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(260)
            anim.setStartValue(effect.opacity())
            anim.setEndValue(0.0)
            anim.finished.connect(self.deleteLater)
            anim.start()
            self._out_anim = anim
        else:
            self.deleteLater()


def toast(parent: QWidget, text: str, kind: str = "info") -> None:
    try:
        Toast(parent.window(), text, kind)
    except Exception:
        pass


def _alpha(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


def hline() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background:{COLORS['border']};")
    return line


def label(text: str, style: str = "Muted") -> QLabel:
    lb = QLabel(text)
    lb.setObjectName(style)
    return lb


def primary_button(text: str, icon_name: str = "") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("Primary")
    btn.setCursor(Qt.PointingHandCursor)
    if icon_name:
        btn.setIcon(icons.icon(icon_name, "#ffffff", 16))
        btn.setIconSize(QSize(16, 16))
    return btn


def ghost_button(text: str, icon_name: str = "", color: str = COLORS["text_sub"]) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("Ghost")
    btn.setCursor(Qt.PointingHandCursor)
    if icon_name:
        btn.setIcon(icons.icon(icon_name, color, 16))
        btn.setIconSize(QSize(16, 16))
    return btn


def danger_button(text: str, icon_name: str = "") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("Danger")
    btn.setCursor(Qt.PointingHandCursor)
    if icon_name:
        btn.setIcon(icons.icon(icon_name, COLORS["danger"], 16))
        btn.setIconSize(QSize(16, 16))
    return btn
