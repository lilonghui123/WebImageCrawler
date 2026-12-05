"""图片管理服务：重命名、删除、移动、导出、去重、本地库扫描。"""
from __future__ import annotations

import hashlib
import os
import shutil
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from ..db import db
from ..crawler.downloader import safe_filename

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg", ".avif", ".ico"}


def sha1_file(path: Path, chunk: int = 256 * 1024) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def unique_target(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    i = 1
    while True:
        i += 1
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand


@dataclass
class OpResult:
    ok: int = 0
    failed: int = 0
    messages: List[str] = None

    def __post_init__(self) -> None:
        if self.messages is None:
            self.messages = []


class ImageStore:
    """对已下载图片做批量文件操作，并同步数据库。"""

    @staticmethod
    def rename(rows: List[Dict], pattern: str = "{name}") -> OpResult:
        """按规则重命名：支持 {name} {index} {date} {fmt} {w} {h}。"""
        res = OpResult()
        for idx, row in enumerate(rows, start=1):
            src = Path(row.get("path") or "")
            if not src.exists():
                res.failed += 1
                res.messages.append(f"文件不存在：{src}")
                continue
            stem = src.stem
            new_stem = (
                pattern.replace("{name}", stem)
                .replace("{index}", f"{idx:03d}")
                .replace("{date}", time.strftime("%Y%m%d"))
                .replace("{fmt}", src.suffix.lstrip("."))
                .replace("{w}", str(row.get("width") or 0))
                .replace("{h}", str(row.get("height") or 0))
            )
            new_stem = safe_filename(new_stem, stem)
            dest = unique_target(src.with_name(new_stem + src.suffix))
            try:
                src.rename(dest)
                db.update_image(row["id"], path=str(dest), filename=dest.name)
                res.ok += 1
            except Exception as exc:
                res.failed += 1
                res.messages.append(f"{src.name}: {exc}")
        return res

    @staticmethod
    def delete(rows: List[Dict], remove_file: bool = True) -> OpResult:
        res = OpResult()
        ids = []
        for row in rows:
            if remove_file and row.get("path"):
                p = Path(row["path"])
                try:
                    if p.exists():
                        p.unlink()
                except Exception as exc:
                    res.messages.append(f"{p.name}: {exc}")
                    res.failed += 1
                    continue
            ids.append(row["id"])
            res.ok += 1
        db.delete_images(ids)
        return res

    @staticmethod
    def move(rows: List[Dict], target_dir: Path) -> OpResult:
        res = OpResult()
        target_dir.mkdir(parents=True, exist_ok=True)
        for row in rows:
            src = Path(row.get("path") or "")
            if not src.exists():
                res.failed += 1
                continue
            dest = unique_target(target_dir / src.name)
            try:
                shutil.move(str(src), str(dest))
                db.update_image(row["id"], path=str(dest), filename=dest.name)
                res.ok += 1
            except Exception as exc:
                res.failed += 1
                res.messages.append(f"{src.name}: {exc}")
        return res

    @staticmethod
    def export(rows: List[Dict], target_dir: Path, make_zip: bool = False) -> Tuple[OpResult, str]:
        res = OpResult()
        target_dir.mkdir(parents=True, exist_ok=True)
        files: List[Path] = []
        for row in rows:
            src = Path(row.get("path") or "")
            if not src.exists():
                res.failed += 1
                continue
            dest = unique_target(target_dir / src.name)
            try:
                shutil.copy2(src, dest)
                files.append(dest)
                res.ok += 1
            except Exception as exc:
                res.failed += 1
                res.messages.append(f"{src.name}: {exc}")
        zip_path = ""
        if make_zip and files:
            zip_path = str(target_dir / f"图片导出_{time.strftime('%Y%m%d_%H%M%S')}.zip")
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in files:
                    zf.write(f, f.name)
        return res, zip_path

    @staticmethod
    def dedupe(rows: List[Dict]) -> Tuple[OpResult, int]:
        """按内容哈希去重，保留最早的一张，删除其余文件与记录。"""
        res = OpResult()
        seen: Dict[str, Dict] = {}
        duplicates: List[Dict] = []
        for row in rows:
            p = Path(row.get("path") or "")
            if not p.exists():
                continue
            sha = row.get("sha1") or ""
            if not sha:
                try:
                    sha = sha1_file(p)
                except Exception:
                    continue
            if sha in seen:
                duplicates.append(row)
            else:
                seen[sha] = row
        if duplicates:
            out = ImageStore.delete(duplicates, remove_file=True)
            res.ok = out.ok
            res.failed = out.failed
        return res, len(duplicates)

    @staticmethod
    def scan_folder(folder: Path, task_id: int = 0) -> Tuple[int, int]:
        """把本地文件夹中的图片登记进图片库，返回 (新增, 跳过)。"""
        added = skipped = 0
        if not folder.exists():
            return 0, 0
        items = []
        for p in folder.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
                continue
            try:
                size = p.stat().st_size
                sha = sha1_file(p)
            except Exception:
                skipped += 1
                continue
            w = h = 0
            fmt = p.suffix.lower().lstrip(".")
            if fmt != "svg":
                try:
                    from PIL import Image

                    with Image.open(p) as im:
                        w, h = im.size
                except Exception:
                    pass
            items.append(
                {
                    "task_id": -1 if not task_id else task_id,
                    "url": "file:///" + str(p).replace("\\", "/"),
                    "filename": p.name,
                    "status": "done",
                    "width": w,
                    "height": h,
                    "fmt": fmt,
                }
            )
            added += 1
        if items:
            db.add_images(task_id or -1, items)
        return added, skipped

    @staticmethod
    def disk_usage(folder: Path) -> Tuple[int, int]:
        total, count = 0, 0
        if not folder.exists():
            return 0, 0
        for p in folder.rglob("*"):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                try:
                    total += p.stat().st_size
                    count += 1
                except Exception:
                    pass
        return total, count
