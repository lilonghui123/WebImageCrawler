"""SQLite 数据层：任务、图片、历史记录。

采用单连接 + 线程锁（WAL 模式），可被 UI 线程与工作线程安全共享。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    urls        TEXT DEFAULT '[]',
    status      TEXT DEFAULT 'pending',
    depth       INTEGER DEFAULT 0,
    total       INTEGER DEFAULT 0,
    done        INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    skipped     INTEGER DEFAULT 0,
    pages       INTEGER DEFAULT 0,
    speed       REAL DEFAULT 0,
    options     TEXT DEFAULT '{}',
    save_dir    TEXT DEFAULT '',
    created_at  TEXT DEFAULT '',
    updated_at  TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS images (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    url         TEXT NOT NULL,
    filename    TEXT DEFAULT '',
    path        TEXT DEFAULT '',
    status      TEXT DEFAULT 'pending',
    size        INTEGER DEFAULT 0,
    width       INTEGER DEFAULT 0,
    height      INTEGER DEFAULT 0,
    fmt         TEXT DEFAULT '',
    error       TEXT DEFAULT '',
    sha1        TEXT DEFAULT '',
    page_url    TEXT DEFAULT '',
    referer     TEXT DEFAULT '',
    created_at  TEXT DEFAULT '',
    UNIQUE(task_id, url)
);

CREATE INDEX IF NOT EXISTS idx_images_task ON images(task_id);
CREATE INDEX IF NOT EXISTS idx_images_status ON images(task_id, status);
CREATE INDEX IF NOT EXISTS idx_images_sha1 ON images(sha1);

CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER DEFAULT 0,
    name        TEXT DEFAULT '',
    url         TEXT DEFAULT '',
    total       INTEGER DEFAULT 0,
    done        INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    status      TEXT DEFAULT 'done',
    started_at  TEXT DEFAULT '',
    finished_at TEXT DEFAULT ''
);
"""


def now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class Database:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # ---------------- 通用 ----------------
    def _exec(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: Iterable[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, tuple(params)).fetchall())

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # ---------------- 任务 ----------------
    def create_task(
        self,
        name: str,
        urls: List[str],
        options: Dict[str, Any],
        save_dir: str = "",
        depth: int = 0,
    ) -> int:
        ts = now_str()
        cur = self._exec(
            "INSERT INTO tasks(name,url,urls,status,depth,options,save_dir,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                name,
                urls[0] if urls else "",
                json.dumps(urls, ensure_ascii=False),
                "pending",
                depth,
                json.dumps(options, ensure_ascii=False),
                save_dir,
                ts,
                ts,
            ),
        )
        return int(cur.lastrowid)

    def update_task(self, task_id: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_str()
        keys = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE tasks SET {keys} WHERE id=?", [*fields.values(), task_id])

    def get_task(self, task_id: int) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM tasks WHERE id=?", (task_id,))
        return self._task_row(rows[0]) if rows else None

    def list_tasks(self, limit: int = 200) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))
        return [self._task_row(r) for r in rows]

    @staticmethod
    def _task_row(r: sqlite3.Row) -> Dict[str, Any]:
        d = dict(r)
        try:
            d["urls"] = json.loads(d.get("urls") or "[]")
        except Exception:
            d["urls"] = [d.get("url", "")]
        try:
            d["options"] = json.loads(d.get("options") or "{}")
        except Exception:
            d["options"] = {}
        return d

    def delete_task(self, task_id: int) -> None:
        self._exec("DELETE FROM images WHERE task_id=?", (task_id,))
        self._exec("DELETE FROM tasks WHERE id=?", (task_id,))

    def reset_task_images(self, task_id: int) -> None:
        self._exec(
            "UPDATE images SET status='pending', error='' WHERE task_id=?", (task_id,)
        )

    def refresh_task_counts(self, task_id: int) -> Dict[str, int]:
        rows = self._query(
            "SELECT status, COUNT(*) c FROM images WHERE task_id=? GROUP BY status",
            (task_id,),
        )
        counts = {r["status"]: r["c"] for r in rows}
        total = sum(counts.values())
        done = counts.get("done", 0)
        failed = counts.get("failed", 0)
        skipped = counts.get("skipped", 0)
        self._exec(
            "UPDATE tasks SET total=?, done=?, failed=?, skipped=?, updated_at=? WHERE id=?",
            (total, done, failed, skipped, now_str(), task_id),
        )
        return {"total": total, "done": done, "failed": failed, "skipped": skipped}

    # ---------------- 图片 ----------------
    def add_images(self, task_id: int, items: List[Dict[str, Any]]) -> int:
        if not items:
            return 0
        ts = now_str()
        payload = []
        for it in items:
            payload.append(
                (
                    task_id,
                    it.get("url", ""),
                    it.get("filename", ""),
                    it.get("status", "pending"),
                    int(it.get("width") or 0),
                    int(it.get("height") or 0),
                    it.get("fmt", ""),
                    it.get("page_url", ""),
                    it.get("referer", ""),
                    ts,
                )
            )
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO images(task_id,url,filename,status,width,height,fmt,page_url,referer,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                payload,
            )
            self._conn.commit()
            return int(self._conn.total_changes - before)

    def update_image(self, image_id: int, **fields: Any) -> None:
        if not fields:
            return
        keys = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE images SET {keys} WHERE id=?", [*fields.values(), image_id])

    def get_image(self, image_id: int) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM images WHERE id=?", (image_id,))
        return dict(rows[0]) if rows else None

    def list_images(
        self,
        task_id: Optional[int] = None,
        status: Optional[str] = None,
        fmt: Optional[str] = None,
        keyword: str = "",
        order: str = "id ASC",
        limit: int = 100000,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM images WHERE 1=1"
        params: List[Any] = []
        if task_id is not None:
            sql += " AND task_id=?"
            params.append(task_id)
        if status:
            sql += " AND status=?"
            params.append(status)
        if fmt:
            sql += " AND lower(fmt)=?"
            params.append(fmt.lower())
        if keyword:
            sql += " AND (url LIKE ? OR filename LIKE ?)"
            params += [f"%{keyword}%", f"%{keyword}%"]
        sql += f" ORDER BY {order} LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self._query(sql, params)]

    def pending_images(self, task_id: int) -> List[Dict[str, Any]]:
        return [
            dict(r)
            for r in self._query(
                "SELECT * FROM images WHERE task_id=? AND status IN ('pending','failed') ORDER BY id",
                (task_id,),
            )
        ]

    def find_by_sha1(self, sha1: str, exclude_task: int = -1) -> Optional[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM images WHERE sha1=? AND task_id<>? AND status='done' LIMIT 1",
            (sha1, exclude_task),
        )
        return dict(rows[0]) if rows else None

    def find_duplicate(self, sha1: str, exclude_image_id: int) -> Optional[Dict[str, Any]]:
        """跨任务与任务内查找相同内容的已下载图片。"""
        if not sha1:
            return None
        rows = self._query(
            "SELECT * FROM images WHERE sha1=? AND id<>? AND status='done' LIMIT 1",
            (sha1, exclude_image_id),
        )
        return dict(rows[0]) if rows else None

    def delete_images(self, ids: List[int]) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        self._exec(f"DELETE FROM images WHERE id IN ({marks})", ids)

    def clear_task_images(self, task_id: int) -> None:
        self._exec("DELETE FROM images WHERE task_id=?", (task_id,))

    def stats(self) -> Dict[str, int]:
        rows = self._query("SELECT status, COUNT(*) c FROM images GROUP BY status")
        counts = {r["status"]: r["c"] for r in rows}
        return {
            "total": sum(counts.values()),
            "done": counts.get("done", 0),
            "pending": counts.get("pending", 0),
            "failed": counts.get("failed", 0),
        }

    # ---------------- 历史 ----------------
    def add_history(self, **kw: Any) -> int:
        cur = self._exec(
            "INSERT INTO history(task_id,name,url,total,done,failed,status,started_at,finished_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                kw.get("task_id", 0),
                kw.get("name", ""),
                kw.get("url", ""),
                kw.get("total", 0),
                kw.get("done", 0),
                kw.get("failed", 0),
                kw.get("status", "done"),
                kw.get("started_at", now_str()),
                kw.get("finished_at", now_str()),
            ),
        )
        return int(cur.lastrowid)

    def list_history(self, limit: int = 300) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def delete_history(self, hid: int) -> None:
        self._exec("DELETE FROM history WHERE id=?", (hid,))

    def clear_history(self) -> None:
        self._exec("DELETE FROM history")


db = Database()
