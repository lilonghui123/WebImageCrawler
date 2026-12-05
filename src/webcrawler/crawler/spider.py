"""网页抓取调度器：智能策略、站点规则、深度遍历、自动翻页、懒加载/无限滚动。

设计要点：
- 静态解析优先，页面结构判定为动态且图片稀少时自动改用浏览器渲染；
- 站点规则可覆盖选择器、深度、翻页等参数，并记录来源页；
- 广告 / 极小图 / 规则排除项在入库前过滤，避免污染图片库。
"""
from __future__ import annotations

import re
import time
import urllib.parse
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Set

from .fetcher import PageFetcher, RobotsDenied
from .parser import (
    ImageCandidate,
    analyze_structure,
    detect_title,
    extract_images,
    extract_links,
    guess_ext,
)

SKIP_LINK_EXTS = {
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "pdf", "zip", "rar", "7z",
    "mp4", "mp3", "avi", "mkv", "exe", "apk", "dmg", "iso", "doc", "docx", "xls",
    "xlsx", "ppt", "pptx", "css", "js", "json", "xml", "ico",
}

AD_RE = re.compile(
    r"(^|[^a-z])(ad|ads|adv|advert|advertisement|banner|promo|sponsor|popup|skyscraper)([^a-z]|$)"
)


def same_site(a: str, b: str) -> bool:
    ha = urllib.parse.urlsplit(a).netloc.lower().lstrip("www.")
    hb = urllib.parse.urlsplit(b).netloc.lower().lstrip("www.")
    return ha == hb


class Spider:
    """同步执行（在独立线程中运行），通过回调向外抛事件。"""

    def __init__(
        self,
        settings: Dict[str, Any] | dict,
        on_images: Callable[[List[ImageCandidate], str], None],
        on_log: Callable[[str, str], None],
        on_page: Callable[[str, int, str], None],
        should_stop: Callable[[], bool],
        wait_if_paused: Callable[[], None],
    ) -> None:
        self.settings = settings
        self.rule: Dict[str, Any] = dict(settings.get("rule") or {})
        self.on_images = on_images
        self.on_log = on_log
        self.on_page = on_page
        self.should_stop = should_stop
        self.wait_if_paused = wait_if_paused
        self.fetcher = PageFetcher(settings)
        self.max_depth = int(self.rule.get("depth", settings.get("depth") or 0) or 0)
        self.max_pages = int(self.rule.get("max_pages", settings.get("max_pages") or 30) or 30)
        self.pagination = bool(self.rule.get("pagination", settings.get("pagination", True)))
        self.max_pagination = int(self.rule.get("max_pagination", settings.get("max_pages_pagination") or 10))
        self.same_domain = bool(settings.get("same_domain", True))
        self.next_selector = str(self.rule.get("next_selector") or "")
        self.include_re = self._compile(self.rule.get("include"))
        self.exclude_re = self._compile(self.rule.get("exclude"))
        self.exclude_ads = bool(settings.get("exclude_ads", True))
        self.visited: Set[str] = set()
        self.pages_done = 0
        self.images_found = 0
        self.render_blocked = False

    # ---------- 工具 ----------
    @staticmethod
    def _compile(pattern: str):
        if not pattern:
            return None
        try:
            return re.compile(pattern, re.I)
        except re.error:
            return None

    @staticmethod
    def _brief(exc: Exception) -> str:
        text = str(exc) or exc.__class__.__name__
        return text[:200]

    # ---------- 主流程 ----------
    def run(self, start_urls: List[str]) -> Dict[str, int]:
        queue: deque = deque()
        for u in start_urls:
            u = u.strip()
            if u and u not in self.visited:
                queue.append((u, 0))
        if self.rule:
            self.on_log("info", f"已应用站点规则：{self.rule.get('name') or self.rule.get('domain') or '自定义'}")
        while queue:
            if self.should_stop():
                break
            self.wait_if_paused()
            if self.pages_done >= self.max_pages:
                self.on_log("warn", f"已达到单任务页面上限（{self.max_pages} 页），停止翻页")
                break
            url, depth = queue.popleft()
            if url in self.visited:
                continue
            self.visited.add(url)
            self._crawl_page(url, depth, queue)
        return {"pages": self.pages_done, "images": self.images_found}

    def _fetch(self, url: str):
        try:
            return self.fetcher.fetch_html(url)
        except Exception as exc:
            message = self._brief(exc)
            if "Playwright" in message and self.settings.get("render_js") and not self.render_blocked:
                self.render_blocked = True
                self.on_log("warn", "未安装 Playwright，已自动改用静态解析；安装后可支持 JS 渲染")
                return self.fetcher.fetch_html(url, render=False)
            raise

    def _crawl_page(self, url: str, depth: int, queue: deque) -> None:
        if self.should_stop():
            return
        self.on_page(url, depth, "start")
        try:
            html, final_url = self._fetch(url)
        except RobotsDenied:
            self.on_log("warn", f"robots.txt 禁止抓取，已跳过：{url}")
            self.on_page(url, depth, "skip")
            return
        except Exception as exc:
            self.on_log("error", f"页面抓取失败：{url} —— {self._brief(exc)}")
            self.on_page(url, depth, "error")
            return

        structure = analyze_structure(html, final_url)
        title = detect_title(html)
        imgs = self._filter(extract_images(html, final_url))
        self.on_log(
            "info",
            f"页面结构：{structure.summary()}；静态解析 {len(imgs)} 张 —— {title or final_url}",
        )

        # 智能策略：判定为动态页且图片过少时自动升级为浏览器渲染
        auto_render = bool(self.settings.get("auto_render", True)) and not self.settings.get("render_js")
        if auto_render and not self.render_blocked and structure.dynamic_likely and len(imgs) < 3:
            try:
                self.on_log("info", "检测到动态页面，自动启用浏览器渲染后重新解析…")
                rendered_html, rendered_url = self.fetcher.fetch_html(url, render=True)
                rendered_imgs = self._filter(extract_images(rendered_html, rendered_url))
                if len(rendered_imgs) > len(imgs):
                    self.on_log("info", f"浏览器渲染生效：{len(imgs)} → {len(rendered_imgs)} 张")
                    html, final_url, imgs = rendered_html, rendered_url, rendered_imgs
                    structure = analyze_structure(html, final_url)
            except ImportError:
                self.render_blocked = True
                self.on_log("warn", "未安装 Playwright，动态渲染不可用；继续使用静态结果")
            except Exception as exc:
                self.on_log("warn", f"动态渲染失败：{self._brief(exc)}；继续使用静态结果")

        self.pages_done += 1
        self.images_found += len(imgs)
        self.on_images(imgs, final_url)
        self.on_page(url, depth, "done")
        self.on_log("info", f"已解析第 {self.pages_done} 页：{title or final_url}，发现 {len(imgs)} 张图片")

        if self.should_stop():
            return

        # 自动翻页（同一列表的后续页）
        if self.pagination and depth == 0:
            self._follow_pagination(html, final_url)

        # 深度遍历
        if depth < self.max_depth:
            links = extract_links(html, final_url)
            added = 0
            for link, _text in links.links:
                if self.should_stop():
                    return
                if link in self.visited:
                    continue
                ext = guess_ext(link)
                if ext or link.rsplit(".", 1)[-1].lower() in SKIP_LINK_EXTS:
                    continue
                if self.include_re and not self.include_re.search(link):
                    continue
                if self.exclude_re and self.exclude_re.search(link):
                    continue
                if self.same_domain and not same_site(link, final_url):
                    continue
                queue.append((link, depth + 1))
                added += 1
                if added >= 60:
                    break

    def _follow_pagination(self, first_html: str, first_url: str) -> None:
        html, page_url = first_html, first_url
        for idx in range(1, self.max_pagination):
            if self.should_stop():
                return
            links = extract_links(html, page_url, self.next_selector)
            nxt = links.next_page
            if not nxt or nxt in self.visited:
                return
            try:
                self.visited.add(nxt)
                self.on_page(nxt, 0, "start")
                page_html, final = self._fetch(nxt)
            except RobotsDenied:
                self.on_log("warn", f"robots.txt 禁止抓取，已跳过：{nxt}")
                return
            except Exception as exc:
                self.on_log("warn", f"翻页失败：{nxt} —— {self._brief(exc)}")
                return
            self.pages_done += 1
            imgs = self._filter(extract_images(page_html, final))
            self.images_found += len(imgs)
            self.on_images(imgs, final)
            self.on_page(nxt, 0, "done")
            self.on_log("info", f"已解析分页第 {idx + 1} 页：{final}，新增 {len(imgs)} 张图片")
            html, page_url = page_html, final
            if self.pages_done >= self.max_pages:
                return

    def _filter(self, candidates: List[ImageCandidate]) -> List[ImageCandidate]:
        out: List[ImageCandidate] = []
        for c in candidates:
            text = (c.url + " " + (c.alt or "")).lower()
            if self.exclude_re and self.exclude_re.search(c.url):
                continue
            if self.include_re and not self.include_re.search(c.url):
                continue
            if self.exclude_ads:
                if AD_RE.search(text) or "广告" in text or "推广" in text:
                    continue
                if c.width and c.height and c.width <= 80 and c.height <= 80:
                    continue
                if c.width and c.height and (c.width / max(c.height, 1) > 10 or c.height / max(c.width, 1) > 10):
                    continue
            out.append(c)
        return out

    def close(self) -> None:
        self.fetcher.close()
