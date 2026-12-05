"""V3 可视化自动化工作流：拖拽节点、端口连线、参数配置、保存/加载/运行/暂停/停止。"""
from __future__ import annotations

import json
import math
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...config import Config
from ...crawler.downloader import DownloadEngine
from ...crawler.fetcher import PageFetcher
from ...crawler.parser import analyze_structure, extract_images, extract_links
from ...db import db
from ...services.analysis import CATEGORY_WORDS
from ..theme import COLORS
from ..widgets import Card, PageHeader, ghost_button, primary_button, toast
from .base import Page

NODE_TYPES: List[Tuple[str, str, str]] = [
    ("input", "网页输入", "设置起始网址"),
    ("analyze", "网页分析", "识别 DOM 结构"),
    ("extract", "图片提取", "解析图片与原图"),
    ("hd", "高清识别", "筛选高清原图"),
    ("filter", "图片筛选", "尺寸/格式过滤"),
    ("ai", "AI 分类", "本地关键词分类"),
    ("dedup", "图片去重", "URL/尺寸去重"),
    ("download", "下载任务", "真实并发下载"),
    ("archive", "自动归档", "按分类归档文件"),
]
TYPE_MAP = {t: (label, desc) for t, label, desc in NODE_TYPES}
DEFAULT_PARAMS: Dict[str, Dict[str, Any]] = {
    "input": {"url": ""},
    "analyze": {"render": False, "max_pages": 1},
    "extract": {"depth": 0, "css": True},
    "hd": {"min_side": 1200},
    "filter": {"min_width": 0, "min_height": 0, "formats": "jpg,jpeg,png,webp,gif"},
    "ai": {"mode": "本地关键词分类"},
    "dedup": {"method": "URL + 尺寸"},
    "download": {"max_count": 200, "workers": 6},
    "archive": {"mode": "按 AI 分类"},
}
NODE_W, NODE_H = 190, 86
BG = COLORS["bg_alt"]
CARD = COLORS["card"]
ACCENT = COLORS["accent"]
CYAN = COLORS["cyan"]
TEXT = COLORS["text"]
SUB = COLORS["text_sub"]
BORDER = COLORS["border"]


class NodeItem(QGraphicsObject):
    def __init__(self, node_id: int, ntype: str, params: Dict[str, Any]) -> None:
        super().__init__()
        self.node_id = node_id
        self.ntype = ntype
        self.params = dict(params)
        self.setFlags(
            QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        self._hover = False

    def boundingRect(self) -> QRectF:  # noqa: N802
        return QRectF(-4, -4, NODE_W + 8, NODE_H + 8)

    def paint(self, painter: QPainter, option, widget=None) -> None:  # noqa: N802
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, NODE_W, NODE_H)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        painter.fillPath(path, QBrush(QColor(CARD)))
        border = QColor(ACCENT if self.isSelected() or self._hover else BORDER)
        painter.setPen(QPen(border, 1.6 if self.isSelected() else 1))
        painter.drawPath(path)
        # 顶部色条
        bar = QPainterPath()
        bar.addRoundedRect(QRectF(0, 0, NODE_W, 5), 3, 3)
        painter.fillPath(bar, QBrush(QColor(ACCENT if self.ntype not in ("download", "archive") else CYAN)))
        label, _desc = TYPE_MAP.get(self.ntype, (self.ntype, ""))
        painter.setPen(QColor(TEXT))
        f = QFont()
        f.setPointSize(10)
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(QRectF(14, 14, NODE_W - 28, 22), Qt.AlignLeft | Qt.AlignVCenter, label)
        painter.setPen(QColor(SUB))
        f2 = QFont()
        f2.setPointSize(8)
        painter.setFont(f2)
        hint = self.hint_text()
        painter.drawText(QRectF(14, 38, NODE_W - 28, 40), Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, hint)
        # 端口
        painter.setBrush(QBrush(QColor(ACCENT if self.ntype != "input" else SUB)))
        painter.setPen(QPen(QColor(BG), 2))
        if self.ntype != "input":
            painter.drawEllipse(QPointF(0, NODE_H / 2), 6, 6)
        painter.setBrush(QBrush(QColor(CYAN if self.ntype != "archive" else SUB)))
        if self.ntype != "archive":
            painter.drawEllipse(QPointF(NODE_W, NODE_H / 2), 6, 6)

    def hint_text(self) -> str:
        p = self.params
        if self.ntype == "input":
            return p.get("url") or "双击设置起始网址"
        if self.ntype == "analyze":
            return ("启用渲染" if p.get("render") else "静态分析") + f" · 最多 {p.get('max_pages', 1)} 页"
        if self.ntype == "extract":
            return f"链接深度 {p.get('depth', 0)}"
        if self.ntype == "hd":
            return f"短边 ≥ {p.get('min_side', 1200)} px"
        if self.ntype == "filter":
            return f"≥{p.get('min_width', 0)}×{p.get('min_height', 0)} · {p.get('formats', '')}"
        if self.ntype == "ai":
            return str(p.get("mode") or "本地关键词分类")
        if self.ntype == "dedup":
            return str(p.get("method") or "URL + 尺寸")
        if self.ntype == "download":
            return f"最多 {p.get('max_count', 200)} 张 · {p.get('workers', 6)} 并发"
        if self.ntype == "archive":
            return str(p.get("mode") or "按 AI 分类")
        return ""

    def itemChange(self, change, value):  # noqa: N802
        if change == QGraphicsItem.ItemPositionHasChanged:
            scene = self.scene()
            if isinstance(scene, WorkflowScene):
                scene.refresh_edges()
        return super().itemChange(change, value)

    def hoverEnterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().hoverLeaveEvent(event)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.node_id, "type": self.ntype, "params": self.params,
            "x": round(self.pos().x(), 1), "y": round(self.pos().y(), 1),
        }


class EdgeItem(QGraphicsPathItem):
    def __init__(self, source: NodeItem, target: NodeItem) -> None:
        super().__init__()
        self.source = source
        self.target = target
        self.setZValue(1)
        self.setPen(QPen(QColor(ACCENT), 2))
        self.refresh()

    def refresh(self) -> None:
        sx, sy = self.source.pos().x(), self.source.pos().y()
        tx, ty = self.target.pos().x(), self.target.pos().y()
        if tx > sx + 40:
            p1 = QPointF(sx + NODE_W, sy + NODE_H / 2)
            p2 = QPointF(tx, ty + NODE_H / 2)
        elif tx < sx - 40:
            # 反向连接从左侧出线，避免长斜线穿过节点
            p1 = QPointF(sx, sy + NODE_H / 2)
            p2 = QPointF(tx + NODE_W, ty + NODE_H / 2)
        else:
            # 同一列：沿右侧竖直连接
            p1 = QPointF(sx + NODE_W, sy + NODE_H / 2)
            p2 = QPointF(tx + NODE_W, ty + NODE_H / 2)
        dx = max(abs(p2.x() - p1.x()) * 0.5, 40)
        sign = 1 if p2.x() >= p1.x() else -1
        path = QPainterPath(p1)
        path.cubicTo(p1 + QPointF(dx * sign, 0), p2 - QPointF(dx * sign, 0), p2)
        self.setPath(path)

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802
        super().paint(painter, option, widget)
        path = self.path()
        if path.isEmpty():
            return
        tip = path.pointAtPercent(1.0)
        before = path.pointAtPercent(0.96)
        dx, dy = tip.x() - before.x(), tip.y() - before.y()
        length = math.hypot(dx, dy)
        if length < 0.01:
            return
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        back = QPointF(tip.x() - ux * 10, tip.y() - uy * 10)
        arrow = QPolygonF([
            tip,
            QPointF(back.x() + px * 4.5, back.y() + py * 4.5),
            QPointF(back.x() - px * 4.5, back.y() - py * 4.5),
        ])
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ACCENT))
        painter.drawPolygon(arrow)


class WorkflowScene(QGraphicsScene):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.nodes: Dict[int, NodeItem] = {}
        self.edges: List[EdgeItem] = []
        self._next_id = 1
        self.setBackgroundBrush(QBrush(QColor(BG)))
        self.setSceneRect(-2000, -2000, 6000, 4000)

    def refresh_edges(self) -> None:
        for e in self.edges:
            e.refresh()

    def add_node(self, ntype: str, pos: QPointF, params: Optional[Dict[str, Any]] = None) -> NodeItem:
        node_id = self._next_id
        self._next_id += 1
        node = NodeItem(node_id, ntype, params or dict(DEFAULT_PARAMS.get(ntype, {})))
        node.setPos(pos)
        self.addItem(node)
        self.nodes[node_id] = node
        return node

    def connect(self, source: NodeItem, target: NodeItem) -> bool:
        if source is target or source.ntype == "archive" or target.ntype == "input":
            return False
        for e in self.edges:
            if e.source is source and e.target is target:
                return False
        edge = EdgeItem(source, target)
        self.addItem(edge)
        self.edges.append(edge)
        return True

    def remove_node(self, node: NodeItem) -> None:
        for e in [e for e in self.edges if e.source is node or e.target is node]:
            self.edges.remove(e)
            self.removeItem(e)
        self.nodes.pop(node.node_id, None)
        self.removeItem(node)

    def clear_all(self) -> None:
        for e in list(self.edges):
            self.removeItem(e)
        self.edges.clear()
        for n in list(self.nodes.values()):
            self.removeItem(n)
        self.nodes.clear()
        self._next_id = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 3,
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "edges": [{"from": e.source.node_id, "to": e.target.node_id} for e in self.edges],
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self.clear_all()
        max_id = 0
        for item in data.get("nodes") or []:
            node = self.add_node(
                item.get("type", "input"),
                QPointF(float(item.get("x") or 0), float(item.get("y") or 0)),
                item.get("params") or {},
            )
            node.node_id = int(item.get("id") or node.node_id)
            max_id = max(max_id, node.node_id)
            self.nodes[node.node_id] = node
        self._next_id = max_id + 1
        by_id = self.nodes
        for item in data.get("edges") or []:
            s, t = by_id.get(int(item.get("from") or 0)), by_id.get(int(item.get("to") or 0))
            if s and t:
                self.connect(s, t)


class WorkflowView(QGraphicsView):
    node_double_clicked = Signal(object)

    def __init__(self, scene: WorkflowScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.workflow_scene = scene
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setStyleSheet(f"QGraphicsView{{background:{BG};border:1px solid {BORDER};border-radius:10px;}}")
        self._link_from: Optional[NodeItem] = None
        self._temp: Optional[QGraphicsPathItem] = None

    def wheelEvent(self, event) -> None:  # noqa: N802
        if event.modifiers() & Qt.ControlModifier:
            factor = 1.12 if event.angleDelta().y() > 0 else 0.89
            self.scale(factor, factor)
        else:
            super().wheelEvent(event)

    def _node_at(self, pos: QPointF, right_port: bool = False) -> Optional[NodeItem]:
        for item in self.workflow_scene.items(pos):
            if isinstance(item, NodeItem):
                local = item.mapFromScene(pos)
                if right_port and local.x() >= NODE_W - 14:
                    return item
                if not right_port and local.x() <= 14:
                    return item
                if not right_port and 0 <= local.x() <= NODE_W and 0 <= local.y() <= NODE_H:
                    return item
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            scene_pos = self.mapToScene(event.pos())
            right = self._node_at(scene_pos, right_port=True)
            left = self._node_at(scene_pos, right_port=False)
            if right and right.ntype != "archive" and right.pos().x() + NODE_W - scene_pos.x() < 18:
                self._link_from = right
                self._temp = QGraphicsPathItem()
                self._temp.setPen(QPen(QColor(CYAN), 2, Qt.DashLine))
                self.workflow_scene.addItem(self._temp)
                return
            if left and left.ntype != "input" and self._link_from is not None:
                if self.workflow_scene.connect(self._link_from, left):
                    self._link_from = None
                    if self._temp:
                        self.workflow_scene.removeItem(self._temp)
                        self._temp = None
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._link_from and self._temp:
            p1 = self._link_from.pos() + QPointF(NODE_W, NODE_H / 2)
            p2 = self.mapToScene(event.pos())
            path = QPainterPath(p1)
            dx = max(abs(p2.x() - p1.x()) * 0.5, 30)
            path.cubicTo(p1 + QPointF(dx, 0), p2 - QPointF(dx, 0), p2)
            self._temp.setPath(path)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._temp is not None:
            self.workflow_scene.removeItem(self._temp)
            self._temp = None
            self._link_from = None
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        item = self.itemAt(event.pos())
        while item is not None and not isinstance(item, NodeItem):
            item = item.parentItem()
        if isinstance(item, NodeItem):
            self.node_double_clicked.emit(item)
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            for item in list(self.workflow_scene.selectedItems()):
                if isinstance(item, NodeItem):
                    self.workflow_scene.remove_node(item)
            return
        super().keyPressEvent(event)


class NodeDialog(QDialog):
    def __init__(self, node: NodeItem, parent=None) -> None:
        super().__init__(parent)
        self.node = node
        self.setWindowTitle(f"节点参数 · {TYPE_MAP.get(node.ntype, (node.ntype,))[0]}")
        self.setMinimumWidth(460)
        form = QFormLayout(self)
        form.setContentsMargins(18, 18, 18, 12)
        form.setSpacing(10)
        p = node.params
        self.fields: Dict[str, QWidget] = {}
        if node.ntype == "input":
            self.url = QLineEdit(str(p.get("url") or ""))
            self.url.setPlaceholderText("https://example.com/gallery")
            form.addRow("起始网址", self.url)
        elif node.ntype == "analyze":
            self.render = QCheckBox("使用 Playwright 渲染动态页面")
            self.render.setChecked(bool(p.get("render")))
            form.addRow("渲染", self.render)
            self.pages = QSpinBox()
            self.pages.setRange(1, 50)
            self.pages.setValue(int(p.get("max_pages") or 1))
            form.addRow("最多翻页", self.pages)
        elif node.ntype == "extract":
            self.depth = QSpinBox()
            self.depth.setRange(0, 3)
            self.depth.setValue(int(p.get("depth") or 0))
            form.addRow("链接深度", self.depth)
            self.css = QCheckBox("解析背景图 / 内联样式")
            self.css.setChecked(bool(p.get("css", True)))
            form.addRow("背景图", self.css)
        elif node.ntype == "hd":
            self.side = QSpinBox()
            self.side.setRange(200, 8000)
            self.side.setSingleStep(100)
            self.side.setValue(int(p.get("min_side") or 1200))
            form.addRow("原图最小短边(px)", self.side)
        elif node.ntype == "filter":
            self.min_w = QSpinBox(); self.min_w.setRange(0, 20000); self.min_w.setValue(int(p.get("min_width") or 0))
            self.min_h = QSpinBox(); self.min_h.setRange(0, 20000); self.min_h.setValue(int(p.get("min_height") or 0))
            self.formats = QLineEdit(str(p.get("formats") or ""))
            form.addRow("最小宽度", self.min_w)
            form.addRow("最小高度", self.min_h)
            form.addRow("允许格式", self.formats)
        elif node.ntype == "ai":
            self.mode = QComboBox()
            self.mode.addItems(["本地关键词分类", "本地模型 + 关键词"])
            self.mode.setCurrentText(str(p.get("mode") or "本地关键词分类"))
            form.addRow("识别方式", self.mode)
            tip = QLabel("基于文件名、URL 与页面上下文的关键词分类，不依赖云端。")
            tip.setWordWrap(True)
            tip.setObjectName("Muted")
            form.addRow("说明", tip)
        elif node.ntype == "dedup":
            self.method = QComboBox()
            self.method.addItems(["URL + 尺寸", "仅 URL", "URL + 分辨率 + 格式"])
            self.method.setCurrentText(str(p.get("method") or "URL + 尺寸"))
            form.addRow("去重方式", self.method)
        elif node.ntype == "download":
            self.count = QSpinBox(); self.count.setRange(1, 20000); self.count.setValue(int(p.get("max_count") or 200))
            self.workers = QSpinBox(); self.workers.setRange(1, 32); self.workers.setValue(int(p.get("workers") or 6))
            form.addRow("最多下载", self.count)
            form.addRow("并发线程", self.workers)
        elif node.ntype == "archive":
            self.mode = QComboBox()
            self.mode.addItems(["按 AI 分类", "按图片格式", "不移动，仅记录"])
            self.mode.setCurrentText(str(p.get("mode") or "按 AI 分类"))
            form.addRow("归档方式", self.mode)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def result_params(self) -> Dict[str, Any]:
        p = dict(self.node.params)
        t = self.node.ntype
        if t == "input":
            p["url"] = self.url.text().strip()
        elif t == "analyze":
            p.update(render=self.render.isChecked(), max_pages=self.pages.value())
        elif t == "extract":
            p.update(depth=self.depth.value(), css=self.css.isChecked())
        elif t == "hd":
            p["min_side"] = self.side.value()
        elif t == "filter":
            p.update(min_width=self.min_w.value(), min_height=self.min_h.value(), formats=self.formats.text().strip())
        elif t == "ai":
            p["mode"] = self.mode.currentText()
        elif t == "dedup":
            p["method"] = self.method.currentText()
        elif t == "download":
            p.update(max_count=self.count.value(), workers=self.workers.value())
        elif t == "archive":
            p["mode"] = self.mode.currentText()
        return p


class WorkflowWorker(QThread):
    log = Signal(str, str)
    progress = Signal(int, int, str)
    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, graph: Dict[str, Any], settings: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.graph = graph
        self.settings = dict(settings)
        self._stop = False
        self._pause = False
        self._task_id = 0
        self._archive_root = Path()

    def stop(self) -> None:
        self._stop = True

    def set_paused(self, paused: bool) -> None:
        self._pause = paused

    def _wait(self) -> None:
        while self._pause and not self._stop:
            time.sleep(0.15)

    def run(self) -> None:
        fetcher = None
        try:
            nodes = {int(n["id"]): n for n in self.graph.get("nodes") or []}
            edges = self.graph.get("edges") or []
            if not nodes:
                raise ValueError("工作流为空，请先添加节点")
            adj: Dict[int, List[int]] = {}
            for e in edges:
                adj.setdefault(int(e["from"]), []).append(int(e["to"]))
            start = next((n for n in nodes.values() if n["type"] == "input"), None)
            if not start:
                raise ValueError("缺少「网页输入」节点")
            order: List[Dict[str, Any]] = []
            current: Optional[Dict[str, Any]] = start
            seen = set()
            while current and int(current["id"]) not in seen:
                order.append(current)
                seen.add(int(current["id"]))
                nxt = adj.get(int(current["id"])) or []
                current = nodes.get(nxt[0]) if nxt else None
            self.log.emit("info", "执行顺序：" + " → ".join(TYPE_MAP.get(n["type"], (n["type"],))[0] for n in order))

            items: List[Dict[str, Any]] = []
            url = ""
            page_url = ""
            total_steps = len(order)
            downloaded = 0
            for idx, node in enumerate(order, 1):
                if self._stop:
                    raise RuntimeError("用户已停止工作流")
                self._wait()
                ntype = node["type"]
                params = node.get("params") or {}
                self.progress.emit(idx, total_steps, TYPE_MAP.get(ntype, (ntype,))[0])
                self.log.emit("run", f"[{idx}/{total_steps}] {TYPE_MAP.get(ntype, (ntype,))[0]} 开始")
                if ntype == "input":
                    url = (params.get("url") or "").strip()
                    if not url:
                        raise ValueError("网页输入节点未设置网址")
                    if not url.startswith(("http://", "https://")):
                        url = "https://" + url
                    page_url = url
                    self.log.emit("ok", f"起始网址：{url}")
                elif ntype == "analyze":
                    fetcher = PageFetcher({**self.settings, "render_js": bool(params.get("render")) or self.settings.get("render_js")})
                    html, final = fetcher.fetch_html(url, render=bool(params.get("render")))
                    st = analyze_structure(html, final)
                    page_url = final
                    self.log.emit("ok", f"页面结构：{st.summary()}")
                    self.log.emit("info", f"建议：{st.recommendation()}")
                    max_pages = int(params.get("max_pages") or 1)
                    extras: List[str] = []
                    if max_pages > 1:
                        links = extract_links(html, final)
                        nxt = links.next_page
                        seen_pages = {final}
                        for _ in range(max_pages - 1):
                            if not nxt or nxt in seen_pages or self._stop:
                                break
                            seen_pages.add(nxt)
                            try:
                                h2, f2 = fetcher.fetch_html(nxt, render=bool(params.get("render")))
                                st2 = analyze_structure(h2, f2)
                                found2 = extract_images(h2, f2)
                                for c in found2:
                                    items.append(self._candidate(c, f2))
                                self.log.emit("ok", f"翻页 {nxt}：{st2.summary()}")
                                nxt = extract_links(h2, f2).next_page
                            except Exception as exc:
                                self.log.emit("warn", f"翻页失败：{exc}")
                                break
                elif ntype == "extract":
                    if not page_url:
                        raise ValueError("图片提取前需要先执行网页分析")
                    html, final = fetcher.fetch_html(page_url, render=bool(self.settings.get("render_js")))
                    cands = extract_images(html, final, include_css=bool(params.get("css", True)))
                    items = [self._candidate(c, final) for c in cands]
                    depth = int(params.get("depth") or 0)
                    if depth > 0:
                        seen_pages = {final}
                        queue = [(final, 0)]
                        while queue and not self._stop:
                            cur, d = queue.pop(0)
                            if d >= depth:
                                continue
                            try:
                                h, f = (html, final) if cur == final else fetcher.fetch_html(cur)
                                for link, _text in extract_links(h, f).links[:30]:
                                    if link in seen_pages:
                                        continue
                                    seen_pages.add(link)
                                    queue.append((link, d + 1))
                                    h2, f2 = fetcher.fetch_html(link)
                                    for c in extract_images(h2, f2):
                                        items.append(self._candidate(c, f2))
                            except Exception as exc:
                                self.log.emit("warn", f"子页解析失败：{exc}")
                    self.log.emit("ok", f"提取到 {len(items)} 个图片候选")
                elif ntype == "hd":
                    min_side = int(params.get("min_side") or 1200)
                    kept = []
                    for it in items:
                        it["original_url"] = it.get("original_url") or it.get("url")
                        w, h = int(it.get("width") or 0), int(it.get("height") or 0)
                        if w and h and min(w, h) < min_side and "thumb" in (it.get("url") or ""):
                            continue
                        kept.append(it)
                    items = kept
                    self.log.emit("ok", f"高清优先保留 {len(items)} 个候选")
                elif ntype == "filter":
                    mw, mh = int(params.get("min_width") or 0), int(params.get("min_height") or 0)
                    fmts = [x.strip().lower().lstrip(".") for x in str(params.get("formats") or "").split(",") if x.strip()]
                    kept = []
                    for it in items:
                        w, h = int(it.get("width") or 0), int(it.get("height") or 0)
                        if mw and w and w < mw:
                            continue
                        if mh and h and h < mh:
                            continue
                        if fmts and it.get("fmt") and it["fmt"].lower() not in fmts:
                            continue
                        kept.append(it)
                    items = kept
                    self.log.emit("ok", f"筛选后保留 {len(items)} 个")
                elif ntype == "ai":
                    for it in items:
                        cat, keywords = self._classify(it)
                        it["ai_category"] = cat
                        it["ai_keywords"] = keywords
                        it["ai_desc"] = f"{cat}图片，关键词：{keywords}"
                    self.log.emit("ok", f"已对 {len(items)} 张图片生成分类与关键词")
                elif ntype == "dedup":
                    seen = set()
                    kept = []
                    for it in items:
                        key = (it.get("original_url") or it.get("url") or "").split("?")[0]
                        if params.get("method") != "仅 URL":
                            key += f"|{it.get('width') or 0}x{it.get('height') or 0}"
                        if key in seen:
                            continue
                        seen.add(key)
                        kept.append(it)
                    removed = len(items) - len(kept)
                    items = kept
                    self.log.emit("ok", f"去重移除 {removed} 个，剩余 {len(items)} 个")
                elif ntype == "download":
                    if not items:
                        raise ValueError("没有可下载的图片，请检查上游节点")
                    limit = int(params.get("max_count") or 200)
                    downloaded = self._download(items[:limit], page_url, int(params.get("workers") or 6))
                    self.log.emit("ok", f"下载完成：成功 {downloaded} 张")
                elif ntype == "archive":
                    moved = self._archive(params.get("mode") or "按 AI 分类")
                    self.log.emit("ok", f"归档完成：{moved} 个文件已整理")
                self.log.emit("done", f"{TYPE_MAP.get(ntype, (ntype,))[0]} 完成")
            self.finished_ok.emit({"items": len(items), "downloaded": downloaded})
        except Exception as exc:
            self.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            if fetcher:
                try:
                    fetcher.close()
                except Exception:
                    pass

    @staticmethod
    def _candidate(c, page_url: str) -> Dict[str, Any]:
        return {
            "url": c.url,
            "original_url": c.original_url or c.url,
            "thumb_url": c.thumb_url,
            "filename": "",
            "fmt": c.fmt,
            "width": c.width,
            "height": c.height,
            "page_url": page_url,
            "referer": page_url,
            "ai_category": "",
            "ai_keywords": "",
            "ai_desc": "",
        }

    def _classify(self, item: Dict[str, Any]) -> Tuple[str, str]:
        text = " ".join(str(item.get(k) or "") for k in ("url", "filename", "alt", "page_url")).lower()
        best, score = "其他", 0
        for cat, words in CATEGORY_WORDS.items():
            hit = sum(1 for w in words if w.lower() in text)
            if hit > score:
                best, score = cat, hit
        kws = [w for w in ("高清", "原图") if w in text]
        kws.append(best)
        return best, "，".join(dict.fromkeys(kws)) or "图片"

    def _download(self, items: List[Dict[str, Any]], page_url: str, workers: int) -> int:
        settings = dict(self.settings)
        base = Path(settings.get("download_dir") or "downloads")
        task_name = f"工作流 {time.strftime('%m%d-%H%M%S')}"
        target = base / task_name
        target.mkdir(parents=True, exist_ok=True)
        task_id = db.create_task(task_name, [page_url], settings, str(target), 0)
        self._task_id = task_id
        self._archive_root = target
        db.add_images(task_id, items)
        rows = db.list_images(task_id=task_id, status="pending")
        if not rows:
            return 0
        done_count = 0
        lock_total = len(rows)
        engine = DownloadEngine(
            settings, target, lambda *_: None, lambda *_: None,
            lambda: self._stop, self._wait,
        )
        def one(row: Dict[str, Any]) -> bool:
            res = engine.download_one(row)
            status = res.get("status") or "failed"
            saved = res.get("path") or ""
            db.update_image(
                int(row["id"]), status=status, path=saved,
                filename=Path(saved).name if saved else "",
                size=int(res.get("bytes") or 0), fmt=res.get("fmt") or row.get("fmt") or "",
                width=int(res.get("width") or row.get("width") or 0),
                height=int(res.get("height") or row.get("height") or 0),
                sha1=res.get("sha1") or "", error=res.get("error") or "",
            )
            return status == "done"
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 16))) as pool:
            futures = {pool.submit(one, r): r for r in rows}
            for i, fut in enumerate(as_completed(futures), 1):
                if self._stop:
                    break
                try:
                    if fut.result():
                        done_count += 1
                except Exception as exc:
                    self.log.emit("warn", f"#{futures[fut].get('id')} 下载异常：{exc}")
                self.progress.emit(i, lock_total, "下载图片")
        db.update_task(task_id, status="done" if not self._stop else "stopped", total=lock_total, done=done_count)
        return done_count

    def _archive(self, mode: str) -> int:
        if mode == "不移动，仅记录" or not self._task_id:
            return 0
        rows = db.list_images(task_id=self._task_id, status="done")
        moved = 0
        for row in rows:
            path = Path(row.get("path") or "")
            if not path.exists():
                continue
            if mode == "按图片格式":
                folder = self._archive_root / "归档" / "按格式" / (row.get("fmt") or "other")
            else:
                folder = self._archive_root / "归档" / "按分类" / (row.get("ai_category") or "其他")
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / path.name
            if dest.exists():
                dest = folder / f"{path.stem}_{row['id']}{path.suffix}"
            try:
                shutil.move(str(path), str(dest))
                db.update_image(int(row["id"]), path=str(dest))
                moved += 1
            except Exception:
                continue
        return moved


class WorkflowPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._worker: Optional[WorkflowWorker] = None
        self._file = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(10)
        header = PageHeader("自动化工作流", "拖拽节点并连线：网页输入 → 分析 → 提取 → 高清 → 筛选 → AI → 去重 → 下载 → 归档")
        root.addWidget(header)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_run = primary_button("运行工作流", "play")
        self.btn_run.clicked.connect(self.run_workflow)
        self.btn_pause = ghost_button("暂停", "pause")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop = ghost_button("停止", "stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_workflow)
        bar.addWidget(self.btn_run)
        bar.addWidget(self.btn_pause)
        bar.addWidget(self.btn_stop)
        bar.addSpacing(12)
        btn_save = ghost_button("保存", "sheet")
        btn_save.clicked.connect(self.save_workflow)
        btn_load = ghost_button("加载", "folder")
        btn_load.clicked.connect(self.load_workflow)
        btn_clear = ghost_button("清空画布", "refresh")
        btn_clear.clicked.connect(self.clear_canvas)
        bar.addWidget(btn_save)
        bar.addWidget(btn_load)
        bar.addWidget(btn_clear)
        bar.addStretch(1)
        self.step_label = QLabel("未运行")
        self.step_label.setObjectName("Muted")
        bar.addWidget(self.step_label)
        root.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        # 左侧节点库
        left = QFrame()
        left.setObjectName("Card")
        left.setFixedWidth(178)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(12, 12, 12, 12)
        left_lay.setSpacing(6)
        title = QLabel("节点库")
        title.setObjectName("SectionTitle")
        left_lay.addWidget(title)
        tip = QLabel("点击添加，画布内拖动节点\n拖动右侧圆点到下一节点连线")
        tip.setObjectName("Dim")
        tip.setWordWrap(True)
        left_lay.addWidget(tip)
        for ntype, label, desc in NODE_TYPES:
            btn = ghost_button(label, "spark")
            btn.setToolTip(desc)
            btn.clicked.connect(lambda _=False, t=ntype: self.add_palette_node(t))
            left_lay.addWidget(btn)
        left_lay.addStretch(1)
        split.addWidget(left)

        # 中间画布
        self.scene = WorkflowScene(self)
        self.view = WorkflowView(self.scene, self)
        self.view.node_double_clicked.connect(self.edit_node)
        split.addWidget(self.view)

        # 右侧日志/检查器
        right = QFrame()
        right.setObjectName("Card")
        right.setFixedWidth(290)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(12, 12, 12, 12)
        right_lay.setSpacing(8)
        log_title = QLabel("执行日志")
        log_title.setObjectName("SectionTitle")
        right_lay.addWidget(log_title)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(800)
        right_lay.addWidget(self.log, 1)
        self.summary = QLabel("节点 0 · 连线 0")
        self.summary.setObjectName("Muted")
        right_lay.addWidget(self.summary)
        split.addWidget(right)
        split.setSizes([178, 840, 290])
        root.addWidget(split, 1)

        self.scene.changed.connect(lambda *_: self.summary.setText(
            f"节点 {len(self.scene.nodes)} · 连线 {len(self.scene.edges)}"
        ))
        self.load_default()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self.view.centerOn(QPointF(320, 280)))

    # ---------- 画布 ----------
    def add_palette_node(self, ntype: str) -> None:
        count = len(self.scene.nodes)
        pos = QPointF(60 + (count % 4) * 230, 60 + (count // 4) * 130)
        node = self.scene.add_node(ntype, pos)
        prev = list(self.scene.nodes.values())[-2] if len(self.scene.nodes) > 1 else None
        if prev and prev.ntype != "archive":
            self.scene.connect(prev, node)
        self.log_line(f"已添加节点：{TYPE_MAP[ntype][0]}")

    def edit_node(self, node: NodeItem) -> None:
        dlg = NodeDialog(node, self)
        if dlg.exec() == QDialog.Accepted:
            node.params = dlg.result_params()
            node.update()
            self.log_line(f"已更新 {TYPE_MAP.get(node.ntype, (node.ntype,))[0]} 参数")

    def clear_canvas(self) -> None:
        if self.scene.nodes and QMessageBox.question(self, "清空画布", "确定删除所有节点和连线？") != QMessageBox.Yes:
            return
        self.scene.clear_all()
        self.log_line("画布已清空")

    def load_default(self) -> None:
        saved = self.config.get("workflow_default")
        if isinstance(saved, dict) and saved.get("nodes"):
            self.scene.load_dict(saved)
            return
        x0, y0, gap_x, gap_y = 40, 40, 235, 138
        prev = None
        for i, (ntype, _label, _desc) in enumerate(NODE_TYPES):
            row, col = i // 3, i % 3
            if row % 2 == 1:
                col = 2 - col
            node = self.scene.add_node(ntype, QPointF(x0 + col * gap_x, y0 + row * gap_y))
            if prev:
                self.scene.connect(prev, node)
            prev = node

    def save_workflow(self) -> None:
        data = self.scene.to_dict()
        self.config.set("workflow_default", data)
        self.config.save()
        path, _ = QFileDialog.getSaveFileName(self, "保存工作流", "workflow_v3.json", "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self._file = path
            toast(self, "工作流已保存", "success")
        else:
            toast(self, "已保存为默认工作流", "success")

    def load_workflow(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "加载工作流", "", "JSON (*.json)")
        if not path:
            data = self.config.get("workflow_default")
            if isinstance(data, dict):
                self.scene.load_dict(data)
                toast(self, "已加载默认工作流", "info")
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.scene.load_dict(data)
            self._file = path
            toast(self, "工作流已加载", "success")
        except Exception as exc:
            toast(self, f"加载失败：{exc}", "error")

    # ---------- 运行 ----------
    def run_workflow(self) -> None:
        if self._worker and self._worker.isRunning():
            toast(self, "工作流正在运行", "info")
            return
        self.log.clear()
        self.btn_run.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_stop.setEnabled(True)
        self._worker = WorkflowWorker(self.scene.to_dict(), self.config.as_dict(), self)
        self._worker.log.connect(self.log_line)
        self._worker.progress.connect(self.on_progress)
        self._worker.finished_ok.connect(self.on_finished)
        self._worker.failed.connect(self.on_failed)
        self._worker.start()

    def toggle_pause(self) -> None:
        if not self._worker:
            return
        paused = self.btn_pause.text() == "暂停"
        self._worker.set_paused(paused)
        self.btn_pause.setText("继续" if paused else "暂停")
        self.log_line("工作流已暂停" if paused else "工作流继续")

    def stop_workflow(self) -> None:
        if self._worker:
            self._worker.stop()
            self.log_line("正在停止工作流…")

    def on_progress(self, current: int, total: int, name: str) -> None:
        self.step_label.setText(f"执行中 {current}/{total} · {name}")

    def on_finished(self, summary: Dict[str, Any]) -> None:
        self.btn_run.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.step_label.setText("已完成")
        self.log_line(
            f"工作流完成：候选 {summary.get('items', 0)} 张，下载成功 {summary.get('downloaded', 0)} 张"
        )
        toast(self, "工作流执行完成", "success")

    def on_failed(self, message: str) -> None:
        self.btn_run.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_stop.setEnabled(False)
        self.btn_pause.setText("暂停")
        self.step_label.setText("执行失败")
        self.log_line(f"执行失败：{message}", "error")
        toast(self, f"工作流失败：{message}", "error")

    def log_line(self, message: str, level: str = "info") -> None:
        prefix = {"info": "·", "ok": "✓", "warn": "!", "error": "×", "run": "▶", "done": "✓"}.get(level, "·")
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')} {prefix} {message}")
