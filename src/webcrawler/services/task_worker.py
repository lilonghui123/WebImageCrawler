"""任务工作线程：把爬虫与下载引擎桥接到 Qt 信号，保证 UI 不卡顿。"""
from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QThread, Signal

from ..crawler.downloader import DownloadEngine
from ..crawler.spider import Spider
from ..db import db, now_str


class TaskWorker(QThread):
    """单个采集任务：抓取页面 -> 落库 -> 并发下载 -> 统计。"""

    log = Signal(int, str, str)              # task_id, level, message
    state = Signal(int, str)                 # task_id, status
    images_found = Signal(int, int)          # task_id, total
    progress = Signal(dict)                  # 统计快照
    image_updated = Signal(int, dict)        # image_id, row
    pages = Signal(int, int)                 # task_id, pages
    finished_task = Signal(int, dict)

    def __init__(
        self,
        task_id: int,
        urls: List[str],
        settings: Dict[str, Any],
        save_dir: Path,
        mode: str = "full",
        only_ids: Optional[List[int]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self.urls = [u for u in urls if u]
        self.settings = dict(settings)
        self.save_dir = Path(save_dir)
        self.mode = mode                      # full / crawl / download
        self.only_ids = only_ids
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._bytes_window: deque = deque(maxlen=400)
        self._total_bytes = 0
        self._speed = 0.0
        self._started_at = time.time()
        self._lock = threading.Lock()
        self._reporter: Optional[threading.Thread] = None

    # ---------- 外部控制 ----------
    def stop(self) -> None:
        self._stop.set()
        self._pause.clear()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    @property
    def is_paused(self) -> bool:
        return self._pause.is_set()

    def _should_stop(self) -> bool:
        return self._stop.is_set()

    def _wait_if_paused(self) -> None:
        while self._pause.is_set() and not self._stop.is_set():
            time.sleep(0.15)

    # ---------- 统计 ----------
    def _emit_progress(self) -> None:
        counts = db.refresh_task_counts(self.task_id)
        elapsed = max(time.time() - self._started_at, 0.001)
        snap = {
            "task_id": self.task_id,
            "total": counts["total"],
            "done": counts["done"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "speed": self._speed,
            "bytes": self._total_bytes,
            "elapsed": elapsed,
            "status": "paused" if self.is_paused else "running",
        }
        db.update_task(self.task_id, speed=self._speed)
        self.progress.emit(snap)

    def _tick(self, nbytes: int) -> None:
        with self._lock:
            self._total_bytes += nbytes
            now = time.monotonic()
            self._bytes_window.append((now, nbytes))
            while self._bytes_window and now - self._bytes_window[0][0] > 2.0:
                self._bytes_window.popleft()
            span = 2.0
            if self._bytes_window:
                span = max(now - self._bytes_window[0][0], 0.4)
            self._speed = sum(b for _, b in self._bytes_window) / span

    def _reporter_loop(self) -> None:
        while not self._stop.is_set() and not self.isFinished():
            time.sleep(0.5)
            try:
                self._emit_progress()
            except Exception:
                pass

    # ---------- 主流程 ----------
    def run(self) -> None:  # noqa: C901
        db.update_task(self.task_id, status="crawling")
        self.state.emit(self.task_id, "crawling")
        self._started_at = time.time()
        self._reporter = threading.Thread(target=self._reporter_loop, daemon=True)
        self._reporter.start()

        summary: Dict[str, Any] = {"done": 0, "failed": 0, "skipped": 0, "pages": 0, "total": 0}
        error_msg = ""
        try:
            if self.mode in ("full", "crawl"):
                self._do_crawl()
                if self._should_stop():
                    self._end("stopped", summary)
                    return
            if self.mode in ("full", "download"):
                summary.update(self._do_download())
            status = "stopped" if self._should_stop() else "done"
            self._end(status, summary)
        except Exception as exc:  # 兜底：任何异常都要落库并提示
            error_msg = f"{exc.__class__.__name__}: {exc}"
            self.log.emit(self.task_id, "error", f"任务异常终止：{error_msg}")
            self._end("error", summary, error_msg)
        finally:
            self._stop.set()

    def _do_crawl(self) -> None:
        self.log.emit(self.task_id, "info", f"开始分析网页：{self.urls[0] if self.urls else ''}")
        spider = Spider(
            self.settings,
            on_images=self._on_images,
            on_log=lambda lvl, msg: self.log.emit(self.task_id, lvl, msg),
            on_page=self._on_page,
            should_stop=self._should_stop,
            wait_if_paused=self._wait_if_paused,
        )
        try:
            stats = spider.run(self.urls)
            self.log.emit(self.task_id, "info", f"网页分析完成：共抓取 {stats['pages']} 个页面")
            db.bump_daily(pages=stats["pages"])
            self.pages.emit(self.task_id, stats["pages"])
            db.update_task(self.task_id, pages=stats["pages"])
            self._emit_progress()
        finally:
            spider.close()

    def _on_images(self, candidates, page_url: str) -> None:
        if self._should_stop():
            return
        items = []
        keyword = (self.settings.get("keyword") or "").strip().lower()
        formats = {f.lower() for f in (self.settings.get("formats") or [])}
        for c in candidates:
            if keyword and keyword not in c.url.lower() and keyword not in (c.alt or "").lower():
                continue
            if c.fmt and formats and c.fmt not in formats:
                continue
            items.append(
                {
                    "url": c.url,
                    "original_url": c.original_url or c.url,
                    "thumb_url": c.thumb_url,
                    "filename": "",
                    "fmt": c.fmt,
                    "width": c.width,
                    "height": c.height,
                    "page_url": page_url,
                    "referer": page_url,
                }
            )
        added = db.add_images(self.task_id, items)
        if added:
            db.bump_daily(found=added)
            self.images_found.emit(self.task_id, added)
            self._emit_progress()

    def _on_page(self, url: str, depth: int, state: str) -> None:
        if state == "done":
            row = db.get_task(self.task_id) or {}
            self.pages.emit(self.task_id, int(row.get("pages") or 0))

    def _do_download(self) -> Dict[str, int]:
        if self.only_ids:
            rows = []
            for i in self.only_ids:
                img = db.get_image(i)
                if img:
                    rows.append(img)
        else:
            rows = db.pending_images(self.task_id)
        if not rows:
            self.log.emit(self.task_id, "warn", "没有待下载的图片")
            return {"done": 0, "failed": 0, "skipped": 0}

        db.update_task(self.task_id, status="downloading")
        self.state.emit(self.task_id, "downloading")
        self.log.emit(self.task_id, "info", f"开始下载 {len(rows)} 张图片（并发 {self.settings.get('max_concurrent')}）")
        self.save_dir.mkdir(parents=True, exist_ok=True)

        engine = DownloadEngine(
            self.settings,
            self.save_dir,
            on_image_done=self._on_image_done,
            on_bytes=self._tick,
            should_stop=self._should_stop,
            wait_if_paused=self._wait_if_paused,
            duplicate_of=self._duplicate_of,
            on_log=lambda lvl, msg: self.log.emit(self.task_id, lvl, msg),
        )
        try:
            summary = engine.download_batch(rows)
        finally:
            engine.close()
        total = len(rows)
        self.log.emit(
            self.task_id,
            "info" if summary["failed"] == 0 else "warn",
            f"下载结束：成功 {summary['done']} / 失败 {summary['failed']} / 跳过 {summary['skipped']}（共 {total}）",
        )
        self._emit_progress()
        if self.settings.get("ai_auto"):
            self._auto_classify()
        return summary

    def _auto_classify(self) -> None:
        """下载完成后自动识别：远程 AI 优先，失败回退本地规则。"""
        try:
            from .analysis import ImageAnalyzer

            rows = [
                r for r in db.list_images(task_id=self.task_id, status="done")
                if not r.get("ai_category")
            ][:500]
            if not rows:
                return
            analyzer = ImageAnalyzer(self.settings)
            mode = "远程 AI" if analyzer.remote_ready else "本地规则"
            self.log.emit(self.task_id, "info", f"开始自动识别 {len(rows)} 张图片（{mode}）")
            done = 0
            for row in rows:
                if self._should_stop():
                    break
                path = Path(row.get("path") or "")
                if not path.exists():
                    continue
                res = analyzer.analyze(path, row.get("url", ""), row.get("page_url", ""))
                db.update_image_ai(
                    int(row["id"]),
                    category=res.category,
                    keywords=", ".join(res.keywords),
                    desc=res.description,
                    score=res.score,
                    phash=res.phash,
                )
                try:
                    from .semantic import quality_metrics, visual_embedding

                    q = quality_metrics(path)
                    db.update_quality(
                        int(row["id"]), float(q.get("score") or 0),
                        float(q.get("blur") or 0), bool(q.get("is_hd")),
                    )
                    blob = visual_embedding(path)
                    if blob:
                        db.set_embedding(int(row["id"]), blob)
                except Exception:
                    pass
                updated = db.get_image(int(row["id"]))
                if updated:
                    self.image_updated.emit(int(row["id"]), updated)
                done += 1
            self.log.emit(self.task_id, "info", f"自动识别完成：{done} 张")
        except Exception as exc:
            self.log.emit(self.task_id, "warn", f"自动识别失败：{exc}")

    def _duplicate_of(self, sha1: str, image_id: int) -> Optional[str]:
        if not self.settings.get("filter_duplicate", True) or not sha1:
            return None
        row = db.find_duplicate(sha1, image_id)
        if row and row.get("path") and Path(row["path"]).exists():
            return row["path"]
        return None

    def _on_image_done(self, image_id: int, status: str, res: Dict[str, Any]) -> None:
        fields: Dict[str, Any] = {
            "status": status,
            "error": (res.get("error") or "")[:500],
            "path": res.get("path") or "",
            "size": int(res.get("size") or 0),
            "width": int(res.get("width") or 0),
            "height": int(res.get("height") or 0),
            "fmt": res.get("fmt") or "",
            "sha1": res.get("sha1") or "",
            "filename": res.get("filename") or "",
        }
        if status == "done":
            fields["finished_at"] = now_str()
            db.bump_daily(downloaded=1, nbytes=int(res.get("size") or 0))
            try:
                from .semantic import quality_metrics, visual_embedding

                path = Path(res.get("path") or "")
                if path.exists():
                    q = quality_metrics(path)
                    fields.update(
                        quality_score=float(q.get("score") or 0),
                        blur_score=float(q.get("blur") or 0),
                        is_hd=1 if q.get("is_hd") else 0,
                    )
                    blob = visual_embedding(path)
                    if blob:
                        db.set_embedding(image_id, blob)
            except Exception:
                pass
        elif status == "failed":
            db.bump_daily(failed=1)
        if status == "pending":
            fields["status"] = "pending"
        try:
            db.update_image(image_id, **fields)
            row = db.get_image(image_id)
            if row:
                self.image_updated.emit(image_id, row)
        except Exception:
            pass

    def _end(self, status: str, summary: Dict[str, Any], error: str = "") -> None:
        counts = db.refresh_task_counts(self.task_id)
        db.update_task(self.task_id, status=status, speed=0)
        task = db.get_task(self.task_id) or {}
        db.add_history(
            task_id=self.task_id,
            name=task.get("name", ""),
            url=task.get("url", ""),
            total=counts["total"],
            done=counts["done"],
            failed=counts["failed"],
            status=status,
            started_at=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._started_at)),
            finished_at=now_str(),
        )
        self.state.emit(self.task_id, status)
        self.progress.emit(
            {
                "task_id": self.task_id,
                "total": counts["total"],
                "done": counts["done"],
                "failed": counts["failed"],
                "skipped": counts["skipped"],
                "speed": 0.0,
                "bytes": self._total_bytes,
                "elapsed": time.time() - self._started_at,
                "status": status,
                "error": error,
            }
        )
        self.finished_task.emit(self.task_id, {**counts, "status": status, "error": error})


class SingleDownloadWorker(QThread):
    """单张 / 少量图片的手动下载。"""

    done = Signal(int, str, str)     # image_id, status, path
    failed = Signal(int, str)

    def __init__(self, rows: List[Dict[str, Any]], settings: Dict[str, Any], save_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.rows = rows
        self.settings = settings
        self.save_dir = Path(save_dir)

    def run(self) -> None:
        engine = DownloadEngine(
            self.settings,
            self.save_dir,
            on_image_done=lambda i, s, r: None,
            on_bytes=lambda n: None,
            should_stop=lambda: False,
            wait_if_paused=lambda: None,
            duplicate_of=None,
        )
        try:
            for row in self.rows:
                res = engine.download_one(row)
                status = res.get("status", "failed")
                if status == "done":
                    db.update_image(
                        row["id"],
                        status="done",
                        path=res.get("path", ""),
                        size=int(res.get("size") or 0),
                        width=int(res.get("width") or 0),
                        height=int(res.get("height") or 0),
                        fmt=res.get("fmt") or "",
                        sha1=res.get("sha1") or "",
                        filename=res.get("filename") or "",
                        error="",
                    )
                    self.done.emit(row["id"], "done", res.get("path", ""))
                else:
                    db.update_image(row["id"], status=status, error=res.get("error", ""))
                    self.failed.emit(row["id"], res.get("error", "下载失败"))
        finally:
            engine.close()
