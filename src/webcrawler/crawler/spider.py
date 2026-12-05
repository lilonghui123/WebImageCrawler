"""网页抓取调度器：支持多起点、深度遍历、自动分页、同域名限制。"""
from __future__ import annotations

import time
import urllib.parse
from collections import deque
from typing import Callable, Dict, List, Optional, Set

from .fetcher import PageFetcher, RobotsDenied
from .parser import ImageCandidate, detect_title, extract_images, extract_links, guess_ext

SKIP_LINK_EXTS = {
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "pdf", "zip", "rar", "7z",
    "mp4", "mp3", "avi", "mkv", "exe", "apk", "dmg", "iso", "doc", "docx", "xls",
    "xlsx", "ppt", "pptx", "css", "js", "json", "xml", "ico",
}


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
        self.on_images = on_images
        self.on_log = on_log
        self.on_page = on_page
        self.should_stop = should_stop
        self.wait_if_paused = wait_if_paused
        self.fetcher = PageFetcher(settings)
        self.max_depth = int(settings.get("depth") or 0)
        self.max_pages = int(settings.get("max_pages") or 30)
        self.pagination = bool(settings.get("pagination", True))
        self.max_pagination = int(settings.get("max_pages_pagination") or 10)
        self.same_domain = bool(settings.get("same_domain", True))
        self.visited: Set[str] = set()
        self.pages_done = 0
        self.images_found = 0

    # ---------- 主流程 ----------
    def run(self, start_urls: List[str]) -> Dict[str, int]:
        queue: deque = deque()
        for u in start_urls:
            u = u.strip()
            if u and u not in self.visited:
                queue.append((u, 0))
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

    def _crawl_page(self, url: str, depth: int, queue: deque) -> None:
        if self.should_stop():
            return
        self.on_page(url, depth, "start")
        try:
            html, final_url = self.fetcher.fetch_html(url)
        except RobotsDenied:
            self.on_log("warn", f"robots.txt 禁止抓取，已跳过：{url}")
            self.on_page(url, depth, "skip")
            return
        except Exception as exc:
            self.on_log("error", f"页面抓取失败：{url} —— {self._brief(exc)}")
            self.on_page(url, depth, "error")
            return

        self.pages_done += 1
        title = detect_title(html)
        imgs = extract_images(html, final_url)
        self.images_found += len(imgs)
        self.on_images(imgs, final_url)
        self.on_page(url, depth, "done")
        self.on_log(
            "info",
            f"已解析第 {self.pages_done} 页：{title or final_url}，发现 {len(imgs)} 张图片",
        )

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
            links = extract_links(html, page_url)
            nxt = links.next_page
            if not nxt or nxt in self.visited:
                return
            try:
                self.visited.add(nxt)
                self.on_page(nxt, 0, "start")
                page_html, final = self.fetcher.fetch_html(nxt)
            except RobotsDenied:
                self.on_log("warn", f"robots.txt 禁止抓取，已跳过：{nxt}")
                return
            except Exception as exc:
                self.on_log("warn", f"翻页失败：{nxt} —— {self._brief(exc)}")
                return
            self.pages_done += 1
            imgs = extract_images(page_html, final)
            self.images_found += len(imgs)
            self.on_images(imgs, final)
            self.on_page(nxt, 0, "done")
            self.on_log("info", f"已解析分页第 {idx + 1} 页：{final}，新增 {len(imgs)} 张图片")
            html, page_url = page_html, final
            if self.pages_done >= self.max_pages:
                return

    def close(self) -> None:
        self.fetcher.close()

    @staticmethod
    def _brief(exc: Exception) -> str:
        text = str(exc) or exc.__class__.__name__
        return text[:200]
