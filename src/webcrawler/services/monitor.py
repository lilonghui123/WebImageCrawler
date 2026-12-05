"""网络监控：线程安全的请求/流量/失败计数与最近事件，供网络监控页读取。"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Dict, List


class NetworkMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self._requests = 0
        self._failed = 0
        self._bytes = 0
        self._events: deque = deque(maxlen=300)
        self._started = time.time()

    def begin(self, url: str, kind: str = "page") -> float:
        with self._lock:
            self._active += 1
            self._requests += 1
        return time.time()

    def end(self, url: str, started: float, ok: bool = True, nbytes: int = 0,
            kind: str = "page", note: str = "") -> None:
        elapsed = max(time.time() - started, 0.001)
        with self._lock:
            self._active = max(0, self._active - 1)
            self._bytes += max(0, int(nbytes))
            if not ok:
                self._failed += 1
            if len(self._events) >= 300:
                self._events.popleft()
            self._events.appendleft({
                "time": time.strftime("%H:%M:%S"),
                "url": (url or "")[:160],
                "kind": kind,
                "ok": bool(ok),
                "ms": round(elapsed * 1000, 1),
                "bytes": int(nbytes),
                "note": note[:120],
            })

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            span = max(time.time() - self._started, 1.0)
            return {
                "active": self._active,
                "requests": self._requests,
                "failed": self._failed,
                "bytes": self._bytes,
                "avg_speed": self._bytes / span,
                "uptime": span,
                "events": list(self._events)[:120],
            }


monitor = NetworkMonitor()
