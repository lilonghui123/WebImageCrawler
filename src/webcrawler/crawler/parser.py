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
    original_url: str = ""
    thumb_url: str = ""
    hd_hint: int = 0

    @property
    def best_url(self) -> str:
        return self.original_url or self.url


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


def guess_original(url: str) -> str:
    """从常见缩略图命名还原原图地址（保守策略，仅在明显规则下替换）。"""
    if not url:
        return url
    path, sep, query = url.partition("?")
    base = path
    # WordPress 等常见尺寸后缀：-300x200 / _300x200
    base = re.sub(r"([-_])\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp|gif|bmp))", "", base, flags=re.I)
    # 常见缩略词尾
    base = re.sub(r"([-_](?:thumb|thumbnail|small|mini|tiny|preview|lowres))(?=\.(?:jpe?g|png|webp|gif))", "", base, flags=re.I)
    # 目录形式 /thumb/xx.jpg → /xx.jpg
    base = re.sub(r"/(?:thumb|thumbs|thumbnail|small|preview)/", "/", base, flags=re.I)
    return base + (sep + query if sep else "")


def extract_images(html: str, page_url: str, base_url: str = "", include_css: bool = True) -> List[ImageCandidate]:
    """解析 HTML 中的所有图片候选，并关联原图 / 缩略图。"""
    if not html:
        return []
    soup = BeautifulSoup(html, "lxml")
    base = base_url or page_url
    base_tag = soup.find("base", href=True)
    if base_tag:
        base = normalize_url(page_url, base_tag["href"]) or base

    found: dict[str, ImageCandidate] = {}

    def add(raw: str, source: str, width: int = 0, height: int = 0, alt: str = "",
            original: str = "", thumb: str = "") -> None:
        url = normalize_url(base, raw)
        if not url:
            return
        fmt = guess_ext(url)
        orig = normalize_url(base, original) if original else ""
        th = normalize_url(base, thumb) if thumb else ""
        key = orig or url
        if key in found:
            cand = found[key]
            cand.width = max(cand.width, width)
            cand.height = max(cand.height, height)
            if th and not cand.thumb_url:
                cand.thumb_url = th
            if url != key and not cand.thumb_url:
                cand.thumb_url = url
            return
        found[key] = ImageCandidate(
            url=key, page_url=page_url, fmt=guess_ext(key) or fmt, width=width, height=height,
            alt=alt, source=source, referer=page_url,
            original_url=orig or (key if source in ("srcset", "lazy", "link", "css") else ""),
            thumb_url=th or (url if url != key else ""),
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
        best_src = ""
        best_w = w
        for attr in SRCSET_ATTRS:
            val = tag.get(attr)
            if val:
                picked = parse_srcset(val)
                if picked:
                    if picked[1] >= best_w:
                        best_src, best_w = picked[0], picked[1] or best_w
        src = tag.get("src") or ""
        thumb = src if src and src != best_src else ""
        original = best_src
        for attr in ("data-original", "data-zoom-image", "data-large-src", "data-hi-res-src",
                     "data-src-large", "data-original-url", "data-full", "data-image-large"):
            val = tag.get(attr)
            if isinstance(val, str) and val.strip():
                original = val
                thumb = thumb or src
                break
        if not original:
            for attr in LAZY_ATTRS:
                val = tag.get(attr)
                if isinstance(val, str) and val.strip():
                    original = val
                    thumb = thumb or src
                    break
        if not original:
            original = src
        if original:
            add(original, "srcset" if original != src else "img", best_w or w, h, alt,
                original=original, thumb=thumb)
        # 父级 <a href="原图"> 关联
        parent = tag.find_parent("a", href=True)
        if parent and guess_ext(parent["href"]):
            orig = normalize_url(base, parent["href"])
            if orig:
                add(orig, "link", w, h, alt, original=orig, thumb=original)
        style = tag.get("style")
        if style and include_css:
            for u in _style_urls(style):
                add(u, "css", w, h, alt, original=u)

    # 2) 内联样式表 / <style> 及任意元素的 background-image
    if include_css:
        for style_tag in soup.find_all("style"):
            for u in _style_urls(style_tag.get_text() or ""):
                add(u, "css", original=u)
        for node in soup.find_all(style=True):
            for u in _style_urls(node.get("style") or ""):
                add(u, "css", original=u)

    # 3) og:image 等 meta
    for meta in soup.find_all("meta"):
        prop = (meta.get("property") or meta.get("name") or "").lower()
        if prop in ("og:image", "twitter:image", "twitter:image:src"):
            add(meta.get("content") or "", "meta", original=meta.get("content") or "")

    # 4) 链接型图片（<a href="xxx.jpg">）
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if guess_ext(href) in ("jpg", "jpeg", "png", "webp", "gif", "bmp", "svg"):
            add(href, "link", original=href)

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
    original_count: int = 0
    thumb_count: int = 0
    background_count: int = 0
    formats: Dict[str, int] = field(default_factory=dict)

    @property
    def dynamic_likely(self) -> bool:
        if self.images_static <= 1 and self.scripts >= 1:
            return True
        return self.images_static <= 2 and (self.scripts >= 5 or self.json_scripts >= 2 or self.infinite_hint)

    def summary(self) -> str:
        bits = [f"静态图片 {self.images_static}"]
        if self.lazy_attrs:
            bits.append(f"懒加载属性 {self.lazy_attrs}")
        if self.original_count:
            bits.append(f"原图候选 {self.original_count}")
        if self.thumb_count:
            bits.append(f"缩略图关联 {self.thumb_count}")
        if self.background_count:
            bits.append(f"背景图 {self.background_count}")
        if self.scripts:
            bits.append(f"脚本 {self.scripts}")
        if self.frames:
            bits.append(f"内嵌框架 {self.frames}")
        if self.has_next:
            bits.append("检测到分页")
        if self.infinite_hint:
            bits.append("疑似无限滚动")
        return "、".join(bits)

    def recommendation(self) -> str:
        if self.dynamic_likely:
            return "建议启用 JavaScript 渲染 + 懒加载滚动"
        if self.lazy_attrs:
            return "建议开启懒加载滚动，优先使用原图属性"
        if self.infinite_hint:
            return "建议开启无限滚动，并限制最大轮次"
        return "静态解析即可，可开启自动翻页"

    def report(self) -> Dict[str, object]:
        return {
            "images_static": self.images_static,
            "lazy_attrs": self.lazy_attrs,
            "scripts": self.scripts,
            "json_scripts": self.json_scripts,
            "frames": self.frames,
            "has_next": self.has_next,
            "infinite_hint": self.infinite_hint,
            "original_count": self.original_count,
            "thumb_count": self.thumb_count,
            "background_count": self.background_count,
            "formats": dict(self.formats),
            "dynamic_likely": self.dynamic_likely,
            "recommendation": self.recommendation(),
        }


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
    try:
        candidates = extract_images(html, page_url)
        st.original_count = sum(1 for c in candidates if c.original_url)
        st.thumb_count = sum(1 for c in candidates if c.thumb_url)
        st.background_count = sum(1 for c in candidates if c.source == "css")
        for c in candidates:
            if c.fmt:
                st.formats[c.fmt] = st.formats.get(c.fmt, 0) + 1
    except Exception:
        pass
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
