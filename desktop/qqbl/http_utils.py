"""Small JSON client and health probes for loopback upstream services."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .errors import UpstreamError


def local_opener() -> urllib.request.OpenerDirector:
    # Bypass system proxies for localhost calls.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request_json(
    base_url: str,
    method: str,
    path: str,
    payload: Any = None,
    token: str | None = None,
    timeout: float = 20.0,
) -> Any:
    data = None
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=data,
        headers=headers,
        method=method,
    )
    opener = local_opener()
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:
            raw = ""
        message = _error_message(raw) or f"HTTP {exc.code}"
        raise UpstreamError(message, status=exc.code) from None
    except urllib.error.URLError as exc:
        raise UpstreamError(f"连接服务失败：{exc.reason}") from None
    except (TimeoutError, OSError) as exc:
        raise UpstreamError("连接服务超时或失败") from exc
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _error_message(raw: str) -> str:
    try:
        body = json.loads(raw)
    except ValueError:
        return raw.strip()[:300]
    if isinstance(body, dict):
        for key in ("message", "detail", "error", "msg"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:300]
            if isinstance(value, dict):
                nested = value.get("message") or value.get("detail")
                if isinstance(nested, str):
                    return nested.strip()[:300]
    return ""


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def http_probe(port: int, host: str = "127.0.0.1", timeout: float = 1.2) -> bool:
    """True when an HTTP server answers (any non-5xx status counts)."""
    url = f"http://{host}:{int(port)}/"
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "QQBotsLauncher"})
    try:
        with local_opener().open(request, timeout=timeout) as response:
            response.read(64)
            return 100 <= response.status < 500
    except urllib.error.HTTPError as exc:
        return 100 <= exc.code < 500
    except (urllib.error.URLError, OSError, ValueError):
        return False


def encode_path_segment(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")
