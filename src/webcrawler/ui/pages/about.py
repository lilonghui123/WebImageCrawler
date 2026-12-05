"""关于软件页。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ... import APP_BUILD, APP_NAME, APP_NAME_EN, APP_VERSION
from ...config import DB_PATH, app_root, data_dir
from .. import icons
from ..theme import COLORS
from ..utils import open_path
from ..widgets import Card, PageHeader, ghost_button
from .base import ScrollPage


class AboutPage(ScrollPage):
    def __init__(self, config, manager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config

        header = PageHeader("关于软件", "专业网页图片采集与下载管理工具")
        self.add(header)

        hero = Card()
        row = QHBoxLayout()
        row.setSpacing(18)
        logo = QLabel()
        logo.setPixmap(icons.app_logo(84))
        logo.setFixedSize(84, 84)
        row.addWidget(logo)
        box = QVBoxLayout()
        box.setSpacing(4)
        name = QLabel(APP_NAME)
        name.setStyleSheet("font-size:24px; font-weight:700;")
        box.addWidget(name)
        sub = QLabel(f"{APP_NAME_EN}   ·   版本 V{APP_VERSION}   ·   构建 {APP_BUILD}")
        sub.setObjectName("Muted")
        box.addWidget(sub)
        desc = QLabel("V2.0 专业增强版：Playwright 动态渲染、AI 图片识别、感知去重、多线程限速下载、"
                      "自动化工作流与统计中心，数据从 V1 无缝升级。")
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        box.addWidget(desc)
        row.addLayout(box, 1)
        hero.body.addLayout(row)
        self.add(hero)

        feat = Card("功能一览")
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(10)
        items = [
            ("globe", "智能采集", "静态/动态网页、Playwright 渲染、懒加载、无限滚动、分页与多层链接"),
            ("spark", "AI 图片识别", "自动分类、关键词与描述；接口不可用时回退本地规则，断网也能分类"),
            ("magnet", "相似去重", "感知哈希比对，保留最高清的一张，支持阈值调整"),
            ("download", "专业下载", "多线程、限速、断点续传、完整性校验、任务队列与失败重试"),
            ("grid", "图片资源库", "分类/收藏/标签筛选，批量转格式、压缩、重命名与导出"),
            ("clock", "自动化工作流", "采集→筛选→去重→识别→下载→归档，支持定时执行"),
            ("shield", "网络与合规", "HTTP/SOCKS5 代理、UA/Cookie、频率限制；遵循 robots.txt"),
            ("folder", "数据与统计", "SQLite 数据库、每日统计、数据库备份与 V1 数据迁移"),
        ]
        for i, (ic, title, desc) in enumerate(items):
            cell = QWidget()
            lay = QHBoxLayout(cell)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            icon_label = QLabel()
            icon_label.setPixmap(icons.icon(ic, COLORS["accent"], 20).pixmap(QSize(20, 20)))
            icon_label.setFixedSize(34, 34)
            icon_label.setAlignment(Qt.AlignCenter)
            icon_label.setStyleSheet(f"background:{COLORS['card_soft']}; border-radius:9px;")
            lay.addWidget(icon_label)
            text = QVBoxLayout()
            text.setSpacing(2)
            t = QLabel(title)
            t.setStyleSheet("font-weight:600;")
            text.addWidget(t)
            d = QLabel(desc)
            d.setObjectName("Dim")
            d.setWordWrap(True)
            text.addWidget(d)
            lay.addLayout(text, 1)
            grid.addWidget(cell, i // 2, i % 2)
        feat.body.addLayout(grid)
        self.add(feat)

        tech = Card("技术栈与运行环境")
        tech_grid = QGridLayout()
        tech_grid.setHorizontalSpacing(18)
        tech_grid.setVerticalSpacing(8)
        rows = [
            ("界面框架", "PySide6（Qt 6）"),
            ("网络请求", "requests + urllib3"),
            ("网页解析", "BeautifulSoup4 + lxml"),
            ("图片处理", "Pillow"),
            ("任务数据库", "SQLite（WAL）"),
            ("并发模型", "QThread + ThreadPoolExecutor"),
            ("动态渲染", "Playwright（可选安装）"),
            ("打包方式", "PyInstaller"),
        ]
        for i, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setObjectName("Muted")
            vl = QLabel(v)
            tech_grid.addWidget(kl, i // 2, (i % 2) * 2)
            tech_grid.addWidget(vl, i // 2, (i % 2) * 2 + 1)
        tech.body.addLayout(tech_grid)
        self.add(tech)

        paths = Card("本地数据位置")
        box2 = QVBoxLayout()
        box2.setSpacing(4)
        for text in (f"配置文件：{data_dir() / 'config.json'}", f"任务数据库：{DB_PATH}", f"程序目录：{app_root()}"):
            lb = QLabel(text)
            lb.setObjectName("Dim")
            lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
            box2.addWidget(lb)
        paths.body.addLayout(box2)
        btn = ghost_button("打开数据目录", "folder")
        btn.clicked.connect(lambda: open_path(data_dir()))
        paths.add_header_widget(btn)
        self.add(paths)

        notice = Card("使用声明")
        text = QLabel(
            "本软件仅用于采集您有权访问和使用的公开图片资源。请遵守目标网站的服务条款、robots.txt、"
            "版权声明与当地法律法规，不得用于绕过登录、验证码、付费墙或任何反爬安全措施。"
            "软件不内置任何网站规则，采集结果的使用责任由使用者自行承担。"
        )
        text.setWordWrap(True)
        text.setObjectName("Muted")
        notice.body.addWidget(text)
        self.add(notice)

        footer = QLabel(f"{APP_NAME} V{APP_VERSION}  ·  保留所有权利")
        footer.setAlignment(Qt.AlignCenter)
        footer.setObjectName("Dim")
        self.add(footer)
        self.layout.addStretch(1)
