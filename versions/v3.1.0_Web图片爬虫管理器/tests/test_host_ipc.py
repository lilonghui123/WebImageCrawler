"""Standalone WebView2 host IPC test: load a local gallery and extract images.

Run with either the development host or the installed/packaged host:
    python tests/test_host_ipc.py
    WIC_HOST="D:\\Web图片爬虫管理器\\_internal\\webview\\WebViewBrowserHost.exe" python tests/test_host_ipc.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
SITE = BASE / "tests" / "site"
HOST = Path(os.environ.get("WIC_HOST") or BASE / "webview_browser" / "publish" / "WebViewBrowserHost.exe")


def main() -> int:
    if not HOST.is_file():
        print("HOST NOT FOUND:", HOST)
        return 2

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(SITE), **kwargs)

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 8766), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    with tempfile.TemporaryDirectory(prefix="wic-host-") as data:
        proc = subprocess.Popen(
            [str(HOST), "--url", "http://127.0.0.1:8766/index.html", "--data-dir", data],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        images = 0
        ready = False
        deadline = time.time() + 45
        try:
            while time.time() < deadline:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                kind = event.get("event")
                if kind == "ready":
                    ready = True
                    time.sleep(3.0)
                    proc.stdin.write(json.dumps({"cmd": "extract"}) + "\n")
                    proc.stdin.flush()
                elif kind == "images":
                    images = int(event.get("count") or 0)
                    if images:
                        break
                    if time.time() < deadline - 20:
                        time.sleep(2.0)
                        proc.stdin.write(json.dumps({"cmd": "extract"}) + "\n")
                        proc.stdin.flush()
                elif kind == "error":
                    print("HOST ERROR:", event.get("message"))
        finally:
            try:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
            srv.shutdown()

    ok = ready and images >= 8
    print(f"host={HOST}")
    print(f"ready={ready} images={images}")
    print("HOST IPC", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
