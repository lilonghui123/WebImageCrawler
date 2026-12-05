"""网络工具：代理连通性测试、出口 IP 查询、速度测试。全部为真实请求。"""
from __future__ import annotations

import time
from typing import Any, Dict

import requests

from ..crawler.fetcher import build_session


def test_connection(settings: Dict[str, Any], url: str = "https://www.bing.com/") -> Dict[str, Any]:
    """用当前代理/UA/Cookie 配置访问测试地址，返回状态、耗时与错误。"""
    result: Dict[str, Any] = {"ok": False, "ms": 0, "status": 0, "url": url, "error": ""}
    session = build_session(settings)
    try:
        start = time.monotonic()
        resp = session.get(url, timeout=int(settings.get("timeout") or 15), allow_redirects=True)
        result["ms"] = int((time.monotonic() - start) * 1000)
        result["status"] = resp.status_code
        result["ok"] = 200 <= resp.status_code < 400
        if not result["ok"]:
            result["error"] = f"HTTP {resp.status_code}"
    except Exception as exc:
        result["error"] = str(exc)[:200]
    finally:
        session.close()
    return result


def outbound_ip(settings: Dict[str, Any]) -> Dict[str, Any]:
    """查询当前出口 IP（用于确认代理是否生效）。"""
    info: Dict[str, Any] = {"ok": False, "ip": "", "error": ""}
    session = build_session(settings)
    try:
        resp = session.get("https://api.ipify.org?format=json", timeout=12)
        resp.raise_for_status()
        info["ip"] = str(resp.json().get("ip") or "")
        info["ok"] = bool(info["ip"])
    except Exception as exc:
        info["error"] = str(exc)[:200]
    finally:
        session.close()
    return info


def proxy_from_fields(kind: str, host: str, port: str, user: str = "", password: str = "") -> str:
    """把界面上的代理字段拼成标准 URL，供 requests / Playwright 共用。"""
    host = (host or "").strip()
    if not host:
        return ""
    if "://" in host:
        return host
    port = str(port or "").strip()
    auth = ""
    if user:
        auth = user + (f":{password}" if password else "") + "@"
    scheme = "socks5" if (kind or "").lower().startswith("socks") else "http"
    return f"{scheme}://{auth}{host}{':' + port if port else ''}"
