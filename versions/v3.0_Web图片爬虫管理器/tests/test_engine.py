"""核心引擎端到端测试：本地 HTTP 服务 + 抓取 + 解析 + 下载 + 去重。"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from webcrawler.crawler.downloader import DownloadEngine
from webcrawler.crawler.parser import extract_images, extract_links, parse_srcset
from webcrawler.crawler.spider import Spider

SITE = Path(__file__).resolve().parent / "site"
OUT = Path(__file__).resolve().parent / "out"


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def translate_path(self, path):
        return str(SITE / path.split("?")[0].lstrip("/"))


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def test_parser():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    imgs = extract_images(html, "http://127.0.0.1:8765/index.html")
    urls = {i.url for i in imgs}
    base = "http://127.0.0.1:8765/"
    assert base + "images/photo1.jpg" in urls, urls
    assert base + "images/photo2.png" in urls, urls
    assert base + "images/photo3.webp" in urls, "CSS 背景图未解析"
    assert base + "images/vector.svg" in urls
    assert not any("data:image" in u for u in urls)
    nxt = extract_links(html, "http://127.0.0.1:8765/index.html").next_page
    assert nxt.endswith("page2.html"), nxt
    assert parse_srcset("a.jpg 400w, b.jpg 800w")[0] == "b.jpg"
    print(f"parser ok: {len(urls)} 张图片, 下一页={nxt}")


def test_spider():
    events = []
    found = []

    def on_images(cands, page):
        found.extend(cands)

    spider = Spider(
        {
            "timeout": 5, "delay": 0, "depth": 1, "max_pages": 10,
            "same_domain": True, "robots": True, "pagination": True,
            "render_js": False, "user_agent": "TestAgent/1.0", "rate_limit": 0,
        },
        on_images=on_images,
        on_log=lambda lvl, msg: events.append((lvl, msg)),
        on_page=lambda u, d, s: None,
        should_stop=lambda: False,
        wait_if_paused=lambda: None,
    )
    stats = spider.run(["http://127.0.0.1:8765/index.html"])
    spider.close()
    print("spider stats:", stats)
    assert stats["pages"] >= 2, stats
    assert stats["images"] >= 8, stats
    return found


def test_download():
    if OUT.exists():
        shutil.rmtree(OUT)
    rows = []
    port = 8765
    for i, name in enumerate(
        ["photo1.jpg", "photo2.png", "photo3.webp", "big.bmp", "vector.svg", "photo1_copy.jpg", "not-exist.jpg"],
        start=1,
    ):
        rows.append(
            {
                "id": i,
                "url": f"http://127.0.0.1:{port}/images/{name}",
                "filename": "",
                "fmt": "",
                "page_url": f"http://127.0.0.1:{port}/index.html",
            }
        )
    done, bytes_seen = [], [0]

    def on_done(i, status, res):
        done.append((i, status, res.get("path", ""), res.get("error", "")))

    engine = DownloadEngine(
        {
            "max_concurrent": 4, "timeout": 5, "retries": 1, "rate_limit": 0,
            "min_width": 0, "min_height": 0, "min_size_kb": 0,
            "formats": ["jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"],
            "classify_mode": "format", "user_agent": "TestAgent/1.0",
        },
        OUT,
        on_image_done=on_done,
        on_bytes=lambda n: bytes_seen.__setitem__(0, bytes_seen[0] + n),
        should_stop=lambda: False,
        wait_if_paused=lambda: None,
        duplicate_of=lambda sha, i: None,
    )
    summary = engine.download_batch(rows)
    engine.close()
    print("download summary:", summary, "bytes:", bytes_seen[0])
    for d in done:
        print("  ", d)
    files = list(OUT.rglob("*.*"))
    print("files:", [str(f.relative_to(OUT)) for f in files])
    # 7 条：5 条正常、1 条 404、1 条与 photo1 内容重复被跳过
    assert summary["done"] >= 5, summary
    assert summary["failed"] >= 1, summary
    assert len(files) >= 5
    # 断点续传文件不应残留
    assert not list(OUT.rglob("*.part"))


if __name__ == "__main__":
    srv = start_server()
    try:
        test_parser()
        test_spider()
        test_download()
        print("ALL CORE TESTS PASSED")
    finally:
        srv.shutdown()
