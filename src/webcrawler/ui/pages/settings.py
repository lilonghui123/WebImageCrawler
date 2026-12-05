"""爬虫设置页：网络、并发、筛选、界面等全部参数。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ... import APP_VERSION
from ...config import DEFAULTS, LOG_DIR, Config, app_root, data_dir, default_download_dir
from ...db import db
from ...services.task_manager import TaskManager
from ...services.updater import check_update as fetch_update
from ..theme import COLORS
from ..utils import open_path
from ..widgets import Card, PageHeader, danger_button, ghost_button, primary_button, toast
from .base import ScrollPage

FORMATS = [("JPG", "jpg"), ("PNG", "png"), ("WEBP", "webp"), ("GIF", "gif"), ("BMP", "bmp"), ("SVG", "svg")]


class SettingsPage(ScrollPage):
    settings_saved = Signal()

    def __init__(self, config: Config, manager: TaskManager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config
        self.manager = manager

        header = PageHeader("系统设置", "所有设置即时生效，将应用于之后创建的任务")
        self.btn_reset = danger_button("恢复默认", "refresh")
        self.btn_reset.clicked.connect(self.reset_defaults)
        self.btn_save = primary_button("保存设置", "check")
        self.btn_save.clicked.connect(self.save)
        header.add_action(self.btn_reset)
        header.add_action(self.btn_save)
        self.add(header)

        # ---------- 外观 ----------
        look = Card("外观", "界面主题，可跟随 Windows 深色 / 浅色模式自动切换")
        look_row = QHBoxLayout()
        look_row.setSpacing(12)
        look_row.addWidget(QLabel("主题模式"))
        self.theme_combo = QComboBox()
        for text, key in [("跟随系统", "system"), ("深色", "dark"), ("浅色", "light")]:
            self.theme_combo.addItem(text, key)
        idx_theme = self.theme_combo.findData(self.config.get("theme") or "system")
        self.theme_combo.setCurrentIndex(max(idx_theme, 0))
        self.theme_combo.setFixedWidth(160)
        look_row.addWidget(self.theme_combo)
        look_hint = QLabel("选择「跟随系统」后，切换 Windows 主题会立即同步")
        look_hint.setObjectName("Dim")
        look_row.addWidget(look_hint, 1)
        look.body.addLayout(look_row)
        self.add(look)

        # ---------- 下载 ----------
        dl = Card("下载与保存", "图片保存位置与文件组织方式")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.addWidget(QLabel("默认保存目录"), 0, 0)
        self.dir_edit = QLineEdit(str(self.config.get("download_dir")))
        grid.addWidget(self.dir_edit, 0, 1, 1, 3)
        btn_browse = ghost_button("浏览", "folder")
        btn_browse.clicked.connect(self.browse_dir)
        grid.addWidget(btn_browse, 0, 4)

        grid.addWidget(QLabel("分类方式"), 1, 0)
        self.classify_combo = QComboBox()
        for text, key in [("按图片格式", "format"), ("按站点域名", "site"), ("按日期", "date"), ("不分类", "none")]:
            self.classify_combo.addItem(text, key)
        idx = self.classify_combo.findData(self.config.get("classify_mode"))
        self.classify_combo.setCurrentIndex(max(idx, 0))
        grid.addWidget(self.classify_combo, 1, 1)

        grid.addWidget(QLabel("最大并发下载"), 1, 2)
        self.conc_spin = QSpinBox()
        self.conc_spin.setRange(1, 32)
        self.conc_spin.setValue(int(self.config.get("max_concurrent") or 8))
        self.conc_spin.setToolTip("同时下载的图片数量，建议 8-16")
        grid.addWidget(self.conc_spin, 1, 3)

        grid.addWidget(QLabel("请求超时"), 2, 0)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(3, 180)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setValue(int(self.config.get("timeout") or 15))
        grid.addWidget(self.timeout_spin, 2, 1)

        grid.addWidget(QLabel("失败重试次数"), 2, 2)
        self.retry_spin = QSpinBox()
        self.retry_spin.setRange(0, 10)
        self.retry_spin.setValue(int(self.config.get("retries") or 3))
        grid.addWidget(self.retry_spin, 2, 3)

        grid.addWidget(QLabel("请求间隔"), 3, 0)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.0, 30.0)
        self.delay_spin.setSingleStep(0.1)
        self.delay_spin.setSuffix(" 秒")
        self.delay_spin.setValue(float(self.config.get("delay") or 0))
        grid.addWidget(self.delay_spin, 3, 1)

        grid.addWidget(QLabel("频率限制"), 3, 2)
        self.rate_spin = QSpinBox()
        self.rate_spin.setRange(0, 100)
        self.rate_spin.setSuffix(" 次/秒")
        self.rate_spin.setToolTip("0 表示不限制；建议 2-5 次/秒，避免给目标站点造成压力")
        self.rate_spin.setValue(int(self.config.get("rate_limit") or 0))
        grid.addWidget(self.rate_spin, 3, 3)

        grid.addWidget(QLabel("单任务页面上限"), 4, 0)
        self.max_pages_spin = QSpinBox()
        self.max_pages_spin.setRange(1, 500)
        self.max_pages_spin.setValue(int(self.config.get("max_pages") or 30))
        grid.addWidget(self.max_pages_spin, 4, 1)

        grid.addWidget(QLabel("自动翻页上限"), 4, 2)
        self.pagination_spin = QSpinBox()
        self.pagination_spin.setRange(1, 100)
        self.pagination_spin.setValue(int(self.config.get("max_pages_pagination") or 10))
        grid.addWidget(self.pagination_spin, 4, 3)

        self.chk_rename = QCheckBox("自动重命名重名文件")
        self.chk_rename.setChecked(bool(self.config.get("auto_rename", True)))
        grid.addWidget(self.chk_rename, 5, 1, 1, 3)
        dl.body.addLayout(grid)
        self.add(dl)

        # ---------- 下载性能 ----------
        perf = Card("下载性能", "线程、限速、完整性与感知去重")
        pgrid = QGridLayout()
        pgrid.setHorizontalSpacing(12)
        pgrid.setVerticalSpacing(10)
        pgrid.addWidget(QLabel("限速"), 0, 0)
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 102400)
        self.speed_spin.setSuffix(" KB/s")
        self.speed_spin.setSpecialValueText("不限速")
        self.speed_spin.setValue(int(self.config.get("speed_limit") or 0))
        pgrid.addWidget(self.speed_spin, 0, 1)
        pgrid.addWidget(QLabel("并行任务上限"), 0, 2)
        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(1, 8)
        self.parallel_spin.setValue(int(self.config.get("max_parallel_tasks") or 2))
        self.parallel_spin.setToolTip("超出上限的任务会自动排队，完成一个后自动开始下一个")
        pgrid.addWidget(self.parallel_spin, 0, 3)
        pgrid.addWidget(QLabel("相似阈值"), 1, 0)
        self.sim_spin = QSpinBox()
        self.sim_spin.setRange(0, 20)
        self.sim_spin.setValue(int(self.config.get("similar_threshold") or 6))
        self.sim_spin.setToolTip("汉明距离越小越严格，6 适合大多数图片")
        pgrid.addWidget(self.sim_spin, 1, 1)
        self.chk_integrity = QCheckBox("下载后校验图片完整性（识别截断/损坏文件）")
        self.chk_integrity.setChecked(bool(self.config.get("verify_integrity", True)))
        self.chk_perceptual = QCheckBox("下载时感知去重（相似图片只保留一张）")
        self.chk_perceptual.setChecked(bool(self.config.get("perceptual_dedupe")))
        self.chk_ads = QCheckBox("过滤广告 / 横幅 / 极小装饰图")
        self.chk_ads.setChecked(bool(self.config.get("exclude_ads", True)))
        self.chk_hd = QCheckBox("仅下载高清图片（原图 ≥1920×1080）")
        self.chk_hd.setChecked(bool(self.config.get("hd_only")))
        pgrid.addWidget(self.chk_integrity, 2, 1, 1, 3)
        pgrid.addWidget(self.chk_perceptual, 3, 1, 1, 3)
        pgrid.addWidget(self.chk_ads, 4, 1, 1, 3)
        pgrid.addWidget(self.chk_hd, 5, 1, 1, 3)
        perf.body.addLayout(pgrid)
        self.add(perf)

        # ---------- AI 识别 ----------
        ai = Card("AI 图片识别", "OpenAI 兼容接口；不可用时自动使用本地规则，不会中断任务")
        agrid = QGridLayout()
        agrid.setHorizontalSpacing(12)
        agrid.setVerticalSpacing(10)
        self.chk_ai = QCheckBox("启用远程 AI 识别")
        self.chk_ai.setChecked(bool(self.config.get("ai_enabled")))
        agrid.addWidget(self.chk_ai, 0, 1, 1, 3)
        agrid.addWidget(QLabel("接口地址"), 1, 0)
        self.ai_base = QLineEdit(str(self.config.get("ai_api_base") or ""))
        self.ai_base.setPlaceholderText("https://api.openai.com/v1（兼容 /chat/completions）")
        agrid.addWidget(self.ai_base, 1, 1, 1, 3)
        agrid.addWidget(QLabel("API Key"), 2, 0)
        self.ai_key = QLineEdit(str(self.config.get("ai_api_key") or ""))
        self.ai_key.setEchoMode(QLineEdit.Password)
        self.ai_key.setPlaceholderText("sk-…（仅保存在本机配置文件）")
        agrid.addWidget(self.ai_key, 2, 1, 1, 3)
        agrid.addWidget(QLabel("视觉模型"), 3, 0)
        self.ai_model = QLineEdit(str(self.config.get("ai_model") or "gpt-4o-mini"))
        agrid.addWidget(self.ai_model, 3, 1)
        agrid.addWidget(QLabel("超时"), 3, 2)
        self.ai_timeout = QSpinBox()
        self.ai_timeout.setRange(5, 180)
        self.ai_timeout.setSuffix(" 秒")
        self.ai_timeout.setValue(int(self.config.get("ai_timeout") or 25))
        agrid.addWidget(self.ai_timeout, 3, 3)
        self.chk_ai_auto = QCheckBox("下载完成后自动识别新图片")
        self.chk_ai_auto.setChecked(bool(self.config.get("ai_auto")))
        agrid.addWidget(self.chk_ai_auto, 4, 1, 1, 3)
        hint = QLabel("提示：启用后图片会以 Base64 发送到您填写的接口；请确认符合该服务的隐私与使用条款")
        hint.setObjectName("Dim")
        agrid.addWidget(hint, 5, 1, 1, 3)
        ai.body.addLayout(agrid)
        self.add(ai)

        # ---------- 网络 ----------
        net = Card("网络与访问", "遵循目标站点的访问规则")
        ua_row = QHBoxLayout()
        ua_row.addWidget(QLabel("User-Agent"))
        self.ua_edit = QLineEdit(str(self.config.get("user_agent")))
        ua_row.addWidget(self.ua_edit, 1)
        btn_ua = ghost_button("恢复默认", "refresh")
        btn_ua.clicked.connect(lambda: self.ua_edit.setText(DEFAULTS["user_agent"]))
        ua_row.addWidget(btn_ua)
        net.body.addLayout(ua_row)

        net_grid = QGridLayout()
        net_grid.setHorizontalSpacing(12)
        net_grid.setVerticalSpacing(10)
        net_grid.addWidget(QLabel("代理服务器"), 0, 0)
        self.proxy_edit = QLineEdit(str(self.config.get("proxy") or ""))
        self.proxy_edit.setPlaceholderText("http://127.0.0.1:7890 或 socks5://127.0.0.1:1080（留空不使用）")
        net_grid.addWidget(self.proxy_edit, 0, 1, 1, 3)

        net_grid.addWidget(QLabel("Cookie"), 1, 0, Qt.AlignTop)
        self.cookie_edit = QPlainTextEdit(str(self.config.get("cookie") or ""))
        self.cookie_edit.setPlaceholderText("可粘贴浏览器 Cookie 以访问需要登录的公开页面；请勿分享账号凭证")
        self.cookie_edit.setFixedHeight(64)
        net_grid.addWidget(self.cookie_edit, 1, 1, 1, 3)

        self.chk_robots = QCheckBox("遵循 robots.txt 规则")
        self.chk_robots.setChecked(bool(self.config.get("robots", True)))
        self.chk_js = QCheckBox("启用 Playwright 动态渲染（需已安装）")
        self.chk_js.setChecked(bool(self.config.get("render_js", False)))
        self.js_hint = QLabel(self._playwright_status())
        self.js_hint.setObjectName("Dim")
        net_grid.addWidget(self.chk_robots, 2, 1)
        net_grid.addWidget(self.chk_js, 2, 2, 1, 2)
        net_grid.addWidget(self.js_hint, 3, 1, 1, 3)
        net.body.addLayout(net_grid)
        self.add(net)

        # ---------- 筛选 ----------
        filt = Card("默认筛选规则", "在采集阶段过滤掉不需要的图片")
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(10)
        enabled = set(self.config.get("formats") or [])
        self.fmt_boxes: Dict[str, QCheckBox] = {}
        for text, key in FORMATS:
            cb = QCheckBox(text)
            cb.setChecked(key in enabled or (key == "jpg" and "jpeg" in enabled))
            self.fmt_boxes[key] = cb
            fmt_row.addWidget(cb)
        fmt_row.addStretch(1)
        filt.body.addLayout(fmt_row)

        fgrid = QGridLayout()
        fgrid.setHorizontalSpacing(12)
        fgrid.addWidget(QLabel("最小宽度"), 0, 0)
        self.min_w = QSpinBox()
        self.min_w.setRange(0, 10000)
        self.min_w.setSuffix(" px")
        self.min_w.setValue(int(self.config.get("min_width") or 0))
        fgrid.addWidget(self.min_w, 0, 1)
        fgrid.addWidget(QLabel("最小高度"), 0, 2)
        self.min_h = QSpinBox()
        self.min_h.setRange(0, 10000)
        self.min_h.setSuffix(" px")
        self.min_h.setValue(int(self.config.get("min_height") or 0))
        fgrid.addWidget(self.min_h, 0, 3)
        fgrid.addWidget(QLabel("最小文件大小"), 1, 0)
        self.min_kb = QSpinBox()
        self.min_kb.setRange(0, 102400)
        self.min_kb.setSuffix(" KB")
        self.min_kb.setValue(int(self.config.get("min_size_kb") or 0))
        fgrid.addWidget(self.min_kb, 1, 1)
        self.chk_dup = QCheckBox("过滤重复图片（按内容哈希）")
        self.chk_dup.setChecked(bool(self.config.get("filter_duplicate", True)))
        fgrid.addWidget(self.chk_dup, 2, 1, 1, 3)
        filt.body.addLayout(fgrid)
        self.add(filt)

        # ---------- 维护 ----------
        maintain = Card("数据维护", "数据库备份、运行日志与版本更新")
        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        btn_backup = ghost_button("备份数据库", "sheet")
        btn_backup.clicked.connect(self.backup_db)
        btn_logs = ghost_button("打开日志目录", "folder")
        btn_logs.clicked.connect(lambda: open_path(LOG_DIR))
        self.btn_update = ghost_button("检查更新", "refresh")
        self.btn_update.clicked.connect(self.check_update)
        mrow.addWidget(btn_backup)
        mrow.addWidget(btn_logs)
        mrow.addWidget(self.btn_update)
        mrow.addStretch(1)
        maintain.body.addLayout(mrow)
        self.update_label = QLabel(f"当前版本 V{APP_VERSION} · 更新仓库 {self.config.get('update_repo') or '未配置'}")
        self.update_label.setObjectName("Dim")
        maintain.body.addWidget(self.update_label)
        self.add(maintain)

        # ---------- 关于配置 ----------
        info = Card("配置文件", "修改会立即写入本地配置文件")
        row = QHBoxLayout()
        self.path_label = QLabel(f"配置目录：{data_dir()}")
        self.path_label.setObjectName("Dim")
        row.addWidget(self.path_label, 1)
        btn_open = ghost_button("打开配置目录", "folder")
        btn_open.clicked.connect(lambda: open_path(data_dir()))
        row.addWidget(btn_open)
        info.body.addLayout(row)
        self.add(info)
        self.layout.addStretch(1)

    # ---------- 辅助 ----------
    @staticmethod
    def _playwright_status() -> str:
        try:
            import playwright  # noqa: F401

            return "Playwright 已安装；如未下载浏览器内核，请执行 playwright install chromium"
        except Exception:
            return "未检测到 Playwright；如需渲染动态网页，请执行 pip install playwright 与 playwright install chromium"

    def browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择默认保存目录", self.dir_edit.text())
        if folder:
            self.dir_edit.setText(folder)

    # ---------- 维护 ----------
    def backup_db(self) -> None:
        default = str(Path(data_dir()) / f"crawler_backup_{__import__('time').strftime('%Y%m%d_%H%M%S')}.db")
        path, _ = QFileDialog.getSaveFileName(self, "备份数据库", default, "SQLite 数据库 (*.db)")
        if not path:
            return
        try:
            db.backup_to(Path(path))
            try:
                import shutil

                shutil.copy2(self.config.path, Path(path).with_name(Path(path).stem + "_config.json"))
            except Exception:
                pass
            toast(self, f"数据库与配置已备份到 {Path(path).parent}", "success")
        except Exception as exc:
            toast(self, f"备份失败：{exc}", "error")

    def check_update(self) -> None:
        self.btn_update.setEnabled(False)
        self.update_label.setText("正在检查更新…")
        try:
            result = fetch_update(str(self.config.get("update_repo") or ""), APP_VERSION)
        finally:
            self.btn_update.setEnabled(True)
        if not result.get("ok"):
            self.update_label.setText(f"检查失败：{result.get('error') or '未知错误'}")
            toast(self, "检查更新失败，请检查网络", "warn")
            return
        if result.get("has_update"):
            self.update_label.setText(
                f"发现新版本 V{result['latest']}（当前 V{APP_VERSION}）：{result['url']}"
            )
            box = QMessageBox(self)
            box.setWindowTitle("发现新版本")
            box.setText(f"最新版本 V{result['latest']}，当前版本 V{APP_VERSION}")
            box.setInformativeText((result.get("notes") or "")[:800])
            box.setStandardButtons(QMessageBox.Ok)
            box.exec()
        else:
            self.update_label.setText(f"已是最新版本 V{APP_VERSION}")
            toast(self, "当前已是最新版本", "success")

    def collect(self) -> Dict[str, Any]:
        formats = [k for k, cb in self.fmt_boxes.items() if cb.isChecked()]
        if "jpg" in formats:
            formats.append("jpeg")
        return {
            "download_dir": self.dir_edit.text().strip() or default_download_dir(),
            "classify_mode": self.classify_combo.currentData(),
            "max_concurrent": self.conc_spin.value(),
            "timeout": self.timeout_spin.value(),
            "retries": self.retry_spin.value(),
            "delay": round(self.delay_spin.value(), 2),
            "rate_limit": self.rate_spin.value(),
            "max_pages": self.max_pages_spin.value(),
            "max_pages_pagination": self.pagination_spin.value(),
            "auto_rename": self.chk_rename.isChecked(),
            "theme": self.theme_combo.currentData(),
            "user_agent": self.ua_edit.text().strip() or DEFAULTS["user_agent"],
            "proxy": self.proxy_edit.text().strip(),
            "cookie": self.cookie_edit.toPlainText().strip(),
            "robots": self.chk_robots.isChecked(),
            "render_js": self.chk_js.isChecked(),
            "formats": formats,
            "min_width": self.min_w.value(),
            "min_height": self.min_h.value(),
            "min_size_kb": self.min_kb.value(),
            "filter_duplicate": self.chk_dup.isChecked(),
            "speed_limit": self.speed_spin.value(),
            "max_parallel_tasks": self.parallel_spin.value(),
            "similar_threshold": self.sim_spin.value(),
            "verify_integrity": self.chk_integrity.isChecked(),
            "perceptual_dedupe": self.chk_perceptual.isChecked(),
            "exclude_ads": self.chk_ads.isChecked(),
            "hd_only": self.chk_hd.isChecked(),
            "ai_enabled": self.chk_ai.isChecked(),
            "ai_api_base": self.ai_base.text().strip(),
            "ai_api_key": self.ai_key.text().strip(),
            "ai_model": self.ai_model.text().strip() or "gpt-4o-mini",
            "ai_timeout": self.ai_timeout.value(),
            "ai_auto": self.chk_ai_auto.isChecked(),
        }

    def save(self) -> None:
        data = self.collect()
        proxy = data["proxy"]
        if proxy and "://" not in proxy:
            toast(self, "代理地址需包含协议，例如 http://127.0.0.1:7890", "warn")
            return
        if not data["formats"]:
            toast(self, "请至少保留一种图片格式", "warn")
            return
        try:
            Path(data["download_dir"]).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            toast(self, f"保存目录不可用：{exc}", "error")
            return
        self.config.update(data)
        self.settings_saved.emit()
        toast(self, "设置已保存", "success")

    def reset_defaults(self) -> None:
        self.theme_combo.setCurrentIndex(max(self.theme_combo.findData(DEFAULTS.get("theme", "system")), 0))
        self.dir_edit.setText(DEFAULTS["download_dir"])
        self.classify_combo.setCurrentIndex(self.classify_combo.findData(DEFAULTS["classify_mode"]))
        self.conc_spin.setValue(DEFAULTS["max_concurrent"])
        self.timeout_spin.setValue(DEFAULTS["timeout"])
        self.retry_spin.setValue(DEFAULTS["retries"])
        self.delay_spin.setValue(DEFAULTS["delay"])
        self.rate_spin.setValue(DEFAULTS["rate_limit"])
        self.max_pages_spin.setValue(DEFAULTS["max_pages"])
        self.pagination_spin.setValue(DEFAULTS["max_pages_pagination"])
        self.ua_edit.setText(DEFAULTS["user_agent"])
        self.proxy_edit.clear()
        self.cookie_edit.clear()
        self.chk_robots.setChecked(True)
        self.chk_js.setChecked(False)
        self.chk_dup.setChecked(True)
        self.speed_spin.setValue(0)
        self.parallel_spin.setValue(DEFAULTS["max_parallel_tasks"])
        self.sim_spin.setValue(DEFAULTS["similar_threshold"])
        self.chk_integrity.setChecked(True)
        self.chk_perceptual.setChecked(False)
        self.chk_ads.setChecked(True)
        self.chk_hd.setChecked(False)
        self.chk_ai.setChecked(False)
        self.chk_ai_auto.setChecked(False)
        self.ai_base.clear()
        self.ai_key.clear()
        self.ai_model.setText(DEFAULTS["ai_model"])
        self.ai_timeout.setValue(DEFAULTS["ai_timeout"])
        self.min_w.setValue(0)
        self.min_h.setValue(0)
        self.min_kb.setValue(0)
        for key, cb in self.fmt_boxes.items():
            cb.setChecked(True)
        toast(self, "已恢复默认值，点击保存后生效", "info")
