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

SCHEMA_VERSION = 2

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

CREATE TABLE IF NOT EXISTS site_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    domain      TEXT DEFAULT '',
    config      TEXT DEFAULT '{}',
    use_count   INTEGER DEFAULT 0,
    created_at  TEXT DEFAULT '',
    updated_at  TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS workflows (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    config      TEXT DEFAULT '{}',
    schedule    TEXT DEFAULT 'manual',
    enabled     INTEGER DEFAULT 1,
    last_run    TEXT DEFAULT '',
    next_run    TEXT DEFAULT '',
    created_at  TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS daily_stats (
    day         TEXT PRIMARY KEY,
    pages       INTEGER DEFAULT 0,
    found       INTEGER DEFAULT 0,
    downloaded  INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    bytes       INTEGER DEFAULT 0,
    tasks       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tags (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS image_tags (
    image_id    INTEGER NOT NULL,
    tag_id      INTEGER NOT NULL,
    PRIMARY KEY (image_id, tag_id)
);

CREATE TABLE IF NOT EXISTS app_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT DEFAULT ''
);
"""

# V2 追加列：老库通过 ALTER TABLE 平滑升级
MIGRATION_COLUMNS = {
    "tasks": {
        "kind": "TEXT DEFAULT 'crawl'",
        "rule_id": "INTEGER DEFAULT 0",
        "workflow_id": "INTEGER DEFAULT 0",
        "error": "TEXT DEFAULT ''",
    },
    "images": {
        "phash": "TEXT DEFAULT ''",
        "ai_category": "TEXT DEFAULT ''",
        "ai_keywords": "TEXT DEFAULT ''",
        "ai_desc": "TEXT DEFAULT ''",
        "ai_score": "REAL DEFAULT 0",
        "favorite": "INTEGER DEFAULT 0",
        "tags": "TEXT DEFAULT ''",
        "quality": "TEXT DEFAULT ''",
        "finished_at": "TEXT DEFAULT ''",
    },
}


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
            self._migrate()
            self._conn.commit()

    # ---------------- 迁移 ----------------
    def _columns(self, table: str) -> set:
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {r["name"] for r in rows}

    def _migrate(self) -> None:
        """把 V1 库补齐到 V2：新增列、统计回填、记录版本号。"""
        for table, cols in MIGRATION_COLUMNS.items():
            existing = self._columns(table)
            for name, decl in cols.items():
                if name not in existing:
                    try:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                    except sqlite3.OperationalError:
                        pass
        self._conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        # 一次性把历史数据汇总到 daily_stats，之后的增量由任务线程写入
        row = self._conn.execute(
            "SELECT value FROM app_meta WHERE key='stats_backfill_v2'"
        ).fetchone()
        if row is None:
            self._backfill_daily()
            self._conn.execute(
                "INSERT OR REPLACE INTO app_meta(key,value) VALUES('stats_backfill_v2','1')"
            )

    def _backfill_daily(self) -> None:
        try:
            self._conn.execute(
                "INSERT INTO daily_stats(day,pages) "
                "SELECT substr(created_at,1,10), SUM(pages) FROM tasks "
                "WHERE created_at<>'' GROUP BY substr(created_at,1,10) "
                "ON CONFLICT(day) DO UPDATE SET pages=daily_stats.pages+excluded.pages"
            )
            self._conn.execute(
                "INSERT INTO daily_stats(day,found) "
                "SELECT substr(created_at,1,10), COUNT(*) FROM images "
                "WHERE created_at<>'' GROUP BY substr(created_at,1,10) "
                "ON CONFLICT(day) DO UPDATE SET found=daily_stats.found+excluded.found"
            )
            self._conn.execute(
                "INSERT INTO daily_stats(day,downloaded,bytes) "
                "SELECT substr(COALESCE(NULLIF(finished_at,''),created_at),1,10), COUNT(*), SUM(size) "
                "FROM images WHERE status='done' GROUP BY 1 "
                "ON CONFLICT(day) DO UPDATE SET "
                "downloaded=daily_stats.downloaded+excluded.downloaded,"
                "bytes=daily_stats.bytes+excluded.bytes"
            )
        except sqlite3.Error:
            pass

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

    # ---------------- V2 统计 ----------------
    def bump_daily(
        self,
        pages: int = 0,
        found: int = 0,
        downloaded: int = 0,
        failed: int = 0,
        nbytes: int = 0,
        tasks: int = 0,
        day: Optional[str] = None,
    ) -> None:
        if not any((pages, found, downloaded, failed, nbytes, tasks)):
            return
        day = day or time.strftime("%Y-%m-%d")
        self._exec(
            "INSERT INTO daily_stats(day,pages,found,downloaded,failed,bytes,tasks)"
            " VALUES(?,?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET"
            " pages=pages+excluded.pages, found=found+excluded.found,"
            " downloaded=downloaded+excluded.downloaded, failed=failed+excluded.failed,"
            " bytes=bytes+excluded.bytes, tasks=tasks+excluded.tasks",
            (day, pages, found, downloaded, failed, nbytes, tasks),
        )

    def daily_stats(self, days: int = 14) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM daily_stats ORDER BY day DESC LIMIT ?", (days,)
        )
        return [dict(r) for r in reversed(rows)]

    def today(self) -> Dict[str, int]:
        rows = self._query("SELECT * FROM daily_stats WHERE day=?", (time.strftime("%Y-%m-%d"),))
        if rows:
            d = dict(rows[0])
            return {k: int(d.get(k) or 0) for k in ("pages", "found", "downloaded", "failed", "bytes", "tasks")}
        return {"pages": 0, "found": 0, "downloaded": 0, "failed": 0, "bytes": 0, "tasks": 0}

    def totals(self) -> Dict[str, int]:
        row = self._query(
            "SELECT (SELECT COALESCE(SUM(pages),0) FROM tasks) pages,"
            " (SELECT COUNT(*) FROM images) found,"
            " (SELECT COUNT(*) FROM images WHERE status='done') downloaded,"
            " (SELECT COALESCE(SUM(size),0) FROM images WHERE status='done') bytes,"
            " (SELECT COUNT(*) FROM tasks) tasks"
        )
        d = dict(row[0]) if row else {}
        return {k: int(d.get(k) or 0) for k in ("pages", "found", "downloaded", "bytes", "tasks")}

    def format_counts(self) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT lower(fmt) fmt, COUNT(*) c FROM images WHERE status='done'"
            " AND fmt<>'' GROUP BY lower(fmt) ORDER BY c DESC"
        )
        return [dict(r) for r in rows]

    def category_counts(self) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT COALESCE(NULLIF(ai_category,''),'未分类') cat, COUNT(*) c FROM images"
            " GROUP BY cat ORDER BY c DESC"
        )
        return [dict(r) for r in rows]

    def success_rate(self) -> Dict[str, float]:
        row = self._query(
            "SELECT SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) ok,"
            " SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) bad FROM images"
        )
        d = dict(row[0]) if row else {}
        ok, bad = int(d.get("ok") or 0), int(d.get("bad") or 0)
        total = ok + bad
        return {"ok": ok, "failed": bad, "rate": (ok / total * 100.0) if total else 0.0}

    def set_meta(self, key: str, value: str) -> None:
        self._exec("INSERT OR REPLACE INTO app_meta(key,value) VALUES(?,?)", (key, value))

    def get_meta(self, key: str, default: str = "") -> str:
        rows = self._query("SELECT value FROM app_meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    # ---------------- V2 图片扩展 ----------------
    def update_image_ai(
        self,
        image_id: int,
        category: str = "",
        keywords: str = "",
        desc: str = "",
        score: float = 0.0,
        phash: str = "",
    ) -> None:
        fields: Dict[str, Any] = {
            "ai_category": category,
            "ai_keywords": keywords,
            "ai_desc": desc,
            "ai_score": float(score or 0),
        }
        if phash:
            fields["phash"] = phash
        self.update_image(image_id, **fields)

    def set_phash(self, image_id: int, phash: str) -> None:
        self._exec("UPDATE images SET phash=? WHERE id=?", (phash, image_id))

    def list_unhashed(self, limit: int = 2000) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM images WHERE status='done' AND path<>'' AND (phash IS NULL OR phash='')"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def list_unclassified(self, limit: int = 2000) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM images WHERE status='done' AND path<>'' AND (ai_category IS NULL OR ai_category='')"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def list_hashed(self, limit: int = 5000) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT id,path,phash,size,width,height,task_id FROM images"
            " WHERE status='done' AND phash<>'' ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def set_favorite(self, ids: List[int], value: bool = True) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        self._exec(f"UPDATE images SET favorite=? WHERE id IN ({marks})", [1 if value else 0, *ids])

    def set_tags(self, ids: List[int], tags: str) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        self._exec(f"UPDATE images SET tags=? WHERE id IN ({marks})", [tags, *ids])
        for tag in [t.strip() for t in tags.split(",") if t.strip()]:
            self._exec("INSERT OR IGNORE INTO tags(name) VALUES(?)", (tag,))
            row = self._query("SELECT id FROM tags WHERE name=?", (tag,))
            if row:
                tid = row[0]["id"]
                for i in ids:
                    self._exec(
                        "INSERT OR IGNORE INTO image_tags(image_id,tag_id) VALUES(?,?)", (i, tid)
                    )

    def list_tags(self) -> List[str]:
        return [r["name"] for r in self._query("SELECT name FROM tags ORDER BY name")]

    def list_images_ext(
        self,
        task_id: Optional[int] = None,
        status: Optional[str] = None,
        fmt: Optional[str] = None,
        category: str = "",
        favorite: Optional[bool] = None,
        tag: str = "",
        keyword: str = "",
        order: str = "id DESC",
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
        if category:
            sql += " AND ai_category=?"
            params.append(category)
        if favorite is not None:
            sql += " AND favorite=?"
            params.append(1 if favorite else 0)
        if tag:
            sql += " AND (','||tags||',') LIKE ?"
            params.append(f"%,{tag},%")
        if keyword:
            sql += " AND (url LIKE ? OR filename LIKE ? OR ai_keywords LIKE ? OR ai_desc LIKE ?)"
            params += [f"%{keyword}%"] * 4
        sql += f" ORDER BY {order} LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self._query(sql, params)]

    # ---------------- V2 站点规则 ----------------
    def add_rule(self, name: str, domain: str, config: Dict[str, Any]) -> int:
        ts = now_str()
        cur = self._exec(
            "INSERT INTO site_rules(name,domain,config,created_at,updated_at) VALUES(?,?,?,?,?)",
            (name, domain, json.dumps(config, ensure_ascii=False), ts, ts),
        )
        return int(cur.lastrowid)

    def update_rule(self, rule_id: int, **fields: Any) -> None:
        if not fields:
            return
        if "config" in fields and not isinstance(fields["config"], str):
            fields["config"] = json.dumps(fields["config"], ensure_ascii=False)
        fields["updated_at"] = now_str()
        keys = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE site_rules SET {keys} WHERE id=?", [*fields.values(), rule_id])

    def delete_rule(self, rule_id: int) -> None:
        self._exec("DELETE FROM site_rules WHERE id=?", (rule_id,))

    def list_rules(self) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM site_rules ORDER BY id DESC")
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["config"] = json.loads(d.get("config") or "{}")
            except Exception:
                d["config"] = {}
            out.append(d)
        return out

    def get_rule(self, rule_id: int) -> Optional[Dict[str, Any]]:
        rows = self._query("SELECT * FROM site_rules WHERE id=?", (rule_id,))
        if not rows:
            return None
        d = dict(rows[0])
        try:
            d["config"] = json.loads(d.get("config") or "{}")
        except Exception:
            d["config"] = {}
        return d

    def match_rule(self, url: str) -> Optional[Dict[str, Any]]:
        host = url.split("//", 1)[-1].split("/", 1)[0].lower().lstrip("www.")
        for rule in self.list_rules():
            domain = (rule.get("domain") or "").lower().lstrip("www.")
            if domain and (host == domain or host.endswith("." + domain)):
                return rule
        return None

    def touch_rule(self, rule_id: int) -> None:
        self._exec("UPDATE site_rules SET use_count=use_count+1 WHERE id=?", (rule_id,))

    # ---------------- V2 自动化 ----------------
    def add_workflow(self, name: str, config: Dict[str, Any], schedule: str = "manual") -> int:
        cur = self._exec(
            "INSERT INTO workflows(name,config,schedule,enabled,created_at) VALUES(?,?,?,1,?)",
            (name, json.dumps(config, ensure_ascii=False), schedule, now_str()),
        )
        return int(cur.lastrowid)

    def update_workflow(self, wf_id: int, **fields: Any) -> None:
        if not fields:
            return
        if "config" in fields and not isinstance(fields["config"], str):
            fields["config"] = json.dumps(fields["config"], ensure_ascii=False)
        keys = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE workflows SET {keys} WHERE id=?", [*fields.values(), wf_id])

    def delete_workflow(self, wf_id: int) -> None:
        self._exec("DELETE FROM workflows WHERE id=?", (wf_id,))

    def list_workflows(self) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM workflows ORDER BY id DESC")
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["config"] = json.loads(d.get("config") or "{}")
            except Exception:
                d["config"] = {}
            out.append(d)
        return out

    def get_workflow(self, wf_id: int) -> Optional[Dict[str, Any]]:
        for wf in self.list_workflows():
            if wf["id"] == wf_id:
                return wf
        return None

    # ---------------- V2 备份 ----------------
    def backup_to(self, dest: Path) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn.commit()
            target = sqlite3.connect(str(dest))
            try:
                self._conn.backup(target)
            finally:
                target.close()
        return dest


db = Database()
