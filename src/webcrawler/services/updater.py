"""自动更新检查：读取 GitHub Release，比较版本号，不做静默安装。"""
from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Dict


def _ver_tuple(text: str) -> tuple:
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def check_update(repo: str, current: str, timeout: int = 12) -> Dict[str, Any]:
    """返回 {ok, latest, url, notes, has_update, error}。网络失败时 ok=False。"""
    result: Dict[str, Any] = {
        "ok": False, "latest": "", "url": "", "notes": "", "has_update": False, "error": "",
    }
    if not repo:
        result["error"] = "未配置更新仓库"
        return result
    api = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        req = urllib.request.Request(api, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "WebImageCrawler-Updater",
        })
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = str(data.get("tag_name") or "").lstrip("vV")
        result["latest"] = tag
        result["url"] = str(data.get("html_url") or "")
        result["notes"] = str(data.get("body") or "")[:2000]
        result["ok"] = bool(tag)
        result["has_update"] = bool(tag) and _ver_tuple(tag) > _ver_tuple(current)
    except Exception as exc:
        result["error"] = str(exc)[:200]
    return result
