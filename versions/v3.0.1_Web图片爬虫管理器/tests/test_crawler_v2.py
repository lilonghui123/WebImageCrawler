"""V2 采集引擎测试：静态/懒加载、自动渲染、无限滚动、分页、规则与广告过滤。"""
from __future__ import annotations

import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from webcrawler.crawler.parser import analyze_structure, extract_images, extract_links  # noqa: E402
from webcrawler.crawler.spider import Spider  # noqa: E402

PORT = 8772
SITE = BASE / "tests"


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def translate_path(self, path):
        return str(SITE / path.split("?")[0].lstrip("/"))


def check(name: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


def collect(settings: dict, url: str):
    found = []
    pages = []
    logs = []

    def on_images(items, page_url):
        found.extend((c.url, c.alt) for c in items)

    spider = Spider(
        settings,
        on_images=on_images,
        on_log=lambda lvl, msg: logs.append((lvl, msg)),
        on_page=lambda u, d, s: pages.append((u, s)),
        should_stop=lambda: False,
        wait_if_paused=lambda: None,
    )
    try:
        stats = spider.run([url])
    finally:
        spider.close()
    return found, pages, logs, stats


def main() -> None:
    html = (SITE / "site_dynamic" / "index.html").read_text(encoding="utf-8")
    st = analyze_structure(html, f"http://127.0.0.1:{PORT}/site_dynamic/index.html")
    check("结构分析识别脚本", st.scripts >= 1)
    check("结构分析识别分页", st.has_next)
    check("结构分析疑似无限滚动", st.infinite_hint)

    imgs = extract_images(html, f"http://127.0.0.1:{PORT}/site_dynamic/index.html")
    urls = {c.url for c in imgs}
    check("静态解析包含 data-src", any("photo3.webp" in u for u in urls))
    check("静态解析包含 data-original", any("big.bmp" in u for u in urls))
    links = extract_links(html, f"http://127.0.0.1:{PORT}/site_dynamic/index.html")
    check("下一页识别", links.next_page.endswith("/site_dynamic/page2.html"))
    links2 = extract_links(html, f"http://127.0.0.1:{PORT}/site_dynamic/index.html", "#none")
    check("自定义选择器不误伤", links2.next_page.endswith("page2.html"))

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.3)
    url = f"http://127.0.0.1:{PORT}/site_dynamic/index.html"
    base_settings = {
        "robots": False, "timeout": 20, "delay": 0, "rate_limit": 0,
        "max_pages": 6, "pagination": True, "max_pages_pagination": 3,
        "depth": 0, "formats": ["jpg", "jpeg", "png", "webp", "bmp", "svg", "gif"],
        "exclude_ads": True, "render_js": False, "auto_render": False,
        "user_agent": "WebImageCrawlerTest/2.0",
    }

    found, pages, logs, stats = collect(dict(base_settings), url)
    urls_static = [u for u, _a in found]
    check("静态抓取有结果", len(found) >= 2)
    check("广告图被过滤", not any("banner_ad" in u for u in urls_static))
    check("懒加载图入库", any("photo3.webp" in u for u in urls_static))
    check("分页被跟随", stats["pages"] >= 2)

    auto_settings = dict(base_settings)
    auto_settings.update({"render_js": True, "auto_render": False, "lazy_scroll": 5,
                          "infinite_scroll": True, "infinite_rounds": 6})
    found2, pages2, logs2, stats2 = collect(auto_settings, url)
    found2_urls = [u for u, _a in found2]
    js_hits = [u for u in found2_urls if "js=" in u or "scroll=" in u]
    check("浏览器渲染抓到 JS 注入图", len(js_hits) >= 3)
    check("无限滚动加载", any("scroll=" in u for u in found2_urls))
    check("渲染后分页仍工作", stats2["pages"] >= 2)

    sparse_url = f"http://127.0.0.1:{PORT}/site_dynamic/sparse.html"
    sparse_settings = dict(base_settings)
    sparse_settings.update({"auto_render": True, "render_js": False, "lazy_scroll": 3})
    found4, _pages4, logs4, _stats4 = collect(sparse_settings, sparse_url)
    found4_urls = [u for u, _a in found4]
    check("稀疏页自动升级渲染", any("auto=" in u for u in found4_urls))
    check("自动升级有日志", any("自动启用浏览器渲染" in msg for _, msg in logs4))

    rule_settings = dict(base_settings)
    rule_settings["render_js"] = False
    rule_settings["auto_render"] = False
    rule_settings["rule"] = {
        "name": "只收 png",
        "include": r"\.png",
        "exclude": r"tiny|vector",
        "next_selector": "a[rel=next]",
        "max_pages": 3,
    }
    found3, pages3, logs3, stats3 = collect(rule_settings, url)
    found3_urls = [u for u, _a in found3]
    check("规则只保留匹配项", found3_urls and all(".png" in u for u in found3_urls))
    check("规则排除生效", not any("tiny" in u for u in found3_urls))

    srv.shutdown()
    print("CRAWLER V2 TESTS PASSED")


if __name__ == "__main__":
    main()
