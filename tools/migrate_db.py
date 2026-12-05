"""V1/V2 → V3 数据库迁移工具。

用法：
    python tools/migrate_db.py --db "%APPDATA%\\WebImageCrawler\\crawler.db"
    python tools/migrate_db.py --db old.db --backup old.backup.db
不带 --db 时迁移当前用户默认数据库；迁移前默认自动备份到同目录 *.backup-v3-时间戳。
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from webcrawler.config import DB_PATH  # noqa: E402
from webcrawler.db import SCHEMA_VERSION, Database  # noqa: E402


def summarize(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        images = conn.execute("SELECT COUNT(*) FROM images").fetchone()[0] if "images" in tables else 0
        tasks = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] if "tasks" in tables else 0
        cols = [r[1] for r in conn.execute("PRAGMA table_info(images)")] if "images" in tables else []
        return {"version": version, "images": images, "tasks": tasks, "columns": cols}
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Web 图片爬虫管理器 V3 数据库迁移")
    parser.add_argument("--db", default=str(DB_PATH), help="待迁移的 crawler.db 路径")
    parser.add_argument("--backup", default="", help="备份文件路径；默认同目录自动生成")
    parser.add_argument("--no-backup", action="store_true", help="不创建备份（不建议）")
    args = parser.parse_args()

    path = Path(args.db).expanduser()
    if not path.exists():
        print(f"[错误] 数据库不存在：{path}")
        return 2
    before = summarize(path)
    print(f"[迁移前] schema v{before['version']} · 图片 {before['images']} · 任务 {before['tasks']}")

    if not args.no_backup:
        backup = Path(args.backup) if args.backup else path.with_name(
            f"{path.stem}.backup-v3-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix or '.db'}"
        )
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        print(f"[备份] {backup}")

    db = Database(path)
    db.close()
    after = summarize(path)
    required = {"original_url", "thumb_url", "domain", "quality_score", "blur_score",
                "is_hd", "embedding", "collected_at", "content_type", "meta"}
    missing = sorted(required - set(after["columns"]))
    print(f"[迁移后] schema v{after['version']} · 图片 {after['images']} · 任务 {after['tasks']}")
    if after["version"] != SCHEMA_VERSION or missing:
        print(f"[失败] 目标版本 {SCHEMA_VERSION}，缺失列：{missing}")
        return 1
    print("[成功] 数据库已升级到 V3，原记录完整保留")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
