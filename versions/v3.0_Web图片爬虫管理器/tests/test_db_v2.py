"""V2 数据层测试：V1 库升级、统计回填、规则/自动化/标签/备份。"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

V1_SCHEMA = """
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, url TEXT NOT NULL,
    urls TEXT DEFAULT '[]', status TEXT DEFAULT 'pending', depth INTEGER DEFAULT 0,
    total INTEGER DEFAULT 0, done INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
    skipped INTEGER DEFAULT 0, pages INTEGER DEFAULT 0, speed REAL DEFAULT 0,
    options TEXT DEFAULT '{}', save_dir TEXT DEFAULT '', created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);
CREATE TABLE images (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, url TEXT NOT NULL,
    filename TEXT DEFAULT '', path TEXT DEFAULT '', status TEXT DEFAULT 'pending',
    size INTEGER DEFAULT 0, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0,
    fmt TEXT DEFAULT '', error TEXT DEFAULT '', sha1 TEXT DEFAULT '',
    page_url TEXT DEFAULT '', referer TEXT DEFAULT '', created_at TEXT DEFAULT '',
    UNIQUE(task_id,url)
);
CREATE TABLE history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER DEFAULT 0, name TEXT DEFAULT '',
    url TEXT DEFAULT '', total INTEGER DEFAULT 0, done INTEGER DEFAULT 0,
    failed INTEGER DEFAULT 0, status TEXT DEFAULT 'done', started_at TEXT DEFAULT '',
    finished_at TEXT DEFAULT ''
);
"""


def check(name: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wic_db_")) / "v1.db"
    con = sqlite3.connect(str(tmp))
    con.executescript(V1_SCHEMA)
    con.execute(
        "INSERT INTO tasks(name,url,urls,pages,created_at) VALUES('老任务','https://a.com','[\"https://a.com\"]',7,'2026-11-01 10:00:00')"
    )
    con.execute(
        "INSERT INTO images(task_id,url,status,size,fmt,created_at) VALUES(1,'https://a.com/1.jpg','done',2048,'jpg','2026-11-01 10:00:00')"
    )
    con.execute(
        "INSERT INTO images(task_id,url,status,created_at) VALUES(1,'https://a.com/2.jpg','pending','2026-11-02 10:00:00')"
    )
    con.commit()
    con.close()

    from webcrawler.db import Database

    db = Database(tmp)
    cols = {r[1] for r in db._conn.execute("PRAGMA table_info(images)")}
    check("images 新列补齐", {"phash", "ai_category", "favorite", "tags", "finished_at"} <= cols)
    tcols = {r[1] for r in db._conn.execute("PRAGMA table_info(tasks)")}
    check("tasks 新列补齐", {"kind", "rule_id", "workflow_id"} <= tcols)
    check("user_version=3", db._conn.execute("PRAGMA user_version").fetchone()[0] == 3)
    check("V1 图片未丢", len(db.list_images()) == 2)

    daily = {r["day"]: r for r in db.daily_stats(30)}
    check("历史统计回填 pages", daily.get("2026-11-01", {}).get("pages") == 7)
    check("历史统计回填 found", daily.get("2026-11-01", {}).get("found") == 1)
    check("历史统计回填 downloaded", daily.get("2026-11-01", {}).get("downloaded") == 1)

    db.bump_daily(pages=2, found=3, downloaded=1, nbytes=1024)
    check("today 增量", db.today()["pages"] >= 2)
    totals = db.totals()
    check("累计统计", totals["found"] == 2 and totals["downloaded"] == 1 and totals["pages"] == 7)

    rid = db.add_rule("图库A", "picsum.photos", {"depth": 1, "pagination": True})
    check("规则新增", db.get_rule(rid)["config"]["depth"] == 1)
    check("规则域名匹配", (db.match_rule("https://picsum.photos/list?p=1") or {}).get("id") == rid)
    db.update_rule(rid, name="图库A改")
    check("规则更新", db.get_rule(rid)["name"] == "图库A改")
    db.touch_rule(rid)
    check("规则使用计数", db.get_rule(rid)["use_count"] == 1)

    wid = db.add_workflow("流程A", {"urls": ["https://a.com"], "steps": ["extract", "download"]}, "30m")
    check("流程新增", (db.get_workflow(wid) or {}).get("schedule") == "30m")
    db.update_workflow(wid, enabled=0)
    check("流程停用", db.get_workflow(wid)["enabled"] == 0)

    db.update_image_ai(1, "风景", "山,天空", "一张风景图", 0.8, "f0f0f0f0f0f0f0f0")
    row = db.get_image(1)
    check("AI 字段写入", row["ai_category"] == "风景" and row["phash"].startswith("f0"))
    db.set_favorite([1], True)
    check("收藏", db.get_image(1)["favorite"] == 1)
    check("收藏筛选", len(db.list_images_ext(favorite=True)) == 1)
    db.set_tags([1], "山,天空")
    check("标签写入", "山" in db.get_image(1)["tags"] and "山" in db.list_tags())
    check("标签筛选", len(db.list_images_ext(tag="山")) == 1)
    check("分类筛选", len(db.list_images_ext(category="风景")) == 1)

    bak = Path(tempfile.mkdtemp(prefix="wic_bak_")) / "crawler_backup.db"
    db.backup_to(bak)
    check("备份文件", bak.exists() and bak.stat().st_size > 0)
    con = sqlite3.connect(str(bak))
    n = con.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    con.close()
    check("备份内容完整", n == 2)

    db.close()
    print("DB V2 TESTS PASSED")


if __name__ == "__main__":
    main()
