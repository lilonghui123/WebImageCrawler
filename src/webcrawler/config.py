"""全局路径与配置管理。

配置文件保存在用户目录（%APPDATA%\\WebImageCrawler\\config.json），
数据库与日志同目录，下载目录可自定义。
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """程序所在目录（源码运行时为项目根，打包后为 exe 所在目录）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / "WebImageCrawler"
    d.mkdir(parents=True, exist_ok=True)
    return d


CONFIG_PATH = data_dir() / "config.json"
DB_PATH = data_dir() / "crawler.db"
LOG_DIR = data_dir() / "logs"
CACHE_DIR = data_dir() / "cache"


def default_download_dir() -> str:
    for drive in ("D:", "E:", "C:"):
        p = Path(drive + "\\")
        if p.exists():
            return str(p / "网页爬虫图片" / "Downloads")
    return str(Path.home() / "Pictures" / "WebCrawler")


DEFAULTS: Dict[str, Any] = {
    # 下载与保存
    "download_dir": default_download_dir(),
    "classify_mode": "format",          # none / format / site / date
    "auto_rename": True,
    # 网络
    "max_concurrent": 8,
    "timeout": 15,
    "retries": 3,
    "user_agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 WebImageCrawler/1.0"
    ),
    "delay": 0.3,                       # 每次网页请求之间的间隔（秒）
    "rate_limit": 0,                    # 每秒最大请求数，0 表示不限制
    "depth": 0,                         # 网页抓取深度，0 表示仅当前页
    "same_domain": True,
    "robots": True,
    "proxy": "",
    "cookie": "",
    "render_js": False,                 # 动态渲染（需 Playwright）
    "render_wait": 1200,                # 渲染后额外等待（毫秒）
    "lazy_scroll": 6,                   # 懒加载滚动次数
    "infinite_scroll": False,           # 无限滚动页面持续滚动
    "infinite_rounds": 12,              # 无限滚动最大轮数
    "speed_limit": 0,                   # KB/s，0 表示不限速
    "max_parallel_tasks": 2,            # 同时运行的任务数上限
    "verify_integrity": True,           # 下载后校验图片完整性
    "perceptual_dedupe": False,         # 感知哈希去重（相似图）
    "max_pages": 30,                    # 单任务最多抓取页面数
    "pagination": True,                 # 自动翻页
    "max_pages_pagination": 10,
    # 筛选
    "formats": ["jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"],
    "min_width": 0,
    "min_height": 0,
    "min_size_kb": 0,
    "filter_duplicate": True,
    "exclude_ads": True,                # 过滤广告 / 横幅 / 极小图片
    "keyword": "",
    # AI 识别
    "ai_enabled": False,                # 是否启用远程 AI；关闭时使用本地规则
    "ai_api_base": "",                  # OpenAI 兼容接口，如 https://api.openai.com/v1
    "ai_api_key": "",
    "ai_model": "gpt-4o-mini",
    "ai_timeout": 25,
    "ai_auto": False,                   # 下载完成后自动识别
    "similar_threshold": 6,             # 感知哈希汉明距离阈值
    # 更新
    "update_repo": "lilonghui123/WebImageCrawler",
    "update_check": True,
    # 界面
    "theme": "system",                  # system / dark / light
    "accent": "#4f8cff",
    "window_geometry": "",
    "last_page": 0,
    "check_update": True,
    "_theme_migrated": False,
}


class Config:
    """线程安全的配置读写。"""

    _lock = threading.RLock()

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or CONFIG_PATH)
        self._data: Dict[str, Any] = dict(DEFAULTS)
        self.load()

    # ---------- 读写 ----------
    def load(self) -> None:
        with self._lock:
            if self.path.exists():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        for k, v in raw.items():
                            if k in DEFAULTS or k.startswith("_"):
                                self._data[k] = v
                except Exception:
                    pass
            if not self._data.get("_theme_migrated"):
                # 旧版本固定深色，升级后默认改为跟随系统；用户显式选择后不再覆盖
                self._data["theme"] = "system"
                self._data["_theme_migrated"] = True
                self.save()

    def save(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                tmp.replace(self.path)
            except Exception:
                pass

    # ---------- 访问 ----------
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any, auto_save: bool = True) -> None:
        with self._lock:
            self._data[key] = value
        if auto_save:
            self.save()

    def update(self, mapping: Dict[str, Any], auto_save: bool = True) -> None:
        with self._lock:
            self._data.update(mapping)
        if auto_save:
            self.save()

    def as_dict(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data)

    # 便捷属性
    @property
    def download_dir(self) -> Path:
        p = Path(str(self.get("download_dir")))
        try:
            p.mkdir(parents=True, exist_ok=True)
        except Exception:
            p = Path.home() / "Pictures" / "WebCrawler"
            p.mkdir(parents=True, exist_ok=True)
        return p


config = Config()
