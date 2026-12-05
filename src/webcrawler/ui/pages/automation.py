"""自动化任务页：创建「采集→筛选→去重→AI→下载→归档」工作流，支持定时执行。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...config import Config
from ...db import db
from ...services.workflow import AutomationService, next_run_time
from ..theme import COLORS
from ..widgets import Card, PageHeader, danger_button, ghost_button, primary_button, toast
from .base import Page

STEPS = [
    ("extract", "网页分析 / 图片提取"),
    ("filter", "图片筛选"),
    ("dedupe", "相似去重"),
    ("ai", "AI 分类"),
    ("download", "批量下载"),
    ("archive", "自动归档"),
]


class WorkflowDialog(QDialog):
    def __init__(self, config: Config, wf: Dict[str, Any] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑自动化流程" if wf else "新建自动化流程")
        self.setMinimumWidth(560)
        self.wf = wf or {}
        cfg = dict(self.wf.get("config") or {})
        options = dict(cfg.get("options") or {})
        steps = [s for s in (cfg.get("steps") or ["extract", "filter", "dedupe", "ai", "download", "archive"])]

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        self.name = QLineEdit(self.wf.get("name", ""))
        self.name.setPlaceholderText("例如：每日壁纸采集")
        form.addRow("流程名称", self.name)
        lay.addLayout(form)

        lay.addWidget(QLabel("起始网址（每行一个）"))
        self.urls = QPlainTextEdit("\n".join(cfg.get("urls") or []))
        self.urls.setFixedHeight(76)
        lay.addWidget(self.urls)

        save_row = QHBoxLayout()
        self.save_dir = QLineEdit(cfg.get("save_dir") or "")
        self.save_dir.setPlaceholderText("留空使用下载目录下的流程名称子文件夹")
        save_row.addWidget(self.save_dir, 1)
        btn = ghost_button("", "folder")
        btn.setFixedWidth(38)
        btn.clicked.connect(self.pick_dir)
        save_row.addWidget(btn)
        lay.addLayout(save_row)

        lay.addWidget(QLabel("执行步骤"))
        self.step_boxes: Dict[str, QCheckBox] = {}
        grid = QHBoxLayout()
        for key, label in STEPS:
            cb = QCheckBox(label)
            cb.setChecked(key in steps)
            self.step_boxes[key] = cb
            grid.addWidget(cb)
        grid.addStretch(1)
        lay.addLayout(grid)

        opt = QHBoxLayout()
        self.render = QCheckBox("JS 渲染")
        self.render.setChecked(bool(options.get("render_js")))
        self.pagination = QCheckBox("自动翻页")
        self.pagination.setChecked(bool(options.get("pagination", True)))
        self.ai_enabled = QCheckBox("使用远程 AI（需在设置中配置）")
        self.ai_enabled.setChecked(bool(options.get("ai_enabled")))
        self.depth = QSpinBox()
        self.depth.setRange(0, 5)
        self.depth.setValue(int(options.get("depth", 0)))
        self.depth.setPrefix("深度 ")
        opt.addWidget(self.render)
        opt.addWidget(self.pagination)
        opt.addWidget(self.depth)
        opt.addWidget(self.ai_enabled)
        lay.addLayout(opt)

        form2 = QFormLayout()
        self.archive = QComboBox()
        for text, key in [("按分类归档", "category"), ("按网站归档", "site"), ("按日期归档", "date")]:
            self.archive.addItem(text, key)
        idx = self.archive.findData(cfg.get("archive") or "category")
        self.archive.setCurrentIndex(max(0, idx))
        form2.addRow("归档方式", self.archive)
        self.schedule = QComboBox()
        for text, key in [("手动执行", "manual"), ("每 30 分钟", "30m"), ("每小时", "1h"),
                          ("每 6 小时", "6h"), ("每天 03:00", "daily:03:00"), ("每天 20:00", "daily:20:00")]:
            self.schedule.addItem(text, key)
        idx = self.schedule.findData(self.wf.get("schedule") or "manual")
        self.schedule.setCurrentIndex(max(0, idx) if idx >= 0 else 0)
        form2.addRow("定时执行", self.schedule)
        self.enabled = QCheckBox("启用（定时触发与手动执行均可用）")
        self.enabled.setChecked(bool(self.wf.get("enabled", True)))
        form2.addRow("", self.enabled)
        lay.addLayout(form2)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def pick_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存目录", self.save_dir.text())
        if path:
            self.save_dir.setText(path)

    def config_dict(self) -> Dict[str, Any]:
        return {
            "urls": [l.strip() for l in self.urls.toPlainText().splitlines() if l.strip()],
            "save_dir": self.save_dir.text().strip(),
            "steps": [k for k, cb in self.step_boxes.items() if cb.isChecked()],
            "options": {
                "render_js": self.render.isChecked(),
                "pagination": self.pagination.isChecked(),
                "depth": self.depth.value(),
                "ai_enabled": self.ai_enabled.isChecked(),
            },
            "archive": self.archive.currentData(),
        }


class AutomationPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, service: AutomationService, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.service = service
        self._workflows: List[Dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("自动化任务", "把采集、筛选、去重、识别、下载与归档串成一条流程")
        self.btn_new = primary_button("新建流程", "plus")
        self.btn_new.clicked.connect(self.new_workflow)
        self.btn_refresh = ghost_button("刷新", "refresh")
        self.btn_refresh.clicked.connect(self.reload)
        header.add_action(self.btn_refresh)
        header.add_action(self.btn_new)
        root.addWidget(header)

        card = Card("流程列表", "定时调度器每 30 秒检查一次；执行记录写入运行日志")
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["名称", "步骤", "定时", "上次执行", "下次执行", "状态"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 190)
        hv.resizeSection(2, 110)
        hv.resizeSection(3, 150)
        hv.resizeSection(4, 150)
        hv.resizeSection(5, 80)
        hv.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(lambda r, c: self.edit_workflow())
        card.body.addWidget(self.table)

        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.btn_run = primary_button("立即执行", "play")
        self.btn_run.clicked.connect(self.run_workflow)
        self.btn_edit = ghost_button("编辑", "sheet")
        self.btn_edit.clicked.connect(self.edit_workflow)
        self.btn_toggle = ghost_button("启用/停用", "check")
        self.btn_toggle.clicked.connect(self.toggle_enabled)
        self.btn_del = danger_button("删除", "trash")
        self.btn_del.clicked.connect(self.delete_workflow)
        for b in (self.btn_run, self.btn_edit, self.btn_toggle, self.btn_del):
            ops.addWidget(b)
        ops.addStretch(1)
        self.running_label = QLabel("调度器运行中")
        self.running_label.setObjectName("Muted")
        ops.addWidget(self.running_label)
        card.body.addLayout(ops)
        root.addWidget(card, 1)

        log_card = Card("自动化日志")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(600)
        self.log_view.setStyleSheet(
            f"background:{COLORS['bg_alt']};border:1px solid {COLORS['border']};border-radius:8px;"
            f"font-size:12px;color:{COLORS['text_sub']};"
        )
        log_card.body.addWidget(self.log_view)
        root.addWidget(log_card, 1)

        self.service.log.connect(self.on_log)
        self.service.changed.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        self._workflows = db.list_workflows()
        names = dict(STEPS)
        self.table.setRowCount(len(self._workflows))
        for r, wf in enumerate(self._workflows):
            cfg = wf.get("config") or {}
            steps = " → ".join(names.get(s, s) for s in (cfg.get("steps") or []))
            self.table.setItem(r, 0, QTableWidgetItem(wf["name"]))
            self.table.setItem(r, 1, QTableWidgetItem(steps or "（未配置步骤）"))
            sched = wf.get("schedule") or "manual"
            self.table.setItem(r, 2, QTableWidgetItem("手动" if sched == "manual" else sched))
            self.table.setItem(r, 3, QTableWidgetItem(wf.get("last_run") or "-"))
            self.table.setItem(r, 4, QTableWidgetItem(wf.get("next_run") or "-"))
            self.table.setItem(r, 5, QTableWidgetItem("启用" if wf.get("enabled") else "停用"))
            self.table.setRowHeight(r, 40)

    def _current(self) -> Dict[str, Any] | None:
        r = self.table.currentRow()
        return self._workflows[r] if 0 <= r < len(self._workflows) else None

    def new_workflow(self) -> None:
        dialog = WorkflowDialog(self.config, None, self)
        if dialog.exec() == QDialog.Accepted:
            name = dialog.name.text().strip()
            if not name:
                toast(self, "请填写流程名称", "warn")
                return
            cfg = dialog.config_dict()
            if not cfg["urls"]:
                toast(self, "请至少填写一个起始网址", "warn")
                return
            wf_id = db.add_workflow(name, cfg, dialog.schedule.currentData())
            db.update_workflow(wf_id,
                               enabled=1 if dialog.enabled.isChecked() else 0,
                               next_run=next_run_time(dialog.schedule.currentData()))
            self.reload()
            toast(self, "流程已创建", "success")

    def edit_workflow(self) -> None:
        wf = self._current()
        if not wf:
            toast(self, "请先选择一个流程", "warn")
            return
        dialog = WorkflowDialog(self.config, wf, self)
        if dialog.exec() == QDialog.Accepted:
            name = dialog.name.text().strip()
            if not name:
                toast(self, "请填写流程名称", "warn")
                return
            cfg = dialog.config_dict()
            db.update_workflow(wf["id"], name=name, config=cfg, schedule=dialog.schedule.currentData(),
                               enabled=1 if dialog.enabled.isChecked() else 0,
                               next_run=next_run_time(dialog.schedule.currentData()))
            self.reload()
            toast(self, "流程已更新", "success")

    def run_workflow(self) -> None:
        wf = self._current()
        if not wf:
            toast(self, "请先选择一个流程", "warn")
            return
        if not wf.get("enabled"):
            toast(self, "该流程已停用，请先启用", "warn")
            return
        if self.service.run_workflow(wf["id"]):
            toast(self, f"流程「{wf['name']}」已开始执行", "info")
        self.reload()

    def toggle_enabled(self) -> None:
        wf = self._current()
        if not wf:
            toast(self, "请先选择一个流程", "warn")
            return
        enabled = 0 if wf.get("enabled") else 1
        db.update_workflow(wf["id"], enabled=enabled,
                           next_run=next_run_time(wf.get("schedule") or "manual") if enabled else "")
        self.reload()
        toast(self, "已启用" if enabled else "已停用", "success")

    def delete_workflow(self) -> None:
        wf = self._current()
        if not wf:
            toast(self, "请先选择一个流程", "warn")
            return
        if QMessageBox.question(self, "删除流程", f"确定删除流程「{wf['name']}」吗？") == QMessageBox.Yes:
            db.delete_workflow(wf["id"])
            self.reload()
            toast(self, "流程已删除", "info")

    def on_log(self, level: str, message: str) -> None:
        mark = {"error": "✕", "warn": "!", "info": "·"}.get(level, "·")
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {mark} {message}")
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()
