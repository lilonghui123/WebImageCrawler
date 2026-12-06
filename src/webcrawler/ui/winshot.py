"""原生窗口截图：PrintWindow 能捕获嵌入的 Edge / WebView2 子窗口。"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def capture_window(widget: Any, path: str | Path) -> bool:
    """截取 Qt 顶层窗口及其原生子窗口，失败返回 False。"""
    try:
        import ctypes
        from ctypes import wintypes

        from PIL import Image

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hwnd = int(widget.winId())
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return False
        hdc = user32.GetWindowDC(hwnd)
        mem = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
        gdi32.SelectObject(mem, bmp)
        user32.PrintWindow(hwnd, mem, 2)

        class BIH(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        info = BIH()
        info.biSize = ctypes.sizeof(BIH)
        info.biWidth, info.biHeight = width, -height
        info.biPlanes, info.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(info), 0)
        Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1).convert("RGB").save(str(path))
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)
        return True
    except Exception:
        return False
