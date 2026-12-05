"""任务管理器：统一创建、启动、暂停、停止、删除采集任务。"""
from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from ..config import Config
from ..db import db
from .task_worker import SingleDownloadWorker, TaskWorker


class TaskManager(QObject):
    task_state = Signal(int, str)
    progress = Signal(dict)
    images_found = Signal(int, int)
    log = Signal(int, str, str)
    image_updated = Signal(int, dict)
    finished = Signal(int, dict)
    tasks_changed = Signal()
    single_done = Signal(int, str, str)

    def __init__(self, config: Config, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.workers: Dict[int, TaskWorker] = {}
        self.single_workers: List[SingleDownloadWorker] = []
        self._last_progress: Dict[int, Dict[str, Any]] = {}

    # ---------- 创建 ----------
    def default_name(self, url: str) -> str:
        host = urllib.parse.urlsplit(url).netloc or "网页"
        path = urllib.parse.urlsplit(url).path.strip("/")
        tail = path.split("/")[-1].split("?")[0][:20] if path else ""
        base = f"{host}{' · ' + tail if tail else ''}"
        names = {t["name"] for t in db.list_tasks(500)}
        if base not in names:
            return base
        i = 2
        while f"{base} ({i})" in names:
            i += 1
        return f"{base} ({i})"

    def create_task(
        self,
        urls: List[str],
        name: str = "",
        settings: Optional[Dict[str, Any]] = None,
        save_dir: Optional[str] = None,
        depth: int = 0,
    ) -> int:
        urls = [u.strip() for u in urls if u and u.strip()]
        if not urls:
            raise ValueError("请填写网页地址")
        settings = dict(settings or self.config.as_dict())
        name = (name or self.default_name(urls[0])).strip()
        target = Path(save_dir or (self.config.download_dir / name))
        target.mkdir(parents=True, exist_ok=True)
        return db.create_task(name, urls, settings, str(target), depth)

    # ---------- 运行 ----------
    def start(self, task_id: int, mode: str = "full", only_ids: List[int] = None) -> bool:
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            if worker.is_paused:
                worker.resume()
                self.task_state.emit(task_id, "running")
                return True
            return False
        task = db.get_task(task_id)
        if not task:
            return False
        settings = dict(self.config.as_dict())
        settings.update(task.get("options") or {})
        worker = TaskWorker(
            task_id,
            task.get("urls") or [task.get("url", "")],
            settings,
            Path(task.get("save_dir") or self.config.download_dir),
            mode=mode,
            only_ids=only_ids,
        )
        worker.log.connect(self.log)
        worker.state.connect(self.task_state)
        worker.images_found.connect(self.images_found)
        worker.progress.connect(self._on_progress)
        worker.image_updated.connect(self.image_updated)
        worker.finished_task.connect(self._on_finished)
        self.workers[task_id] = worker
        worker.start()
        self.tasks_changed.emit()
        return True

    def _on_progress(self, snap: Dict[str, Any]) -> None:
        self._last_progress[snap.get("task_id", 0)] = snap
        self.progress.emit(snap)

    def _on_finished(self, task_id: int, summary: Dict[str, Any]) -> None:
        self.finished.emit(task_id, summary)
        self.tasks_changed.emit()
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            worker.wait(1000)

    def pause(self, task_id: int) -> None:
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            worker.pause()
            db.update_task(task_id, status="paused")
            self.task_state.emit(task_id, "paused")
            self.tasks_changed.emit()

    def resume(self, task_id: int) -> None:
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            worker.resume()
            db.update_task(task_id, status="downloading")
            self.task_state.emit(task_id, "downloading")
        else:
            self.start(task_id, mode="download")

    def stop(self, task_id: int) -> None:
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            worker.stop()
            worker.wait(2500)
        db.update_task(task_id, status="stopped", speed=0)
        self.task_state.emit(task_id, "stopped")
        self.tasks_changed.emit()

    def delete(self, task_id: int, delete_files: bool = False) -> None:
        worker = self.workers.get(task_id)
        if worker and worker.isRunning():
            worker.stop()
            worker.wait(2500)
        self.workers.pop(task_id, None)
        if delete_files:
            task = db.get_task(task_id) or {}
            folder = Path(task.get("save_dir") or "")
            try:
                root = Path(self.config.download_dir).resolve()
                target = folder.resolve()
                if folder.exists() and str(target).lower().startswith(str(root).lower()):
                    import shutil

                    shutil.rmtree(target, ignore_errors=True)
            except Exception:
                pass
        db.delete_task(task_id)
        self.tasks_changed.emit()

    def download_ids(self, rows: List[Dict[str, Any]], save_dir: Optional[Path] = None) -> None:
        if not rows:
            return
        settings = self.config.as_dict()
        worker = SingleDownloadWorker(rows, settings, save_dir or self.config.download_dir)
        worker.done.connect(self.single_done)
        worker.failed.connect(lambda i, msg: self.single_done.emit(i, "failed", msg))
        worker.finished.connect(lambda: self.single_workers.remove(worker) if worker in self.single_workers else None)
        self.single_workers.append(worker)
        worker.start()

    # ---------- 状态 ----------
    def running_count(self) -> int:
        return sum(1 for w in self.workers.values() if w.isRunning())

    def is_running(self, task_id: int) -> bool:
        w = self.workers.get(task_id)
        return bool(w and w.isRunning())

    def active_progress(self) -> Dict[str, Any]:
        total = done = failed = 0
        speed = 0.0
        for tid, snap in self._last_progress.items():
            w = self.workers.get(tid)
            if not w or not w.isRunning():
                continue
            total += snap.get("total", 0)
            done += snap.get("done", 0)
            failed += snap.get("failed", 0)
            speed += snap.get("speed", 0.0)
        return {"total": total, "done": done, "failed": failed, "speed": speed,
                "tasks": self.running_count()}

    def shutdown(self) -> None:
        for w in list(self.workers.values()):
            try:
                w.stop()
            except Exception:
                pass
        for w in list(self.workers.values()):
            try:
                w.wait(1500)
            except Exception:
                pass
