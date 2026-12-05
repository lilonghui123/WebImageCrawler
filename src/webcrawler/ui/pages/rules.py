"""网站规则库：按域名保存采集规则（渲染/懒加载/分页选择器/深度/筛选），可编辑与验证。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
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
from ...crawler.fetcher import PageFetcher
from ...crawler.parser import analyze_structure
from ...db import db
from ..theme import COLORS
from ..widgets import Card, PageHeader, danger_button, ghost_button, primary_button, toast
from .base import Page


class RuleDialog(QDialog):
    def __init__(self, config: Config, rule: Dict[str, Any] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑网站规则" if rule else "新建网站规则")
        self.setMinimumWidth(520)
        self.rule = rule or {}
        cfg = dict(self.rule.get("config") or {})

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        self.name = QLineEdit(self.rule.get("name", ""))
        self.name.setPlaceholderText("例如：示例图片站")
        form.addRow("规则名称", self.name)
        self.domain = QLineEdit(self.rule.get("domain", ""))
        self.domain.setPlaceholderText("example.com（按域名自动匹配）")
        form.addRow("网站域名", self.domain)
        self.url_hint = QLineEdit()
        self.url_hint.setPlaceholderText("可选：用于测试的示例页面 https://…")
        form.addRow("测试地址", self.url_hint)
        lay.addLayout(form)

        checks = QHBoxLayout()
        self.render = QCheckBox("JS 渲染")
        self.render.setChecked(bool(cfg.get("render_js")))
        self.lazy = QCheckBox("懒加载滚动")
        self.lazy.setChecked(bool(cfg.get("lazy_scroll", 1)))
        self.infinite = QCheckBox("无限滚动")
        self.infinite.setChecked(bool(cfg.get("infinite_scroll")))
        self.pagination = QCheckBox("自动翻页")
        self.pagination.setChecked(bool(cfg.get("pagination", True)))
        for w in (self.render, self.lazy, self.infinite, self.pagination):
            checks.addWidget(w)
        checks.addStretch(1)
        lay.addLayout(checks)

        nums = QFormLayout()
        nums.setSpacing(8)
        self.depth = QSpinBox()
        self.depth.setRange(0, 5)
        self.depth.setValue(int(cfg.get("depth", 0)))
        nums.addRow("链接深度", self.depth)
        self.max_pages = QSpinBox()
        self.max_pages.setRange(1, 500)
        self.max_pages.setValue(int(cfg.get("max_pages", 30)))
        nums.addRow("页面上限", self.max_pages)
        self.lazy_count = QSpinBox()
        self.lazy_count.setRange(0, 60)
        self.lazy_count.setValue(int(cfg.get("lazy_scroll", 6) or 0))
        nums.addRow("滚动次数", self.lazy_count)
        self.min_w = QSpinBox()
        self.min_w.setRange(0, 10000)
        self.min_w.setSuffix(" px")
        self.min_w.setValue(int(cfg.get("min_width", 0)))
        nums.addRow("最小宽度", self.min_w)
        self.next_selector = QLineEdit(str(cfg.get("next_selector", "")))
        self.next_selector.setPlaceholderText("自定义「下一页」CSS 选择器，可留空")
        nums.addRow("下一页选择器", self.next_selector)
        lay.addLayout(nums)

        lay.addWidget(QLabel("包含链接（正则，每行一个，留空不限制）"))
        self.include = QPlainTextEdit("\n".join(cfg.get("include") or []))
        self.include.setFixedHeight(56)
        lay.addWidget(self.include)
        lay.addWidget(QLabel("排除链接（正则，每行一个）"))
        self.exclude = QPlainTextEdit("\n".join(cfg.get("exclude") or []))
        self.exclude.setFixedHeight(56)
        lay.addWidget(self.exclude)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def config_dict(self) -> Dict[str, Any]:
        return {
            "render_js": self.render.isChecked(),
            "lazy_scroll": self.lazy_count.value() if self.lazy.isChecked() else 0,
            "infinite_scroll": self.infinite.isChecked(),
            "pagination": self.pagination.isChecked(),
            "depth": self.depth.value(),
            "max_pages": self.max_pages.value(),
            "min_width": self.min_w.value(),
            "next_selector": self.next_selector.text().strip(),
            "include": [l.strip() for l in self.include.toPlainText().splitlines() if l.strip()],
            "exclude": [l.strip() for l in self.exclude.toPlainText().splitlines() if l.strip()],
        }


class TestWorker(QThread):
    done = Signal(dict)

    def __init__(self, config: Config, url: str, rule: Dict[str, Any]) -> None:
        super().__init__()
        self.config = config
        self.url = url
        self.rule = rule

    def run(self) -> None:
        settings = self.config.as_dict()
        settings.update(self.rule)
        settings["robots"] = False
        fetcher = PageFetcher(settings)
        result: Dict[str, Any] = {"ok": False, "error": "", "url": self.url}
        try:
            html, final = fetcher.fetch_html(self.url, render=bool(self.rule.get("render_js")))
            info = analyze_structure(html, final)
            result.update({
                "ok": True, "final": final, "length": len(html),
                "images": info.images_static + info.lazy_attrs,
                "scripts": info.scripts, "dynamic": info.dynamic_likely,
                "has_next": info.has_next, "infinite": info.infinite_hint,
            })
        except Exception as exc:
            result["error"] = str(exc)[:240]
        finally:
            fetcher.close()
        self.done.emit(result)


class RulesPage(Page):
    request_navigate = Signal(int)

    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._rules: List[Dict[str, Any]] = []
        self._tester: TestWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("网站规则管理", "保存每个网站的解析方式，采集时自动套用，遵循 robots.txt 与访问限制")
        self.btn_new = primary_button("新建规则", "plus")
        self.btn_new.clicked.connect(self.new_rule)
        self.btn_refresh = ghost_button("刷新", "refresh")
        self.btn_refresh.clicked.connect(self.reload)
        header.add_action(self.btn_refresh)
        header.add_action(self.btn_new)
        root.addWidget(header)

        card = Card("已保存规则", "双击一行可编辑；规则仅影响解析方式，不绕过网站访问限制")
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["名称", "域名", "JS 渲染", "深度", "翻页", "使用次数", "更新时间"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hv = self.table.horizontalHeader()
        hv.resizeSection(0, 210)
        hv.resizeSection(1, 210)
        hv.resizeSection(2, 90)
        hv.resizeSection(3, 70)
        hv.resizeSection(4, 70)
        hv.resizeSection(5, 90)
        hv.setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(lambda r, c: self.edit_rule())
        card.body.addWidget(self.table)

        ops = QHBoxLayout()
        ops.setSpacing(8)
        self.btn_edit = ghost_button("编辑", "sheet")
        self.btn_edit.clicked.connect(self.edit_rule)
        self.btn_test = ghost_button("测试规则", "browser")
        self.btn_test.clicked.connect(self.test_rule)
        self.btn_del = danger_button("删除", "trash")
        self.btn_del.clicked.connect(self.delete_rule)
        ops.addWidget(self.btn_edit)
        ops.addWidget(self.btn_test)
        ops.addWidget(self.btn_del)
        ops.addStretch(1)
        card.body.addLayout(ops)
        root.addWidget(card, 1)

        self.hint = QLabel("提示：未匹配到规则时，采集器会自动分析网页结构并选择解析方式")
        self.hint.setObjectName("Dim")
        root.addWidget(self.hint)
        self.reload()

    def reload(self) -> None:
        self._rules = db.list_rules()
        self.table.setRowCount(len(self._rules))
        for r, rule in enumerate(self._rules):
            cfg = rule.get("config") or {}
            self.table.setItem(r, 0, QTableWidgetItem(rule["name"]))
            self.table.setItem(r, 1, QTableWidgetItem(rule.get("domain") or "（全部）"))
            self.table.setItem(r, 2, QTableWidgetItem("是" if cfg.get("render_js") else "否"))
            self.table.setItem(r, 3, QTableWidgetItem(str(cfg.get("depth", 0))))
            self.table.setItem(r, 4, QTableWidgetItem("是" if cfg.get("pagination", True) else "否"))
            self.table.setItem(r, 5, QTableWidgetItem(str(rule.get("hits") or 0)))
            self.table.setItem(r, 6, QTableWidgetItem(rule.get("updated_at") or ""))
            self.table.setRowHeight(r, 40)

    def _current(self) -> Dict[str, Any] | None:
        r = self.table.currentRow()
        return self._rules[r] if 0 <= r < len(self._rules) else None

    def new_rule(self) -> None:
        dialog = RuleDialog(self.config, None, self)
        if dialog.exec() == QDialog.Accepted:
            name = dialog.name.text().strip()
            if not name:
                toast(self, "请填写规则名称", "warn")
                return
            db.add_rule(name, dialog.domain.text().strip(), dialog.config_dict())
            self.reload()
            toast(self, "规则已创建", "success")

    def edit_rule(self) -> None:
        rule = self._current()
        if not rule:
            toast(self, "请先选择一条规则", "warn")
            return
        dialog = RuleDialog(self.config, rule, self)
        if dialog.exec() == QDialog.Accepted:
            name = dialog.name.text().strip()
            if not name:
                toast(self, "请填写规则名称", "warn")
                return
            db.update_rule(rule["id"], name=name, domain=dialog.domain.text().strip(),
                           config=dialog.config_dict())
            self.reload()
            toast(self, "规则已更新", "success")

    def delete_rule(self) -> None:
        rule = self._current()
        if not rule:
            toast(self, "请先选择一条规则", "warn")
            return
        if QMessageBox.question(self, "删除规则", f"确定删除规则「{rule['name']}」吗？") == QMessageBox.Yes:
            db.delete_rule(rule["id"])
            self.reload()
            toast(self, "规则已删除", "info")

    def test_rule(self) -> None:
        rule = self._current()
        if not rule:
            toast(self, "请先选择一条规则", "warn")
            return
        from PySide6.QtWidgets import QInputDialog
        url, ok = QInputDialog.getText(self, "测试规则", "输入要测试的页面地址：",
                                       text=f"https://{rule.get('domain') or ''}")
        if not ok or not url.strip():
            return
        if self._tester and self._tester.isRunning():
            toast(self, "正在测试，请稍候", "warn")
            return
        self.btn_test.setEnabled(False)
        self.hint.setText(f"正在抓取 {url} …（JS 渲染规则可能需要数秒）")
        self._tester = TestWorker(self.config, url.strip(), dict(rule.get("config") or {}))
        self._tester.done.connect(self.on_test_done)
        self._tester.start()

    def on_test_done(self, result: Dict[str, Any]) -> None:
        self.btn_test.setEnabled(True)
        if not result.get("ok"):
            self.hint.setText("测试失败：" + result.get("error", ""))
            toast(self, "规则测试失败，请检查地址或网络", "error")
            return
        self.hint.setText(
            f"测试成功：HTTP {result.get('length')} 字节，静态图片 {result.get('images')} 张，"
            f"脚本 {result.get('scripts')} 个，动态页面：{'是' if result.get('dynamic') else '否'}，"
            f"检测到下一页：{'是' if result.get('has_next') else '否'}，无限滚动：{'是' if result.get('infinite') else '否'}"
        )
        toast(self, "规则测试成功", "success")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()
