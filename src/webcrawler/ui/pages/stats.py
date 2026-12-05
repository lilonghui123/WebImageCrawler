"""V3 数据统计：真实数据库聚合、30 日采集/下载趋势、成功率、格式与分类分布、来源站点。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ...config import Config
from ...db import db
from ..charts import DonutChart, TrendChart
from ..theme import COLORS
from ..utils import human_size
from ..widgets import Card, PageHeader, StatCard, ghost_button, toast
from .base import ScrollPage


class StatsPage(ScrollPage):
    def __init__(self, config: Config, manager, parent=None) -> None:
        super().__init__(parent=parent)
        self.config = config
        self.manager = manager
        header = PageHeader("数据统计", "所有指标来自本地 SQLite 的真实任务与图片记录")
        btn = ghost_button("刷新", "refresh")
        btn.clicked.connect(self.reload)
        header.add_action(btn)
        self.add(header)

        grid = QGridLayout()
        grid.setSpacing(12)
        self.c_sites = StatCard("采集网站", "0", "globe", COLORS["accent"])
        self.c_pages = StatCard("采集网页", "0", "globe", COLORS["accent"])
        self.c_found = StatCard("发现图片", "0", "image", COLORS["cyan"])
        self.c_hd = StatCard("高清图片", "0", "spark", COLORS["cyan"])
        self.c_done = StatCard("已下载", "0", "download", COLORS["success"])
        self.c_dup = StatCard("重复图片", "0", "sheet", COLORS["danger"])
        self.c_rate = StatCard("下载成功率", "0", "check", COLORS["success"], "%")
        self.c_size = StatCard("图片总体积", "0", "folder", COLORS["purple"], "MB")
        cards = [self.c_sites, self.c_pages, self.c_found, self.c_hd, self.c_done, self.c_dup, self.c_rate, self.c_size]
        for i, c in enumerate(cards):
            c.setMinimumHeight(80)
            grid.addWidget(c, i // 4, i % 4)
        self.addLayout(grid)

        trend_box = Card("30 日采集与下载趋势", "发现图片、下载图片与高清图片的每日变化")
        self.trend = TrendChart()
        self.trend.setMinimumHeight(230)
        trend_box.body.addWidget(self.trend)
        self.add(trend_box)

        row = QHBoxLayout()
        row.setSpacing(12)
        fbox = Card("图片格式分布", "按真实文件格式统计")
        self.fmt = DonutChart()
        fbox.body.addWidget(self.fmt)
        row.addWidget(fbox)
        cbox = Card("AI 分类分布", "本地分类器与关键词结果")
        self.cat = DonutChart()
        cbox.body.addWidget(self.cat)
        row.addWidget(cbox)
        self.addLayout(row)

        site_box = Card("来源站点排行", "按域名聚合图片数量与下载完成数")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["域名", "发现图片", "已下载", "下载率"])
        for i in range(4):
            self.table.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(220)
        site_box.body.addWidget(self.table)
        self.add(site_box)

        self.reload()

    def reload(self) -> None:
        t = db.v3_totals() if hasattr(db, "v3_totals") else db.totals()
        self.c_sites.set_value(str(t.get("sites", 0)))
        self.c_pages.set_value(str(t.get("pages", 0)))
        self.c_found.set_value(str(t.get("found", 0)))
        self.c_hd.set_value(str(t.get("hd", 0)))
        self.c_done.set_value(str(t.get("downloaded", 0)))
        self.c_dup.set_value(str(t.get("duplicates", 0)))
        found, done = int(t.get("found") or 0), int(t.get("downloaded") or 0)
        self.c_rate.set_value(f"{(done / found * 100):.1f}" if found else "0")
        size = int(t.get("bytes") or 0)
        self.c_size.set_value(f"{size / 1024 ** 2:.1f}" if size < 1024 ** 3 else f"{size / 1024 ** 3:.2f}")

        days = db.daily_stats(30)
        by_day = {d["day"]: d for d in days}
        labels, found_s, done_s, hd_s = [], [], [], []
        for i in range(29, -1, -1):
            day = time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400))
            item = by_day.get(day, {})
            labels.append(day[5:])
            found_s.append(int(item.get("found") or 0))
            done_s.append(int(item.get("downloaded") or 0))
            hd_s.append(int(item.get("hd") or 0))
        self.trend.set_data(labels, [
            ("发现", COLORS["cyan"], found_s),
            ("下载", COLORS["success"], done_s),
            ("高清", COLORS["accent"], hd_s),
        ])
        palette = [COLORS["accent"], COLORS["cyan"], COLORS["success"], COLORS["warn"], COLORS["purple"], COLORS["danger"]]
        self.fmt.set_data([
            (str(r["fmt"]).upper() or "未知", float(r["c"]), palette[i % len(palette)])
            for i, r in enumerate(db.format_counts()[:6])
        ])
        self.cat.set_data([
            (str(r.get("cat") or "未分类"), float(r["c"]), palette[i % len(palette)])
            for i, r in enumerate(db.category_counts()[:6])
        ])
        try:
            rows = db.site_counts(20)
        except Exception:
            rows = []
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(str(r.get("domain") or "未知")))
            self.table.setItem(i, 1, QTableWidgetItem(str(r.get("c") or 0)))
            self.table.setItem(i, 2, QTableWidgetItem(str(r.get("done") or 0)))
            total = int(r.get("c") or 0)
            done = int(r.get("done") or 0)
            self.table.setItem(i, 3, QTableWidgetItem(f"{done / total * 100:.0f}%" if total else "0%"))
        toast(self, "统计数据已刷新", "success")
