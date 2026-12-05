"""自动化工作流：采集 → 筛选 → 去重 → AI 分类 → 下载 → 归档，支持定时执行。

工作流配置结构（workflows.config）：
{
  "urls": ["https://example.com/gallery"],
  "save_dir": "",
  "steps": ["extract", "filter", "dedupe", "ai", "download", "archive"],
  "options": {"render_js": false, "depth": 0, "pagination": true,
               "min_width": 300, "min_height": 300, "ai_enabled": false},
  "archive": "category"           # category / site / date
}
"""
from __future__ import annotations

import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from ..db import db
from .analysis import ImageAnalyzer, best_of, group_similar


def parse_schedule(schedule: str) -> Optional[timedelta]:
    """把 interval 表达式转成间隔；daily:HH:MM 与 manual 返回 None。"""
    schedule = (schedule or "manual").strip().lower()
    if schedule in ("manual", "", "手动"):
        return None
    try:
        if schedule.endswith("m"):
            return timedelta(minutes=int(schedule[:-1]))
        if schedule.endswith("h"):
            return timedelta(hours=int(schedule[:-1]))
        if schedule.endswith("d"):
            return timedelta(days=int(schedule[:-1]))
    except ValueError:
        return None
    return None


def next_run_time(schedule: str, base: Optional[datetime] = None) -> str:
    """计算下次执行时间，返回 'YYYY-MM-DD HH:MM:SS'；无法计算返回空串。"""
    base = base or datetime.now()
    schedule = (schedule or "manual").strip().lower()
    if schedule.startswith("daily:"):
        try:
            hh, mm = schedule.split(":", 1)[1].split(":")
            target = base.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
            if target <= base:
                target += timedelta(days=1)
            return target.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
    delta = parse_schedule(schedule)
    if delta is None:
        return ""
    return (base + delta).strftime("%Y-%m-%d %H:%M:%S")


class PostProcessWorker(QThread):
    """下载完成后的 AI 分类 / 相似去重 / 自动归档，全部在后台线程执行。"""

    log = Signal(str, str)
    done = Signal(int, dict)      # task_id, summary

    def __init__(self, task_id: int, settings: Any, steps: List[str], archive: str = "category") -> None:
        super().__init__()
        self.task_id = task_id
        self.settings = settings
        self.steps = steps
        self.archive = archive or "category"

    def run(self) -> None:
        summary = {"ai": 0, "dupes": 0, "archived": 0, "errors": 0}
        try:
            if "ai" in self.steps:
                summary["ai"] = self._classify()
            if "dedupe" in self.steps:
                summary["dupes"] = self._dedupe()
            if "archive" in self.steps:
                summary["archived"] = self._archive()
        except Exception as exc:
            summary["errors"] += 1
            self.log.emit("error", f"后处理失败：{exc}")
        self.done.emit(self.task_id, summary)

    def _rows(self) -> List[Dict[str, Any]]:
        return db.list_images(task_id=self.task_id, status="done")

    def _classify(self) -> int:
        rows = [r for r in self._rows() if r.get("path") and not r.get("ai_category")]
        if not rows:
            return 0
        analyzer = ImageAnalyzer(self.settings)
        mode = "远程 AI" if analyzer.remote_ready else "本地规则"
        self.log.emit("info", f"AI 分类开始：{len(rows)} 张（{mode}）")
        count = 0
        for row in rows:
            path = Path(row["path"])
            if not path.exists():
                continue
            res = analyzer.analyze(path, row.get("url", ""), row.get("page_url", ""))
            db.update_image_ai(
                int(row["id"]), res.category, ", ".join(res.keywords),
                res.description, res.score, res.phash,
            )
            count += 1
        self.log.emit("info", f"AI 分类完成：{count} 张")
        return count

    def _dedupe(self) -> int:
        rows = db.list_hashed(20000)
        self.log.emit("info", f"相似图检测：{len(rows)} 张已哈希图片")
        threshold = int(self.settings.get("similar_threshold") or 6)
        removed = 0
        for group in group_similar(rows, threshold):
            keep = best_of(group)
            for row in group:
                if row["id"] == keep["id"]:
                    continue
                db.update_image(int(row["id"]), status="skipped", error="相似图片（工作流去重）")
                removed += 1
        if removed:
            self.log.emit("info", f"相似去重：标记 {removed} 张重复图片")
        return removed

    def _archive(self) -> int:
        rows = self._rows()
        moved = 0
        for row in rows:
            src = Path(row.get("path") or "")
            if not src.exists():
                continue
            base = src.parent
            if self.archive == "site":
                folder = base / (row.get("page_url") or "").split("//")[-1].split("/")[0].replace(":", "_")
            elif self.archive == "date":
                folder = base / (row.get("created_at") or time.strftime("%Y-%m-%d"))[:10]
            else:
                folder = base / (row.get("ai_category") or "未分类")
            if folder.resolve() == src.parent.resolve():
                continue
            try:
                folder.mkdir(parents=True, exist_ok=True)
                dest = folder / src.name
                idx = 1
                while dest.exists():
                    dest = folder / f"{src.stem} ({idx}){src.suffix}"
                    idx += 1
                shutil.move(str(src), str(dest))
                db.update_image(int(row["id"]), path=str(dest), filename=dest.name)
                moved += 1
            except Exception:
                continue
        if moved:
            self.log.emit("info", f"自动归档：移动 {moved} 个文件")
        return moved


class AutomationService(QObject):
    """工作流调度：手动执行 + 定时执行，与 UI 解耦。"""

    log = Signal(str, str)
    changed = Signal()
    workflow_started = Signal(int)
    workflow_finished = Signal(int, dict)

    def __init__(self, config: Any, manager: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.manager = manager
        self._tasks: Dict[int, Dict[str, Any]] = {}
        self._post: List[PostProcessWorker] = []
        self._running: set = set()
        self._timer = QTimer(self)
        self._timer.setInterval(30000)
        self._timer.timeout.connect(self.tick)
        self.manager.finished.connect(self._on_task_finished)

    def start(self) -> None:
        self._timer.start()
        self.tick()

    def stop(self) -> None:
        self._timer.stop()

    # ---------- 执行 ----------
    def run_workflow(self, wf_id: int) -> bool:
        wf = db.get_workflow(wf_id)
        if not wf:
            return False
        if wf_id in self._running:
            self.log.emit("warn", f"工作流「{wf['name']}」正在执行中")
            return False
        cfg = wf.get("config") or {}
        urls = [u for u in (cfg.get("urls") or []) if str(u).strip()]
        if not urls:
            self.log.emit("error", f"工作流「{wf['name']}」没有配置网址")
            return False
        steps = [s for s in (cfg.get("steps") or []) if isinstance(s, str)]
        options = dict(cfg.get("options") or {})
        settings = self.config.as_dict()
        settings.update(options)
        save_dir = cfg.get("save_dir") or str(self.config.download_dir / wf["name"])
        try:
            task_id = self.manager.create_task(urls, name=f"{wf['name']} · {time.strftime('%m-%d %H:%M')}",
                                               settings=settings, save_dir=save_dir)
            db.update_task(task_id, kind="workflow", workflow_id=wf_id)
        except Exception as exc:
            self.log.emit("error", f"创建工作流任务失败：{exc}")
            return False
        self._tasks[task_id] = {"wf_id": wf_id, "steps": steps,
                                "archive": cfg.get("archive") or "category",
                                "settings": settings}
        self._running.add(wf_id)
        mode = "full" if "extract" in steps or not steps else "download"
        self.log.emit("info", f"工作流「{wf['name']}」开始执行（任务 #{task_id}，模式 {mode}）")
        self.manager.start(task_id, mode=mode)
        db.update_workflow(wf_id, last_run=time.strftime("%Y-%m-%d %H:%M:%S"),
                           next_run=next_run_time(wf.get("schedule") or "manual"))
        self.workflow_started.emit(wf_id)
        self.changed.emit()
        return True

    def _on_task_finished(self, task_id: int, summary: Dict[str, Any]) -> None:
        info = self._tasks.pop(task_id, None)
        if not info:
            return
        wf_id = info["wf_id"]
        steps = info["steps"]
        post_steps = [s for s in ("ai", "dedupe", "archive") if s in steps]
        if post_steps and int(summary.get("done") or 0) > 0:
            worker = PostProcessWorker(task_id, info["settings"], post_steps, info["archive"])
            worker.log.connect(self.log)
            worker.done.connect(lambda tid, res, wid=wf_id: self._on_post_done(wid, tid, res))
            self._post.append(worker)
            worker.start()
        else:
            self._finish(wf_id, summary)

    def _on_post_done(self, wf_id: int, task_id: int, result: Dict[str, Any]) -> None:
        self._post = [w for w in self._post if w.isRunning()]
        self.log.emit(
            "info",
            f"工作流后处理完成：分类 {result.get('ai', 0)} 张，去重 {result.get('dupes', 0)} 张，"
            f"归档 {result.get('archived', 0)} 个文件",
        )
        self._finish(wf_id, result)

    def _finish(self, wf_id: int, summary: Dict[str, Any]) -> None:
        self._running.discard(wf_id)
        self.workflow_finished.emit(wf_id, summary)
        self.changed.emit()

    # ---------- 调度 ----------
    def tick(self) -> None:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        for wf in db.list_workflows():
            if not wf.get("enabled"):
                continue
            schedule = wf.get("schedule") or "manual"
            if schedule in ("manual", ""):
                continue
            next_run = wf.get("next_run") or ""
            if not next_run:
                db.update_workflow(wf["id"], next_run=next_run_time(schedule))
                continue
            if next_run <= now:
                self.log.emit("info", f"定时触发工作流「{wf['name']}」")
                self.run_workflow(wf["id"])
                db.update_workflow(wf["id"], next_run=next_run_time(schedule))

    def shutdown(self) -> None:
        self._timer.stop()
        for w in list(self._post):
            try:
                w.wait(2000)
            except Exception:
                pass
