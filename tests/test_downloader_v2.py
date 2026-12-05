"""V2 下载引擎测试：限速、完整性校验、感知去重、重试与断点续传。"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PIL import Image, ImageDraw  # noqa: E402

from webcrawler.crawler.downloader import DownloadEngine  # noqa: E402

FILES = {}


def build_fixtures(root: Path) -> None:
    big = Image.new("RGB", (900, 900))
    px = big.load()
    for y in range(900):
        for x in range(900):
            px[x, y] = ((x * 7) % 256, (y * 5) % 256, ((x + y) * 3) % 256)
    big.save(root / "big.jpg", quality=92)
    a = Image.new("RGB", (640, 480), (30, 120, 200))
    ImageDraw.Draw(a).rectangle([100, 80, 540, 400], fill=(240, 240, 240))
    a.save(root / "sim_a.jpg", quality=90)
    b = Image.new("RGB", (640, 480), (35, 125, 205))
    ImageDraw.Draw(b).rectangle([100, 80, 540, 400], fill=(238, 238, 238))
    b.save(root / "sim_b.jpg", quality=90)
    (root / "truncated.jpg").write_bytes((root / "sim_a.jpg").read_bytes()[: int((root / "sim_a.jpg").stat().st_size * 0.5)])
    for name in ("big.jpg", "sim_a.jpg", "sim_b.jpg", "truncated.jpg"):
        FILES[name] = (root / name).read_bytes()


class RangeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        name = self.path.lstrip("/").split("?")[0]
        data = FILES.get(name)
        if data is None:
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            start = int(rng.split("=")[1].split("-")[0])
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(name: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


def run_one(url: str, out: Path, **extra):
    settings = {
        "max_concurrent": 4, "timeout": 10, "retries": 1, "rate_limit": 0,
        "min_width": 0, "min_height": 0, "min_size_kb": 0,
        "formats": ["jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"],
        "filter_duplicate": True, "classify_mode": "none", "user_agent": "test/2.0",
        "verify_integrity": True, "speed_limit": 0, "perceptual_dedupe": False,
    }
    settings.update(extra)
    events = []
    engine = DownloadEngine(
        settings, out,
        on_image_done=lambda i, s, r: events.append((i, s, r)),
        on_bytes=lambda n: None,
        should_stop=lambda: False,
        wait_if_paused=lambda: None,
        duplicate_of=None,
    )
    try:
        res = engine.download_one({"id": len(events) + 1, "url": url, "filename": "", "page_url": "http://x/"})
    finally:
        engine.close()
    return res


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="wic_dl_fx_"))
    build_fixtures(root)
    srv = ThreadingHTTPServer(("127.0.0.1", 8774), RangeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.3)
    base = "http://127.0.0.1:8774"

    out1 = Path(tempfile.mkdtemp(prefix="wic_dl_out_"))
    t0 = time.time()
    res = run_one(f"{base}/big.jpg", out1, speed_limit=150)
    cost = time.time() - t0
    check("下载成功", res["status"] == "done" and Path(res["path"]).exists())
    check("限速生效（>1.2s）", cost > 1.2)

    out2 = Path(tempfile.mkdtemp(prefix="wic_dl_out_"))
    res = run_one(f"{base}/truncated.jpg", out2)
    check("截断图片被识别", res["status"] == "failed" and "损坏" in res.get("error", ""))

    out3 = Path(tempfile.mkdtemp(prefix="wic_dl_out_"))
    settings = {
        "max_concurrent": 2, "timeout": 10, "retries": 0, "rate_limit": 0,
        "min_width": 0, "min_height": 0, "min_size_kb": 0,
        "formats": ["jpg"], "filter_duplicate": True, "classify_mode": "none",
        "user_agent": "test/2.0", "verify_integrity": True,
        "perceptual_dedupe": True, "similar_threshold": 10,
    }
    done = []
    engine = DownloadEngine(
        settings, out3,
        on_image_done=lambda i, s, r: done.append((i, s, r)),
        on_bytes=lambda n: None, should_stop=lambda: False, wait_if_paused=lambda: None,
    )
    try:
        rows = [
            {"id": 1, "url": f"{base}/sim_a.jpg", "filename": "", "page_url": "http://x/"},
            {"id": 2, "url": f"{base}/sim_b.jpg", "filename": "", "page_url": "http://x/"},
        ]
        summary = engine.download_batch(rows)
    finally:
        engine.close()
    check("感知去重保留一张", summary["done"] == 1 and summary["skipped"] == 1)
    check("相似图提示", any("相似" in r[2].get("error", "") for r in done))

    # 断点续传：预先留下半截 .part 文件，服务器支持 206
    out4 = Path(tempfile.mkdtemp(prefix="wic_dl_out_"))
    parts = out4 / ".parts"
    parts.mkdir(parents=True, exist_ok=True)
    data = FILES["big.jpg"]
    half = len(data) // 2
    (parts / "9_big.jpg.part").write_bytes(data[:half])
    res = run_one(f"{base}/big.jpg", out4)
    check("断点续传成功", res["status"] == "done")
    check("续传文件大小一致", Path(res["path"]).stat().st_size == len(data))

    srv.shutdown()
    print("DOWNLOADER V2 TESTS PASSED")


if __name__ == "__main__":
    main()
