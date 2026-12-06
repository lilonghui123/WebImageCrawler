"""V2 功能集成测试：十页导航、批量下载、AI 识别、资源库批处理、自动化工作流。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="wic_v2ui_"))
os.environ["APPDATA"] = str(TMP)
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from webcrawler.config import Config  # noqa: E402
from webcrawler.db import db  # noqa: E402
from webcrawler.services.workflow import AutomationService, next_run_time  # noqa: E402
from webcrawler.ui.main_window import (  # noqa: E402
    MainWindow, NAV_ITEMS, PAGE_AI, PAGE_BATCH, PAGE_BROWSER, PAGE_LIBRARY,
)
from webcrawler.ui.theme import COLORS, qss  # noqa: E402

SITE = BASE / "tests" / "site"
results = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def translate_path(self, path):
        return str(SITE / path.split("?")[0].lstrip("/"))


def wait_until(pred, app, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.05)
    return False


def main() -> int:
    srv = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(qss(COLORS["accent"]))
    cfg = Config(TMP / "config.json")
    cfg.update({"download_dir": str(TMP / "downloads"), "max_concurrent": 4, "delay": 0,
                "timeout": 8, "retries": 1, "render_js": False, "pagination": False,
                "filter_duplicate": True, "verify_integrity": True, "ai_enabled": False})
    win = MainWindow(cfg)
    win.show()
    app.processEvents()

    check("导航 12 项", len(NAV_ITEMS) == 12)
    check("页面 17 个", len(win.pages) == 17, str(len(win.pages)))
    check("Edge 浏览器位于左侧栏", win.browser_nav.isCheckable() and win.browser_nav.text().strip() == "内置 Edge 浏览器")
    win.switch_page(PAGE_BROWSER)
    app.processEvents()
    check("Edge 浏览器可切换且左侧高亮", win.stack.currentIndex() == PAGE_BROWSER and win.browser_nav.isChecked())
    win.switch_page(0)
    app.processEvents()
    win.automation.stop()  # 测试中手动触发，避免定时干扰

    # ---------- 1. 批量下载 ----------
    win.switch_page(PAGE_BATCH)
    page = win.batch
    urls = [f"http://127.0.0.1:8765/images/photo1.jpg",
            f"http://127.0.0.1:8765/images/photo2.png",
            f"http://127.0.0.1:8765/images/photo3.webp"]
    page.url_input.setPlainText("\n".join(urls))
    check("地址计数", page.count_label.text().startswith("3"), page.count_label.text())
    page.start_download()
    ok = wait_until(lambda: page.task_id is not None and win.manager.running_count() == 0
                    and (db.get_task(page.task_id) or {}).get("status") in ("done", "error", "stopped"),
                    app, 60)
    task = db.get_task(page.task_id) or {}
    files = [p for p in (TMP / "downloads").rglob("*") if p.is_file()]
    check("批量下载完成", ok and task.get("done", 0) == 3, f"done={task.get('done')} files={len(files)}")
    check("批量下载真实落盘", len(files) >= 3, str(len(files)))

    # ---------- 2. AI 识别（本地规则） ----------
    win.switch_page(PAGE_AI)
    ai = win.ai_page
    ai.start_analyze(only_new=True)
    ok = wait_until(lambda: ai._worker is not None and not ai._worker.isRunning(), app, 90)
    rows = db.list_images_ext(status="done", limit=100)
    classified = [r for r in rows if r.get("ai_category")]
    check("AI 识别完成", ok and len(classified) >= 3, f"classified={len(classified)}")
    check("识别生成关键词", any(r.get("ai_keywords") for r in classified))
    check("识别生成指纹", any(r.get("phash") for r in classified))

    # ---------- 3. 资源库转换格式 ----------
    win.switch_page(PAGE_LIBRARY)
    lib = win.library
    target = next((r for r in classified if not r["path"].lower().endswith(".webp")), classified[0])
    before = target["path"]
    lib._run("convert", [target], fmt="webp", quality=85)
    ok = wait_until(lambda: lib._worker is not None and not lib._worker.isRunning(), app, 60)
    after = db.get_image(target["id"]) or {}
    check("批量转换格式", ok and lib._worker.failed == 0
          and str(after.get("path", "")).lower().endswith(".webp"),
          f"{Path(before).name} -> {Path(after.get('path','')).name}")
    check("转换文件存在", Path(after.get("path", "")).exists())

    # ---------- 4. 自动化工作流 ----------
    wf_id = db.add_workflow("集成测试流程", {
        "urls": ["http://127.0.0.1:8765/index.html"],
        "save_dir": str(TMP / "wf_out"),
        "steps": ["extract", "filter", "ai", "download", "archive"],
        "options": {"render_js": False, "pagination": False, "depth": 0},
        "archive": "category",
    }, "manual")
    finished = {}
    win.automation.workflow_finished.connect(lambda wid, res: finished.update({"id": wid, "res": res}))
    started = win.automation.run_workflow(wf_id)
    ok = wait_until(lambda: bool(finished), app, 120)
    check("工作流启动", started)
    check("工作流完成", ok, str(finished.get("res", {})))
    wf_task = next((t for t in db.list_tasks(20) if t.get("workflow_id") == wf_id), None)
    check("工作流创建任务", bool(wf_task), str(wf_task and wf_task["id"]))
    if wf_task:
        rows = db.list_images(task_id=wf_task["id"], status="done")
        archived = [r for r in rows if r.get("path") and Path(r["path"]).parent.name
                    in ("人物", "动物", "风景", "建筑", "商品", "插画", "其他", "未分类")]
        check("工作流下载图片", len(rows) >= 3, f"done={len(rows)}")
        check("工作流自动归档", len(archived) >= 1, f"archived={len(archived)}")
        check("工作流自动识别", any(r.get("ai_category") for r in rows))

    check("定时表达式", next_run_time("daily:03:00").endswith("03:00:00"), next_run_time("daily:03:00"))
    check("每 30 分钟", bool(next_run_time("30m")))

    win.close()
    srv.shutdown()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} PASSED")
    shutil.rmtree(TMP, ignore_errors=True)
    if failed:
        print("FAILED:", [f[0] for f in failed])
        return 1
    print("V2 UI INTEGRATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
