"""UI 通用工具：URL 规范化、打开目录、格式化。"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional


def normalize_url_input(text: str) -> Optional[str]:
    text = (text or "").strip()
    if not text:
        return None
    if not re.match(r"^https?://", text, re.I):
        if re.match(r"^[\w.-]+\.[a-z]{2,}", text, re.I):
            text = "https://" + text
        else:
            return None
    return text


def open_path(path: str | Path) -> None:
    p = Path(path)
    if not p.exists():
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


def reveal_file(path: str | Path) -> None:
    p = Path(path)
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            open_path(p.parent)
    except Exception:
        open_path(p.parent)


def human_speed(bps: float) -> str:
    if bps <= 0:
        return "0 KB/s"
    units = ["B/s", "KB/s", "MB/s", "GB/s"]
    v = float(bps)
    for u in units:
        if v < 1024 or u == units[-1]:
            return f"{v:.1f} {u}" if u != "B/s" else f"{v:.0f} B/s"
        v /= 1024
    return f"{bps:.0f} B/s"


def human_size(size: float) -> str:
    size = float(size or 0)
    if size < 1024:
        return f"{size:.0f} B"
    for unit in ("KB", "MB", "GB"):
        size /= 1024.0
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} GB"


def short_url(url: str, limit: int = 60) -> str:
    url = url or ""
    return url if len(url) <= limit else url[: limit - 1] + "…"
