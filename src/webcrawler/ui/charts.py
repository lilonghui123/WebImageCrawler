"""轻量自绘图表：趋势折线图、占比环图。不依赖第三方绘图库。"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .theme import COLORS, tint


class TrendChart(QWidget):
    """多序列折线图，x 轴为日期标签。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._labels: List[str] = []
        self._series: List[Tuple[str, str, List[float]]] = []

    def set_data(self, labels: Sequence[str], series: Sequence[Tuple[str, str, Sequence[float]]]) -> None:
        self._labels = list(labels)
        self._series = [(name, color, [float(v) for v in values]) for name, color, values in series]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(8, 12, -8, -8)
        if not self._labels:
            p.setPen(QColor(COLORS["text_dim"]))
            p.drawText(rect, Qt.AlignCenter, "暂无统计数据")
            return
        legend_h = 18
        plot = QRectF(rect.left() + 34, rect.top() + legend_h + 6, rect.width() - 40, rect.height() - legend_h - 30)
        values = [v for _, _, vals in self._series for v in vals]
        top = max(values + [1.0])
        top = max(top, 4.0)
        # 网格
        p.setPen(QPen(QColor(COLORS["border"]), 1, Qt.DashLine))
        for i in range(5):
            y = plot.top() + plot.height() * i / 4
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        font = QFont(self.font())
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        p.setFont(font)
        p.setPen(QColor(COLORS["text_dim"]))
        for i in range(5):
            y = plot.top() + plot.height() * i / 4
            p.drawText(QRectF(0, y - 8, 32, 16), Qt.AlignRight | Qt.AlignVCenter,
                       str(int(top * (4 - i) / 4)))
        # 图例
        x = rect.left() + 34
        for name, color, _ in self._series:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x, rect.top() + 2, 9, 9), 2, 2)
            p.setPen(QColor(COLORS["text_sub"]))
            p.drawText(QRectF(x + 13, rect.top() - 2, 76, 16), Qt.AlignLeft | Qt.AlignVCenter, name)
            x += 92
        # 折线
        n = len(self._labels)
        step = plot.width() / max(1, n - 1)
        for _, color, vals in self._series:
            if len(vals) != n:
                continue
            pts = [QPointF(plot.left() + step * i, plot.bottom() - plot.height() * (v / top))
                   for i, v in enumerate(vals)]
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            p.setPen(QPen(QColor(color), 2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setBrush(QColor(color))
            p.setPen(QPen(QColor(COLORS["bg"]), 1.5))
            for pt in pts:
                p.drawEllipse(pt, 3.2, 3.2)
        # x 标签
        p.setPen(QColor(COLORS["text_dim"]))
        for i, label in enumerate(self._labels):
            x = plot.left() + step * i
            p.drawText(QRectF(x - 24, plot.bottom() + 5, 48, 16), Qt.AlignCenter, label)


class DonutChart(QWidget):
    """分类占比环图，data: [(label, value, color)]。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._data: List[Tuple[str, float, str]] = []

    def set_data(self, data: Sequence[Tuple[str, float, str]]) -> None:
        self._data = [(l, float(v), c) for l, v, c in data if float(v) > 0]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        total = sum(v for _, v, _ in self._data)
        if total <= 0:
            p.setPen(QColor(COLORS["text_dim"]))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            return
        side = min(self.height() - 16, self.width() * 0.55)
        box = QRectF(12, (self.height() - side) / 2, side, side)
        start = 90 * 16
        for _, value, color in self._data:
            span = -int(value / total * 360 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawPie(box, start, span)
            start += span
        hole = box.adjusted(side * 0.29, side * 0.29, -side * 0.29, -side * 0.29)
        p.setBrush(QColor(COLORS["card"]))
        p.setPen(Qt.NoPen)
        p.drawEllipse(hole)
        p.setPen(QColor(COLORS["text"]))
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 3)
        f.setBold(True)
        p.setFont(f)
        p.drawText(hole, Qt.AlignCenter, str(int(total)))

        # 图例
        f2 = QFont(self.font())
        f2.setPointSizeF(max(7.5, f2.pointSizeF() - 1))
        p.setFont(f2)
        lx = box.right() + 19
        ly = 16
        for label, value, color in self._data[:7]:
            p.setBrush(QColor(color))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(lx, ly + 4, 9, 9), 2, 2)
            p.setPen(QColor(COLORS["text_sub"]))
            p.drawText(QRectF(lx + 14, ly, self.width() - lx - 16, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{label}  {int(value)}")
            ly += 21


class MiniBars(QWidget):
    """横向条形占比列表。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(150)
        self._data: List[Tuple[str, float]] = []

    def set_data(self, data: Sequence[Tuple[str, float]]) -> None:
        self._data = [(l, float(v)) for l, v in data if float(v) > 0][:8]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self._data:
            p.setPen(QColor(COLORS["text_dim"]))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            return
        total = max(1.0, sum(v for _, v in self._data))
        font = QFont(self.font())
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        p.setFont(font)
        row_h = max(22.0, (self.height() - 4) / len(self._data))
        y = 2.0
        for label, value in self._data:
            p.setPen(QColor(COLORS["text_sub"]))
            p.drawText(QRectF(0, y, 64, row_h), Qt.AlignLeft | Qt.AlignVCenter, label)
            bar_x = 70.0
            bar_w = max(10.0, self.width() - 118.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(tint(COLORS["accent"], 0.12)))
            p.drawRoundedRect(QRectF(bar_x, y + row_h / 2 - 5, bar_w, 10), 5, 5)
            p.setBrush(QColor(COLORS["accent"]))
            p.drawRoundedRect(QRectF(bar_x, y + row_h / 2 - 5, bar_w * value / total, 10), 5, 5)
            p.setPen(QColor(COLORS["text_dim"]))
            p.drawText(QRectF(bar_x + bar_w + 8, y, 40, row_h), Qt.AlignRight | Qt.AlignVCenter, str(int(value)))
            y += row_h
