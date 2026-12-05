"""网络代理页：HTTP / SOCKS5 代理、UA、Cookie、超时与频率限制，提供真实连通性测试。"""
from __future__ import annotations

import time
from typing import Any, Dict
from urllib.parse import unquote, urlparse

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...config import Config
from ...services.network import outbound_ip, proxy_from_fields, test_connection
from ..theme import COLORS
from ..widgets import Card, PageHeader, ghost_button, primary_button, toast
from .base import Page

UA_PRESETS = [
    ("Chrome · Windows", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    ("Edge · Windows", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0"),
    ("Firefox · Windows", "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0"),
    ("Safari · macOS", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                       "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"),
    ("iPhone · Safari", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
                        "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"),
]


class NetWorker(QThread):
    done = Signal(dict)

    def __init__(self, kind: str, settings: Dict[str, Any], url: str = "") -> None:
        super().__init__()
        self.kind = kind
        self.settings = settings
        self.url = url

    def run(self) -> None:
        if self.kind == "ping":
            self.done.emit(test_connection(self.settings, self.url or "https://www.bing.com/"))
        elif self.kind == "ip":
            self.done.emit(outbound_ip(self.settings))
        else:
            self.done.emit(self._speed())

    def _speed(self) -> Dict[str, Any]:
        from ...crawler.fetcher import build_session

        url = self.url or "https://speed.cloudflare.com/__down?bytes=3000000"
        session = build_session(self.settings)
        start = time.monotonic()
        total = 0
        try:
            with session.get(url, timeout=30, stream=True) as resp:
                resp.raise_for_status()
                for chunk in resp.iter_content(65536):
                    if chunk:
                        total += len(chunk)
                        if time.monotonic() - start > 15:
                            break
            elapsed = max(0.001, time.monotonic() - start)
            return {"ok": total > 0, "bytes": total, "seconds": elapsed,
                    "speed": total / elapsed / 1024, "error": ""}
        except Exception as exc:
            return {"ok": False, "bytes": total, "seconds": 0, "speed": 0, "error": str(exc)[:200]}
        finally:
            session.close()


class NetworkPage(Page):
    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._worker: NetWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)

        header = PageHeader("网络监控", "真实请求计数、连接状态、失败事件，并可配置 HTTP / SOCKS5 代理")
        self.btn_save = primary_button("保存网络设置", "check")
        self.btn_save.clicked.connect(self.save)
        header.add_action(self.btn_save)
        root.addWidget(header)

        from ...services.monitor import monitor
        from ..widgets import StatCard

        self.monitor = monitor
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.m_req = StatCard("累计请求", "0", "globe", COLORS["accent"])
        self.m_active = StatCard("活动连接", "0", "refresh", COLORS["cyan"])
        self.m_failed = StatCard("失败请求", "0", "close", COLORS["danger"])
        self.m_speed = StatCard("平均流量", "0", "download", COLORS["success"], "KB/s")
        for c in (self.m_req, self.m_active, self.m_failed, self.m_speed):
            c.setMinimumHeight(74)
            stats.addWidget(c)
        root.addLayout(stats)

        event_box = Card("最近请求事件", "来自采集、渲染与下载连接的真实请求")
        self.events = QTableWidget(0, 4)
        self.events.setHorizontalHeaderLabels(["时间", "类型", "状态", "地址 / 耗时"])
        self.events.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.events.verticalHeader().setVisible(False)
        self.events.setMaximumHeight(140)
        self.events.setEditTriggers(QTableWidget.NoEditTriggers)
        event_box.body.addWidget(self.events)
        root.addWidget(event_box)

        self._mon_timer = QTimer(self)
        self._mon_timer.timeout.connect(self.refresh_monitor)
        self._mon_timer.start(2000)
        self.refresh_monitor()

        body = QHBoxLayout()
        body.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(14)
        proxy_card = Card("代理服务器", "支持 HTTP / HTTPS / SOCKS5；留空表示直连")
        form = QFormLayout()
        form.setSpacing(8)
        self.kind = QComboBox()
        self.kind.addItem("不使用代理（直连）", "none")
        self.kind.addItem("HTTP / HTTPS 代理", "http")
        self.kind.addItem("SOCKS5 代理", "socks5")
        self.kind.currentIndexChanged.connect(self._update_proxy_state)
        form.addRow("代理类型", self.kind)
        self.host = QLineEdit()
        self.host.setPlaceholderText("127.0.0.1")
        form.addRow("主机", self.host)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(7890)
        form.addRow("端口", self.port)
        self.user = QLineEdit()
        self.user.setPlaceholderText("可选用户名")
        form.addRow("用户名", self.user)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("可选密码")
        form.addRow("密码", self.password)
        proxy_card.body.addLayout(form)
        left.addWidget(proxy_card)

        net_card = Card("请求参数")
        form2 = QFormLayout()
        form2.setSpacing(8)
        self.ua_combo = QComboBox()
        self.ua_combo.addItem("自定义", "")
        for name, ua in UA_PRESETS:
            self.ua_combo.addItem(name, ua)
        self.ua_combo.currentIndexChanged.connect(self.apply_ua)
        form2.addRow("User-Agent 预设", self.ua_combo)
        self.ua = QLineEdit()
        form2.addRow("User-Agent", self.ua)
        self.cookie = QPlainTextEdit()
        self.cookie.setFixedHeight(64)
        self.cookie.setPlaceholderText("key=value; key2=value2")
        form2.addRow("Cookie", self.cookie)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 300)
        self.timeout.setSuffix(" 秒")
        form2.addRow("请求超时", self.timeout)
        self.rate = QSpinBox()
        self.rate.setRange(0, 100)
        self.rate.setSuffix(" 请求/秒")
        self.rate.setSpecialValueText("不限制")
        form2.addRow("请求频率", self.rate)
        self.delay = QSpinBox()
        self.delay.setRange(0, 60)
        self.delay.setSuffix(" 秒")
        form2.addRow("请求间隔", self.delay)
        net_card.body.addLayout(form2)
        left.addWidget(net_card)
        left.addStretch(1)
        body.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(14)
        test_card = Card("连通性测试", "测试使用当前页面填写的参数，无需先保存")
        self.test_url = QLineEdit("https://www.bing.com/")
        test_card.body.addWidget(self.test_url)
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.btn_ping = ghost_button("测试连接", "globe")
        self.btn_ping.clicked.connect(self.do_ping)
        self.btn_ip = ghost_button("查询出口 IP", "shield")
        self.btn_ip.clicked.connect(self.do_ip)
        self.btn_speed = ghost_button("测速", "download")
        self.btn_speed.clicked.connect(self.do_speed)
        for b in (self.btn_ping, self.btn_ip, self.btn_speed):
            row1.addWidget(b)
        row1.addStretch(1)
        test_card.body.addLayout(row1)
        self.result = QLabel("尚未测试")
        self.result.setWordWrap(True)
        self.result.setObjectName("Muted")
        test_card.body.addWidget(self.result)
        right.addWidget(test_card)

        tips = Card("使用说明")
        text = QLabel(
            "1. 代理仅用于网页采集与图片下载，不修改系统代理。\n"
            "2. SOCKS5 需要安装 PySocks（安装包已内置）。\n"
            "3. 采集器默认遵守 robots.txt 与网站频率限制，不绕过验证码或登录。\n"
            "4. Cookie 可填写登录后的会话信息，用于访问需要登录的公开页面。\n"
            "5. 修改超时/频率后建议重新测试连接，确认目标站点可访问。"
        )
        text.setWordWrap(True)
        text.setObjectName("Muted")
        tips.body.addWidget(text)
        right.addWidget(tips)
        right.addStretch(1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.load_values()
        self._update_proxy_state()

    def _update_proxy_state(self) -> None:
        enabled = self.kind.currentData() != "none"
        for w in (self.host, self.port, self.user, self.password):
            w.setEnabled(enabled)

    # ---------- 配置 ----------
    def load_values(self) -> None:
        proxy = str(self.config.get("proxy") or "")
        if proxy:
            try:
                parsed = urlparse(proxy if "://" in proxy else f"http://{proxy}")
                scheme = "socks5" if parsed.scheme.startswith("socks") else "http"
                self.kind.setCurrentIndex(1 if scheme == "http" else 2)
                self.host.setText(parsed.hostname or "")
                self.port.setValue(int(parsed.port or (1080 if scheme == "socks5" else 8080)))
                self.user.setText(unquote(parsed.username or ""))
                self.password.setText(unquote(parsed.password or ""))
            except Exception:
                pass
        ua = str(self.config.get("user_agent") or "")
        self.ua.setText(ua)
        idx = next((i for i, (_, val) in enumerate(UA_PRESETS, start=1) if val == ua), 0)
        self.ua_combo.setCurrentIndex(idx)
        self.cookie.setPlainText(str(self.config.get("cookie") or ""))
        self.timeout.setValue(int(self.config.get("timeout") or 15))
        self.rate.setValue(int(self.config.get("rate_limit") or 0))
        self.delay.setValue(int(float(self.config.get("delay") or 0)))

    def apply_ua(self) -> None:
        value = self.ua_combo.currentData()
        if value:
            self.ua.setText(value)

    def collect(self) -> Dict[str, Any]:
        kind = self.kind.currentData()
        proxy = ""
        if kind != "none":
            proxy = proxy_from_fields(kind, self.host.text(), str(self.port.value()),
                                      self.user.text().strip(), self.password.text())
        return {
            "proxy": proxy,
            "user_agent": self.ua.text().strip(),
            "cookie": self.cookie.toPlainText().strip(),
            "timeout": self.timeout.value(),
            "rate_limit": self.rate.value(),
            "delay": self.delay.value(),
        }

    def refresh_monitor(self) -> None:
        snap = self.monitor.snapshot()
        self.m_req.set_value(str(snap.get("requests", 0)))
        self.m_active.set_value(str(snap.get("active", 0)))
        self.m_failed.set_value(str(snap.get("failed", 0)))
        self.m_speed.set_value(f"{float(snap.get('avg_speed') or 0) / 1024:.1f}")
        events = snap.get("events") or []
        self.events.setRowCount(min(8, len(events)))
        for i, ev in enumerate(events[:8]):
            self.events.setItem(i, 0, QTableWidgetItem(str(ev.get("time") or "")))
            self.events.setItem(i, 1, QTableWidgetItem(str(ev.get("kind") or "")))
            self.events.setItem(i, 2, QTableWidgetItem("成功" if ev.get("ok") else "失败"))
            self.events.setItem(i, 3, QTableWidgetItem(f"{ev.get('url')}  ·  {ev.get('ms')} ms"))

    def save(self) -> None:
        values = self.collect()
        if self.kind.currentData() != "none" and not values["proxy"]:
            toast(self, "选择了代理但未填写主机地址", "warn")
            return
        self.config.update(values)
        toast(self, "网络设置已保存并立即生效", "success")

    # ---------- 测试 ----------
    def _run(self, kind: str, url: str = "") -> None:
        if self._worker and self._worker.isRunning():
            toast(self, "已有测试在运行，请稍候", "warn")
            return
        for b in (self.btn_ping, self.btn_ip, self.btn_speed):
            b.setEnabled(False)
        self.result.setText("测试中…")
        self._worker = NetWorker(kind, self.collect(), url)
        self._worker.done.connect(self.on_done)
        self._worker.start()

    def do_ping(self) -> None:
        url = self.test_url.text().strip() or "https://www.bing.com/"
        self._run("ping", url)

    def do_ip(self) -> None:
        self._run("ip")

    def do_speed(self) -> None:
        self._run("speed")

    def on_done(self, result: Dict[str, Any]) -> None:
        for b in (self.btn_ping, self.btn_ip, self.btn_speed):
            b.setEnabled(True)
        if "ip" in result:
            if result.get("ok"):
                self.result.setText(f"当前出口 IP：{result['ip']}")
            else:
                self.result.setText(f"查询失败：{result.get('error')}")
            return
        if "speed" in result:
            if result.get("ok"):
                self.result.setText(
                    f"测速完成：{result['speed']:.0f} KB/s（{result['bytes'] / 1024 / 1024:.2f} MB / "
                    f"{result['seconds']:.1f} 秒）"
                )
            else:
                self.result.setText(f"测速失败：{result.get('error')}")
            return
        if result.get("ok"):
            self.result.setText(
                f"连接成功：HTTP {result['status']} · 耗时 {result['ms']} ms · {result['url']}"
            )
        else:
            self.result.setText(
                f"连接失败：{result.get('error') or '未知错误'}"
                + (f"（HTTP {result['status']}）" if result.get("status") else "")
            )

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.load_values()
        self._update_proxy_state()
