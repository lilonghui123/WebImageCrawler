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
        desc = QLabel("面向 Windows 10 / 11 的桌面级图片采集工具：网页解析、批量并发下载、去重与分类管理一体化。")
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
            ("globe", "网页图片抓取", "img / data-src / srcset / CSS 背景图 / 懒加载 / 自动翻页 / 多级深度"),
            ("download", "批量下载", "并发下载、断点续传、失败重试、实时进度与速度统计"),
            ("image", "图片筛选", "格式、尺寸、分辨率、文件大小、关键词与内容去重"),
            ("folder", "分类管理", "按格式/站点/日期自动归档，批量重命名、移动、导出 ZIP"),
            ("clock", "历史与任务", "任务级暂停/继续/停止，完整历史留痕可重跑"),
            ("shield", "合规采集", "遵循 robots.txt，不绕过登录、验证码与反爬安全措施"),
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
