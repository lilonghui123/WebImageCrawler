"""内置 SVG 线性图标：无需外部资源，支持任意着色。"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "home": '<path d="M3 10.7 12 3l9 7.7"/><path d="M5.5 9.5V21h13V9.5"/><path d="M9.7 21v-6h4.6v6"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3c2.6 2.5 4 5.7 4 9s-1.4 6.5-4 9c-2.6-2.5-4-5.7-4-9s1.4-6.5 4-9z"/>',
    "grid": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
    "download": '<path d="M12 3v12"/><path d="m7 10.5 5 5 5-5"/><path d="M4 20h16"/>',
    "folder": '<path d="M3 7.5A1.5 1.5 0 0 1 4.5 6h4.2l2 2.4h8.8A1.5 1.5 0 0 1 21 10v8.5A1.5 1.5 0 0 1 19.5 20h-15A1.5 1.5 0 0 1 3 18.5z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.3l3.4 2"/>',
    "gear": '<circle cx="12" cy="12" r="3.2"/><path d="M19.4 14.6a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.2a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.2a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.2a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.2a1.6 1.6 0 0 0-1.5 1z"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><circle cx="12" cy="7.8" r=".9" fill="CUR" stroke="none"/>',
    "play": '<path d="M7 4.8 19 12 7 19.2z"/>',
    "pause": '<path d="M8.5 4.5v15"/><path d="M15.5 4.5v15"/>',
    "stop": '<rect x="5.5" y="5.5" width="13" height="13" rx="2.2"/>',
    "trash": '<path d="M4 7h16"/><path d="M9.5 7V4.8h5V7"/><path d="M6.3 7l.9 12.2A1.5 1.5 0 0 0 8.7 20.6h6.6a1.5 1.5 0 0 0 1.5-1.4L17.7 7"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.6"/><path d="m16 16 4.4 4.4"/>',
    "plus": '<path d="M12 5v14"/><path d="M5 12h14"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20 4.5V10h-5.3"/>',
    "external": '<path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M18.5 14.5V19A1.5 1.5 0 0 1 17 20.5H5A1.5 1.5 0 0 1 3.5 19V7A1.5 1.5 0 0 1 5 5.5h4.6"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2.2"/><circle cx="8.7" cy="9.7" r="1.6"/><path d="m4.5 17.5 4.7-4.6 3.4 3.3 3-2.8 4.4 4.3"/>',
    "check": '<path d="m4.5 12.5 5 5L20 6.8"/>',
    "close": '<path d="M6 6l12 12"/><path d="M18 6 6 18"/>',
    "magnet": '<path d="M6 4v8a6 6 0 0 0 12 0V4"/><path d="M6 8h4"/><path d="M14 8h4"/>',
    "sheet": '<rect x="4" y="3.5" width="16" height="17" rx="2"/><path d="M4 9h16"/><path d="M9.5 9v11.5"/>',
    "move": '<path d="M12 3v18"/><path d="m7.5 7.5 4.5-4.5 4.5 4.5"/><path d="M4 12h16"/><path d="M4 12l3-3m-3 3 3 3"/>',
    "shield": '<path d="M12 3.2 5 6v6c0 4.2 2.9 7.6 7 8.8 4.1-1.2 7-4.6 7-8.8V6z"/>',
    "spark": '<path d="M12 3v5"/><path d="M12 16v5"/><path d="M3 12h5"/><path d="M16 12h5"/><path d="m6.4 6.4 3 3"/><path d="m14.6 14.6 3 3"/><path d="m17.6 6.4-3 3"/><path d="m9.4 14.6-3 3"/>',
    "browser": '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="M3 9h18"/><circle cx="6.2" cy="6.8" r=".7" fill="CUR" stroke="none"/><circle cx="8.6" cy="6.8" r=".7" fill="CUR" stroke="none"/><circle cx="11" cy="6.8" r=".7" fill="CUR" stroke="none"/>',
    "back": '<path d="M15 5 8 12l7 7"/>',
    "forward": '<path d="m9 5 7 7-7 7"/>',
    "chart": '<path d="M4 20V4"/><path d="M4 20h16"/><rect x="7.5" y="12" width="3" height="5" rx=".6"/><rect x="12.5" y="8" width="3" height="9" rx=".6"/><rect x="17" y="5.5" width="3" height="11.5" rx=".6"/>',
}


def svg_source(name: str, color: str, stroke: float = 1.7) -> str:
    path = PATHS.get(name, PATHS["image"]).replace("CUR", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">'
        f'<g fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-linejoin="round">{path}</g></svg>'
    )


@lru_cache(maxsize=256)
def _pixmap(name: str, color: str, size: int, stroke: float, dpr: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg_source(name, color, stroke).encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str = "#8b96ab", size: int = 20, stroke: float = 1.7) -> QIcon:
    dpr = 2.0
    ic = QIcon()
    ic.addPixmap(_pixmap(name, color, size, stroke, dpr), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_pixmap(name, color, size, stroke, dpr), QIcon.Normal, QIcon.On)
    ic.addPixmap(_pixmap(name, color, size, stroke, dpr), QIcon.Active, QIcon.Off)
    ic.addPixmap(_pixmap(name, color, size, stroke, dpr), QIcon.Selected, QIcon.Off)
    return ic


def dual_icon(name: str, normal: str, active: str, size: int = 20) -> QIcon:
    dpr = 2.0
    ic = QIcon()
    ic.addPixmap(_pixmap(name, normal, size, 1.7, dpr), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_pixmap(name, active, size, 1.9, dpr), QIcon.Normal, QIcon.On)
    ic.addPixmap(_pixmap(name, active, size, 1.9, dpr), QIcon.Active, QIcon.Off)
    ic.addPixmap(_pixmap(name, active, size, 1.9, dpr), QIcon.Selected, QIcon.Off)
    return ic


def app_logo(size: int = 64) -> QPixmap:
    """绘制软件 Logo：渐变圆角方块 + 图片与下载符号。"""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QLinearGradient, QPen

    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor("#4f8cff"))
    grad.setColorAt(1, QColor("#8b7cf6"))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    radius = size * 0.26
    p.drawRoundedRect(QRectF(0, 0, size, size), radius, radius)

    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(max(2.0, size * 0.055))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    m = size * 0.26
    p.drawRoundedRect(QRectF(m, m * 0.9, size - 2 * m, size - 2.1 * m), size * 0.07, size * 0.07)
    p.drawEllipse(QRectF(size * 0.36, size * 0.34, size * 0.09, size * 0.09))
    p.drawPolyline(
        [
            QPointF(size * 0.30, size * 0.66),
            QPointF(size * 0.44, size * 0.52),
            QPointF(size * 0.55, size * 0.61),
            QPointF(size * 0.66, size * 0.49),
            QPointF(size * 0.72, size * 0.55),
        ]
    )
    # 右下角下载箭头
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QRectF(size * 0.64, size * 0.64, size * 0.30, size * 0.30))
    pen = QPen(QColor("#4f8cff"))
    pen.setWidthF(max(1.8, size * 0.045))
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(size * 0.79, size * 0.70), QPointF(size * 0.79, size * 0.87))
    p.drawLine(QPointF(size * 0.73, size * 0.81), QPointF(size * 0.79, size * 0.87))
    p.drawLine(QPointF(size * 0.85, size * 0.81), QPointF(size * 0.79, size * 0.87))
    p.end()
    return pm
