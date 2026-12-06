# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Web 图片爬虫管理器 V3.1（Edge WebView2 + Playwright + OpenCV）。"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

BASE = Path(SPECPATH)
SRC = BASE / "src"

hiddenimports = [
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebChannel",
    "PySide6.QtNetwork",
    "PySide6.QtPrintSupport",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtWebEngineQuick",
    "bs4",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "cv2",
    "socks",
    "playwright",
    "playwright.sync_api",
    "playwright._impl._driver",
    "websocket",
]

pw_datas, pw_binaries, pw_hidden = collect_all("playwright")
hiddenimports += pw_hidden

datas = list(pw_datas)
binaries = list(pw_binaries)

# 随程序分发的 Chromium 无头内核（可选：存在 build_assets/browsers 时才打入）
_browsers = BASE / "build_assets" / "browsers"
if _browsers.is_dir():
    datas.append((str(_browsers), "browsers"))
_plugins = BASE / "plugins"
if _plugins.is_dir():
    datas.append((str(_plugins), "plugins"))

# Edge WebView2 浏览器宿主（.NET 8 单文件，自包含运行时）
_webview_host = BASE / "webview_browser" / "publish"
if _webview_host.is_dir():
    datas.append((str(_webview_host), "webview"))

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pandas", "scipy", "PyQt5", "PyQt6"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WebImageCrawler",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(BASE / "assets" / "app.ico"),
    version=str(BASE / "assets" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="WebImageCrawler",
)
