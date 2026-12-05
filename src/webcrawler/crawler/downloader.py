"""并发图片下载引擎：断点续传、失败重试、限速、真实进度、图片校验与去重。"""
from __future__ import annotations

import hashlib
import io
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from .fetcher import RateLimiter, build_session

INVALID_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
CHUNK = 64 * 1024


class SpeedLimiter:
    """全局下载限速（KB/s），所有线程共享一个令牌桶。"""

    def __init__(self, kb_per_sec: float) -> None:
        self.rate = max(0.0, float(kb_per_sec or 0)) * 1024
        self._lock = threading.Lock()
        self._next = time.monotonic()

    def consume(self, nbytes: int) -> None:
        if self.rate <= 0 or nbytes <= 0:
            return
        with self._lock:
            now = time.monotonic()
            if self._next < now:
                self._next = now
            self._next += nbytes / self.rate
            wait = self._next - now
        if wait > 0:
            time.sleep(min(wait, 2.0))


def safe_filename(name: str, default: str = "image") -> str:
    name = (name or "").strip()
    name = urllib.parse.unquote(name)
    name = INVALID_CHARS.sub("_", name).strip(" .")
    if not name:
        name = default
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 6:
            name = stem[:100] + "." + ext
        else:
            name = name[:120]
    return name


def filename_from_url(url: str, fallback: str = "image") -> str:
    path = urllib.parse.urlsplit(url).path
    base = urllib.parse.unquote(path.rsplit("/", 1)[-1])
    if not base or "." not in base:
        return fallback
    return safe_filename(base, fallback)


def human_size(num: float) -> str:
    if num < 1024:
        return f"{num:.0f} B"
    for unit in ("KB", "MB", "GB"):
        num /= 1024.0
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}"
    return f"{num:.1f} GB"


class ImageProbe:
    """校验图片并读取尺寸/格式；无法识别则视为无效图片。"""

    @staticmethod
    def probe(data: bytes) -> Optional[Dict[str, Any]]:
        if not data:
            return None
        head = data[:512].lstrip()
        if head[:1] == b"<":
            low = data[:8192].lower()
            if b"<svg" in low:
                return ImageProbe._probe_svg(data)
            return None  # HTML 错误页
        try:
            from PIL import Image

            with Image.open(io.BytesIO(data)) as im:
                fmt = (im.format or "").lower()
                w, h = im.size
                if fmt == "jpeg":
                    fmt = "jpg"
                if w <= 0 or h <= 0:
                    return None
                return {"width": int(w), "height": int(h), "fmt": fmt}
        except Exception:
            return None

    @staticmethod
    def _probe_svg(data: bytes) -> Optional[Dict[str, Any]]:
        text = data[:8192].decode("utf-8", errors="ignore")
        w = h = 0
        m = re.search(r'width\s*=\s*["\']([\d.]+)', text)
        if m:
            w = int(float(m.group(1)))
        m = re.search(r'height\s*=\s*["\']([\d.]+)', text)
        if m:
            h = int(float(m.group(1)))
        if not (w and h):
            m = re.search(r'viewBox\s*=\s*["\']([\d.\s,-]+)', text)
            if m:
                nums = re.split(r"[\s,]+", m.group(1).strip())
                if len(nums) == 4:
                    try:
                        w, h = int(float(nums[2])), int(float(nums[3]))
                    except Exception:
                        pass
        return {"width": max(w, 0), "height": max(h, 0), "fmt": "svg"}


class DownloadEngine:
    def __init__(
        self,
        settings: Dict[str, Any],
        target_dir: Path,
        on_image_done: Callable[[int, str, Dict[str, Any]], None],
        on_bytes: Callable[[int], None],
        should_stop: Callable[[], bool],
        wait_if_paused: Callable[[], None],
        duplicate_of: Optional[Callable[[str, int], Optional[str]]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.settings = settings
        self.target_dir = Path(target_dir)
        self.on_image_done = on_image_done
        self.on_bytes = on_bytes
        self.should_stop = should_stop
        self.wait_if_paused = wait_if_paused
        self.duplicate_of = duplicate_of
        self.on_log = on_log or (lambda level, msg: None)

        self.max_workers = max(1, int(settings.get("max_concurrent") or 8))
        self.timeout = int(settings.get("timeout") or 15)
        self.retries = max(0, int(settings.get("retries") or 3))
        self.limiter = RateLimiter(settings.get("rate_limit") or 0)
        self.min_width = int(settings.get("min_width") or 0)
        self.min_height = int(settings.get("min_height") or 0)
        self.min_size = int(settings.get("min_size_kb") or 0) * 1024
        self.allowed_formats = {f.lower() for f in (settings.get("formats") or [])}
        self.classify = settings.get("classify_mode") or "format"
        self._local = threading.local()
        self._sessions: List[requests.Session] = []
        self._lock = threading.Lock()
        self._reserved: set = set()
        self._hashes: Dict[str, str] = {}
        self._dedupe = bool(settings.get("filter_duplicate", True))
        self.limiter_speed = SpeedLimiter(settings.get("speed_limit") or 0)
        self.verify_integrity = bool(settings.get("verify_integrity", True))
        self.perceptual = bool(settings.get("perceptual_dedupe", False))
        self.similar_threshold = int(settings.get("similar_threshold") or 6)
        self._phashes: List[tuple] = []

    # ---------- 会话 ----------
    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is None:
            s = build_session(self.settings)
            s.headers["Accept"] = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
            s.headers["Accept-Encoding"] = "identity"
            self._local.session = s
            with self._lock:
                self._sessions.append(s)
        return s

    # ---------- 目标路径 ----------
    def _dest_dir(self, url: str, fmt: str, page_url: str) -> Path:
        base = self.target_dir
        if self.classify == "format":
            base = base / (fmt or "other")
        elif self.classify == "site":
            host = urllib.parse.urlsplit(page_url or url).netloc or "site"
            base = base / safe_filename(host)
        elif self.classify == "date":
            base = base / time.strftime("%Y-%m-%d")
        try:
            base.mkdir(parents=True, exist_ok=True)
        except Exception:
            base = self.target_dir
        return base

    def _unique_path(self, folder: Path, name: str) -> Path:
        path = folder / name
        stem, suffix = path.stem, path.suffix
        idx = 1
        with self._lock:
            while path.exists() or str(path).lower() in self._reserved:
                idx += 1
                path = folder / f"{stem} ({idx}){suffix}"
            self._reserved.add(str(path).lower())
        return path

    # ---------- 单个下载 ----------
    def download_one(self, item: Dict[str, Any]) -> Dict[str, Any]:
        image_id = int(item["id"])
        original_url = (item.get("original_url") or "").strip()
        thumb_url = (item.get("thumb_url") or "").strip()
        url = original_url or item["url"]
        result: Dict[str, Any] = {
            "id": image_id, "status": "failed", "error": "", "bytes": 0,
            "url": url, "fmt": item.get("fmt") or "", "path": "",
        }
        referer = item.get("referer") or item.get("page_url") or ""
        headers = {"Referer": referer} if referer else {}
        base_name = safe_filename(item.get("filename") or "", "")
        if not base_name:
            base_name = filename_from_url(url, f"image_{image_id}")
        if not Path(base_name).suffix:
            base_name += "." + ("jpg" if not result["fmt"] else result["fmt"])
        if not Path(base_name).suffix:
            base_name += ".jpg"

        parts_dir = self.target_dir / ".parts"
        try:
            parts_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            parts_dir = self.target_dir
        tmp_path = parts_dir / f"{image_id}_{base_name}.part"

        last_error = ""
        for attempt in range(self.retries + 1):
            if self.should_stop():
                return {**result, "status": "pending", "error": "已停止"}
            self.wait_if_paused()
            try:
                self.limiter.acquire()
                existing = tmp_path.stat().st_size if tmp_path.exists() else 0
                req_headers = dict(headers)
                if existing > 0:
                    req_headers["Range"] = f"bytes={existing}-"
                resp = self._session().get(
                    url, headers=req_headers, timeout=self.timeout, stream=True, allow_redirects=True
                )
                if resp.status_code == 416 and existing > 0:
                    return self._finalize(result, tmp_path, base_name, item)
                if resp.status_code not in (200, 206):
                    raise requests.HTTPError(f"HTTP {resp.status_code}")
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" in ctype:
                    raise ValueError("返回内容为 HTML，不是有效图片")

                if resp.status_code == 206 and existing > 0:
                    mode = "ab"
                else:
                    existing = 0
                    mode = "wb"
                hasher = hashlib.sha1()
                if mode == "ab" and tmp_path.exists():
                    with open(tmp_path, "rb") as f:
                        while True:
                            chunk = f.read(CHUNK * 8)
                            if not chunk:
                                break
                            hasher.update(chunk)
                written = existing
                with open(tmp_path, mode) as f:
                    for chunk in resp.iter_content(CHUNK):
                        if self.should_stop():
                            return {**result, "status": "pending", "error": "已停止", "bytes": written}
                        if not chunk:
                            continue
                        f.write(chunk)
                        hasher.update(chunk)
                        written += len(chunk)
                        result["bytes"] = written
                        self.limiter_speed.consume(len(chunk))
                        self.on_bytes(len(chunk))
                if tmp_path.stat().st_size <= 0:
                    raise IOError("下载内容为空")
                result["sha1"] = hasher.hexdigest()
                return self._finalize(result, tmp_path, base_name, item)
            except Exception as exc:
                last_error = (str(exc) or exc.__class__.__name__)[:200]
                if self.should_stop():
                    break
                # 原图失败时回退缩略图，避免整张丢失
                if thumb_url and url != thumb_url:
                    url = thumb_url
                    result["url"] = url
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    continue
                time.sleep(min(0.8 * (attempt + 1), 3.0))
        result["error"] = last_error or "下载失败"
        if not self.should_stop():
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        return result

    def _finalize(self, result: Dict[str, Any], tmp_path: Path, base_name: str, item: Dict[str, Any]) -> Dict[str, Any]:
        try:
            data = tmp_path.read_bytes()
        except Exception as exc:
            return {**result, "status": "failed", "error": f"读取临时文件失败：{exc}"}
        probes = ImageProbe.probe(data)
        if probes is None:
            tmp_path.unlink(missing_ok=True)
            return {**result, "status": "failed", "error": "不是有效的图片文件"}
        if self.verify_integrity and probes["fmt"] != "svg":
            try:
                from PIL import Image

                with Image.open(io.BytesIO(data)) as im:
                    im.verify()
                with Image.open(io.BytesIO(data)) as im:
                    im.load()  # 完整解码，能发现截断的 JPEG/PNG
            except Exception as exc:
                tmp_path.unlink(missing_ok=True)
                return {**result, "status": "failed", "error": f"图片损坏或不完整：{str(exc)[:120]}"}
        fmt = (probes["fmt"] or "").lower()
        result.update({"width": probes["width"], "height": probes["height"], "fmt": fmt})
        result.setdefault("sha1", hashlib.sha1(data).hexdigest())

        if self.allowed_formats and fmt and fmt not in self.allowed_formats:
            tmp_path.unlink(missing_ok=True)
            return {**result, "status": "skipped", "error": f"格式被过滤（{fmt}）"}
        if self.min_size and len(data) < self.min_size:
            tmp_path.unlink(missing_ok=True)
            return {**result, "status": "skipped", "error": "文件大小低于阈值"}
        w, h = int(probes["width"]), int(probes["height"])
        if (self.min_width and 0 < w < self.min_width) or (self.min_height and 0 < h < self.min_height):
            tmp_path.unlink(missing_ok=True)
            return {**result, "status": "skipped", "error": f"尺寸过小（{w}×{h}）"}
        if self.settings.get("hd_only") and w and h and not (w >= 1920 or h >= 1080):
            tmp_path.unlink(missing_ok=True)
            return {**result, "status": "skipped", "error": f"非高清，已跳过（{w}×{h}）"}

        if self.duplicate_of and result.get("sha1"):
            dup = self.duplicate_of(result["sha1"], int(result["id"]))
            if dup:
                tmp_path.unlink(missing_ok=True)
                return {**result, "status": "skipped", "error": "重复图片", "path": dup}

        sha = result.get("sha1") or ""
        if self._dedupe and sha:
            with self._lock:
                if sha in self._hashes:
                    existing = self._hashes[sha]
                    tmp_path.unlink(missing_ok=True)
                    if existing:
                        return {**result, "status": "skipped", "error": "重复图片（同批次）", "path": existing}
                    return {**result, "status": "skipped", "error": "重复图片（同批次）"}
                self._hashes[sha] = ""

        # 感知哈希去重：内容不同但画面高度相似的图片只保留先到的一张
        phash = ""
        if self.perceptual and fmt != "svg":
            try:
                from ..services.analysis import dhash as _dhash, hamming as _hamming

                phash = _dhash(tmp_path)
                if phash:
                    with self._lock:
                        for old_hash, old_path in self._phashes:
                            if _hamming(phash, old_hash) <= self.similar_threshold:
                                tmp_path.unlink(missing_ok=True)
                                return {
                                    **result,
                                    "status": "skipped",
                                    "error": f"相似图片（汉明距离≤{self.similar_threshold}）",
                                    "path": old_path,
                                }
                        self._phashes.append((phash, ""))
            except Exception:
                pass

        ext = "jpg" if fmt in ("jpeg", "jpg") else (fmt or "jpg")
        stem = Path(base_name).stem
        name = safe_filename(f"{stem}.{ext}", f"image_{result['id']}.{ext}")
        folder = self._dest_dir(result["url"], fmt, item.get("page_url") or "")
        dest = self._unique_path(folder, name)
        try:
            tmp_path.replace(dest)
        except Exception:
            try:
                dest.write_bytes(data)
                tmp_path.unlink(missing_ok=True)
            except Exception as exc:
                with self._lock:
                    self._hashes.pop(sha, None)
                return {**result, "status": "failed", "error": f"写入失败：{exc}"}
        with self._lock:
            self._reserved.discard(str(dest).lower())
            if sha:
                self._hashes[sha] = str(dest)
            if phash:
                for idx, (old_hash, old_path) in enumerate(self._phashes):
                    if old_hash == phash and not old_path:
                        self._phashes[idx] = (phash, str(dest))
                        break
                else:
                    self._phashes.append((phash, str(dest)))
        return {
            **result,
            "status": "done",
            "error": "",
            "path": str(dest),
            "size": len(data),
            "filename": name,
        }

    # ---------- 批量 ----------
    def download_batch(self, items: List[Dict[str, Any]]) -> Dict[str, int]:
        summary = {"done": 0, "failed": 0, "skipped": 0, "cancelled": 0}
        if not items:
            return summary
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="dl") as pool:
            futures = {pool.submit(self.download_one, it): it for it in items}
            try:
                for fut in as_completed(futures):
                    if self.should_stop():
                        break
                    try:
                        res = fut.result()
                    except Exception as exc:
                        res = {"id": futures[fut]["id"], "status": "failed", "error": str(exc)[:200]}
                    status = res.get("status", "failed")
                    if status == "done":
                        summary["done"] += 1
                    elif status == "skipped":
                        summary["skipped"] += 1
                    elif status == "pending":
                        summary["cancelled"] += 1
                    else:
                        summary["failed"] += 1
                    try:
                        self.on_image_done(res["id"], status, res)
                    except Exception:
                        pass
            finally:
                for f in futures:
                    f.cancel()
        return summary

    def close(self) -> None:
        with self._lock:
            for s in self._sessions:
                try:
                    s.close()
                except Exception:
                    pass
            self._sessions.clear()
