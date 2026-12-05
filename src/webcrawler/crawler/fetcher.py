"""网络请求层：会话构造、限速、robots.txt、可选动态渲染。"""
from __future__ import annotations

import threading
import time
import urllib.parse
import urllib.robotparser
from typing import Any, Dict, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
    "image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}


class RateLimiter:
    """简单的匀速限速器：保证每秒请求数不超过 rate。"""

    def __init__(self, rate: float) -> None:
        self.rate = float(rate or 0)
        self._next = 0.0
        self._lock = threading.Lock()

    def set_rate(self, rate: float) -> None:
        with self._lock:
            self.rate = float(rate or 0)

    def acquire(self) -> None:
        with self._lock:
            if self.rate <= 0:
                return
            interval = 1.0 / self.rate
            now = time.monotonic()
            wait = self._next - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            self._next = max(now, self._next) + interval


class RobotsCache:
    """按主机缓存 robots.txt 解析结果；解析失败时按允许处理。"""

    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent
        self._cache: Dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}
        self._lock = threading.Lock()

    def _parser(self, url: str) -> Optional[urllib.robotparser.RobotFileParser]:
        parts = urllib.parse.urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        with self._lock:
            if host in self._cache:
                return self._cache[host]
        rp: Optional[urllib.robotparser.RobotFileParser] = None
        try:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(host + "/robots.txt")
            rp.read()
        except Exception:
            rp = None
        with self._lock:
            self._cache[host] = rp
        return rp

    def allowed(self, url: str) -> bool:
        rp = self._parser(url)
        if rp is None:
            return True
        try:
            return rp.can_fetch(self.user_agent or "*", url)
        except Exception:
            return True


class RobotsDenied(Exception):
    """目标页面被 robots.txt 禁止抓取。"""


def build_session(settings: Dict[str, Any]) -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=0,
        connect=0,
        read=0,
        backoff_factor=0,
        status_forcelist=(),
        allowed_methods=None,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=32, pool_maxsize=32)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    headers = dict(DEFAULT_HEADERS)
    headers["User-Agent"] = settings.get("user_agent") or DEFAULT_HEADERS.get("User-Agent", "WebImageCrawler/1.0")
    s.headers.update(headers)
    cookie = (settings.get("cookie") or "").strip()
    if cookie:
        s.headers["Cookie"] = cookie
    proxy = (settings.get("proxy") or "").strip()
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    s.trust_env = not bool(proxy)
    return s


class PageFetcher:
    """网页抓取器：跟随重定向、编码识别、robots 检查、可选 Playwright 渲染。"""

    def __init__(self, settings: Dict[str, Any]) -> None:
        self.settings = dict(settings)
        self.session = build_session(self.settings)
        self.timeout = int(settings.get("timeout") or 15)
        self.delay = float(settings.get("delay") or 0)
        self.limiter = RateLimiter(settings.get("rate_limit") or 0)
        self.user_agent = settings.get("user_agent") or ""
        self.robots = RobotsCache(self.user_agent) if settings.get("robots", True) else None
        self.last_request = 0.0
        self._lock = threading.Lock()
        self._pw = None
        self._browser = None
        self.page_count = 0

    # ---------- 动态渲染 ----------
    def _ensure_browser(self):
        if self._browser is not None:
            return self._browser
        from playwright.sync_api import sync_playwright  # 延迟导入，未安装则抛错

        self._pw = sync_playwright().start()
        launch_args = {"headless": True}
        proxy = (self.settings.get("proxy") or "").strip()
        if proxy:
            launch_args["proxy"] = {"server": proxy}
        self._browser = self._pw.chromium.launch(**launch_args)
        return self._browser

    def _render(self, url: str) -> str:
        browser = self._ensure_browser()
        ctx_args: Dict[str, Any] = {"user_agent": self.user_agent}
        if self.settings.get("cookie"):
            ctx_args["extra_http_headers"] = {"Cookie": self.settings["cookie"]}
        ctx = browser.new_context(**ctx_args)
        page = ctx.new_page()
        page.goto(url, timeout=self.timeout * 1000, wait_until="networkidle")
        # 滚动以触发懒加载
        for _ in range(5):
            page.mouse.wheel(0, 2000)
            page.wait_for_timeout(400)
        html = page.content()
        ctx.close()
        return html

    # ---------- HTML ----------
    def fetch_html(self, url: str) -> Tuple[str, str]:
        """返回 (html, final_url)。失败抛出异常。"""
        if self.robots is not None and not self.robots.allowed(url):
            raise RobotsDenied(url)

        if self.settings.get("render_js"):
            try:
                self.limiter.acquire()
                html = self._render(url)
                self.page_count += 1
                return html, url
            except ImportError:
                raise RuntimeError(
                    "动态渲染需要 Playwright：请执行 pip install playwright 与 playwright install chromium"
                )

        with self._lock:
            wait = self.delay - (time.monotonic() - self.last_request)
            if wait > 0:
                time.sleep(wait)
            self.last_request = time.monotonic()

        self.limiter.acquire()
        resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        resp.raise_for_status()
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and not any(t in ctype for t in ("text/html", "xml", "text/plain", "application/xhtml")):
            if "image/" in ctype:
                raise RuntimeError("该地址返回的是图片而非网页")
        html = self._decode(resp)
        self.page_count += 1
        return html, resp.url

    @staticmethod
    def _decode(resp: requests.Response) -> str:
        ctype = resp.headers.get("Content-Type", "")
        if "charset=" in ctype.lower():
            try:
                return resp.content.decode(
                    ctype.lower().split("charset=")[1].split(";")[0].strip(), errors="replace"
                )
            except Exception:
                pass
        if resp.encoding and resp.encoding.lower() not in ("iso-8859-1",):
            try:
                return resp.content.decode(resp.encoding, errors="replace")
            except Exception:
                pass
        for enc in ("utf-8", "gb18030", "big5"):
            try:
                return resp.content.decode(enc)
            except Exception:
                continue
        return resp.text

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass
        try:
            if self._browser is not None:
                self._browser.close()
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
