# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Web 图片爬虫管理器 V1.0（含 QtWebEngine 内置浏览器）。"""
from pathlib import Path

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
]

a = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "scipy", "PyQt5", "PyQt6"],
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
