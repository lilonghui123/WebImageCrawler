"""HTML 解析引擎：提取图片地址、懒加载属性、srcset、分页与页面链接。"""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from bs4 import BeautifulSoup

SUPPORTED_EXTS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "svg", "avif", "ico"}

# 常见懒加载属性（按优先级）
LAZY_ATTRS = (
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-lazy",
    "data-echo",
    "data-url",
    "data-image",
    "data-img",
    "data-original-src",
    "data-actualsrc",
    "data-hi-res-src",
    "data-large-src",
    "data-zoom-image",
    "data-pin-media",
    "data-defer-src",
    "data-file",
    "data-thumb",
    "data-fallback-src",
    "data-src-large",
    "data-original-url",
    "_src",
)

SRCSET_ATTRS = ("srcset", "data-srcset", "data-lazy-srcset", "data-original-set")

NEXT_TEXTS = {"下一页", "下页", "下一頁", "next", "next page", "next ›", ">", ">>", "›", "»", "next →"}

CSS_URL_RE = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)
DIM_RE = re.compile(r"(\d{2,5})\s*[xX×]\s*(\d{2,5})")


@dataclass
class ImageCandidate:
    url: str
    page_url: str
    fmt: str = ""
    width: int = 0
    height: int = 0
    alt: str = ""
    source: str = "img"          # img / srcset / css / link
    referer: str = ""


@dataclass
class PageLinks:
    links: List[Tuple[str, str]] = field(default_factory=list)   # (url, text)
    next_page: str = ""


def guess_ext(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    seg = path.rsplit("/", 1)[-1]
    if "." in seg:
        ext = seg.rsplit(".", 1)[-1].lower()
        if ext in SUPPORTED_EXTS:
            return "jpg" if ext == "jpeg" else ext
    fmt = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("format") or \
        urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("fm")
    if fmt and fmt[0].lower() in SUPPORTED_EXTS:
        f = fmt[0].lower()
        return "jpg" if f == "jpeg" else f
    return ""


def normalize_url(base: str, raw: str) -> Optional[str]:
    if not raw:
        return None
    raw = raw.strip().strip("'\"")
    if not raw:
        return None
    low = raw.lower()
    if low.startswith(("data:", "javascript:", "mailto:", "tel:", "about:", "blob:")):
        return None
    if raw.startswith("//"):
        scheme = urllib.parse.urlsplit(base).scheme or "https"
        raw = f"{scheme}:{raw}"
    absolute = urllib.parse.urljoin(base, raw)
    parts = urllib.parse.urlsplit(absolute)
    if parts.scheme not in ("http", "https"):
        return None
    # 去掉空白字符
    url = urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path or "/", parts.query, "")
    )
    return url


def parse_srcset(value: str) -> Optional[Tuple[str, int]]:
    """从 srcset 中挑选分辨率最高的候选，返回 (url, width)。"""
    best: Optional[Tuple[str, int]] = None
    best_score = -1.0
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        bits = part.split()
        url = bits[0]
        score = 1.0
        width = 0
        if len(bits) > 1:
            desc = bits[1].lower()
            try:
                if desc.endswith("w"):
                    width = int(float(desc[:-1]))
                    score = float(width)
                elif desc.endswith("x"):
                    score = float(desc[:-1]) * 1000
            except ValueError:
                pass
        if score > best_score:
            best_score = score
            best = (url, width)
    return best


def _style_urls(style: str) -> Iterable[str]:
    for m in CSS_URL_RE.finditer(style or ""):
        yield m.group(1)


def extract_images(html: str, page_url: str, base_url: str = "", include_css: bool = True) -> List[ImageCandidate]:
    """解析 HTML 中的所有图片候选地址。"""
    if not html:
        return []
    soup = BeautifulSoup(html, "lxml")
    base = base_url or page_url
    base_tag = soup.find("base", href=True)
    if base_tag:
        base = normalize_url(page_url, base_tag["href"]) or base

    found: dict[str, ImageCandidate] = {}

    def add(raw: str, source: str, width: int = 0, height: int = 0, alt: str = "") -> None:
        url = normalize_url(base, raw)
        if not url:
            return
        fmt = guess_ext(url)
        if source in ("img", "srcset", "css") and not fmt:
            # 无扩展名的图片地址（如 CDN 动态地址）仍然保留，下载时按 Content-Type 判定
            fmt = ""
        if url in found:
            cand = found[url]
            cand.width = max(cand.width, width)
            cand.height = max(cand.height, height)
            return
        found[url] = ImageCandidate(
            url=url, page_url=page_url, fmt=fmt, width=width, height=height,
            alt=alt, source=source, referer=page_url,
        )

    # 1) img / source / 其它带 src 的标签
    for tag in soup.find_all(["img", "source", "input"]):
        alt = tag.get("alt") or tag.get("title") or ""
        w = _safe_int(tag.get("width"))
        h = _safe_int(tag.get("height"))
        if not w or not h:
            dw, dh = _parse_dim_hint(tag)
            w = w or dw
            h = h or dh
        for attr in SRCSET_ATTRS:
            val = tag.get(attr)
            if val:
                picked = parse_srcset(val)
                if picked:
                    add(picked[0], "srcset", picked[1] or w, h, alt)
        src = tag.get("src")
        if src:
            add(src, "img", w, h, alt)
        for attr in LAZY_ATTRS:
            val = tag.get(attr)
            if val and isinstance(val, str):
                add(val, "lazy", w, h, alt)
        style = tag.get("style")
        if style and include_css:
            for u in _style_urls(style):
                add(u, "css", w, h, alt)

    # 2) 内联样式表 / <style> 中的背景图
    if include_css:
        for style_tag in soup.find_all("style"):
            for u in _style_urls(style_tag.get_text() or ""):
                add(u, "css")

    # 3) og:image 等 meta
    for meta in soup.find_all("meta"):
        prop = (meta.get("property") or meta.get("name") or "").lower()
        if prop in ("og:image", "twitter:image", "twitter:image:src"):
            add(meta.get("content") or "", "meta")

    # 4) 链接型图片（<a href="xxx.jpg">）
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if guess_ext(href) in ("jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"):
            add(href, "link")

    return list(found.values())


def _safe_int(v) -> int:
    try:
        return int(float(str(v).replace("px", "").strip()))
    except Exception:
        return 0


def _parse_dim_hint(tag) -> Tuple[int, int]:
    for key in ("data-width", "data-w", "data-original-width"):
        if tag.get(key):
            w = _safe_int(tag.get(key))
            if w:
                for k2 in ("data-height", "data-h", "data-original-height"):
                    h = _safe_int(tag.get(k2))
                    if h:
                        return w, h
    text = " ".join(str(tag.get(k) or "") for k in ("alt", "title", "class", "id", "src"))
    m = DIM_RE.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, 0


@dataclass
class PageStructure:
    images_static: int = 0
    lazy_attrs: int = 0
    scripts: int = 0
    json_scripts: int = 0
    frames: int = 0
    has_next: bool = False
    infinite_hint: bool = False

    @property
    def dynamic_likely(self) -> bool:
        if self.images_static <= 1 and self.scripts >= 1:
            return True
        return self.images_static <= 2 and (self.scripts >= 5 or self.json_scripts >= 2 or self.infinite_hint)

    def summary(self) -> str:
        bits = [f"静态图片 {self.images_static}"]
        if self.lazy_attrs:
            bits.append(f"懒加载属性 {self.lazy_attrs}")
        if self.scripts:
            bits.append(f"脚本 {self.scripts}")
        if self.frames:
            bits.append(f"内嵌框架 {self.frames}")
        if self.has_next:
            bits.append("检测到分页")
        if self.infinite_hint:
            bits.append("疑似无限滚动")
        return "、".join(bits)


def analyze_structure(html: str, page_url: str) -> PageStructure:
    """轻量分析页面结构，用于智能选择解析策略。"""
    st = PageStructure()
    if not html:
        return st
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        return st
    st.images_static = len(soup.find_all("img"))
    lazy = 0
    for tag in soup.find_all(["img", "source", "div", "section"]):
        for attr in LAZY_ATTRS:
            if tag.has_attr(attr):
                lazy += 1
                break
    st.lazy_attrs = lazy
    scripts = soup.find_all("script")
    st.scripts = len(scripts)
    st.json_scripts = sum(1 for s in scripts if (s.get("type") or "").lower() in ("application/json", "application/ld+json"))
    st.frames = len(soup.find_all(["iframe", "frame"]))
    st.has_next = bool(extract_links(html, page_url).next_page)
    markers = ("infinite", "intersectionobserver", "scrolltoload", "loadmore", "load-more",
               "lazyload", "scrollheight", "onscroll", "addEventListener('scroll'", 'addeventlistener("scroll"')
    text = html[:400000].lower()
    st.infinite_hint = any(m in text for m in markers)
    return st


def extract_links(html: str, page_url: str, next_selector: str = "") -> PageLinks:
    soup = BeautifulSoup(html, "lxml")
    links: List[Tuple[str, str]] = []
    seen = set()
    for a in soup.find_all("a", href=True):
        url = normalize_url(page_url, a["href"])
        if not url or url in seen:
            continue
        seen.add(url)
        text = (a.get_text(" ", strip=True) or "")[:80]
        links.append((url, text))

    next_page = ""
    # 站点规则自定义的下一页选择器优先
    if next_selector:
        try:
            node = soup.select_one(next_selector)
            if node is not None:
                href = node.get("href") if node.name == "a" else None
                next_page = normalize_url(page_url, href or "") or ""
        except Exception:
            next_page = ""
    # rel=next 优先
    for link in soup.find_all("link", rel=True):
        rel = " ".join(link.get("rel") or []).lower()
        if not next_page and "next" in rel and link.get("href"):
            next_page = normalize_url(page_url, link["href"]) or ""
            if next_page:
                break
    if not next_page:
        for a in soup.find_all("a", href=True):
            text = (a.get_text(" ", strip=True) or "").lower()
            rel = " ".join(a.get("rel") or []).lower()
            aria = (a.get("aria-label") or "").lower()
            if rel == "next" or text in NEXT_TEXTS or aria in ("next", "下一页") or text.endswith("下一页"):
                next_page = normalize_url(page_url, a["href"]) or ""
                if next_page:
                    break
    return PageLinks(links=links, next_page=next_page)


def detect_title(html: str) -> str:
    try:
        soup = BeautifulSoup(html, "lxml")
        if soup.title and soup.title.string:
            return soup.title.string.strip()[:80]
        h1 = soup.find("h1")
        if h1:
            return h1.get_text(" ", strip=True)[:80]
    except Exception:
        pass
    return ""
