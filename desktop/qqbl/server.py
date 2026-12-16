"""HTTPS API used by the paired phone application.

Every request must come from a private LAN address.  Only the pairing route is
unauthenticated, and it requires a live, one-time code that was delivered
inside a QR code whose TLS certificate fingerprint the phone verified first.
"""

from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import ssl
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

from .devices import valid_device_id
from .errors import ExternalProcessError, LauncherError
from .http_utils import encode_path_segment
from .limiter import FailureLimiter
from .security import random_token


class AppFacade(Protocol):
    paths: Any
    store: Any
    services: Any
    devices: Any
    pairing: Any
    redactor: Any

    def ensure_tls_material(self) -> Any: ...
    def server_host_name(self) -> str: ...
    def service_snapshot(self) -> list[dict[str, Any]]: ...
    def service_action(self, kind: str, action: str, allow_external: bool = False) -> dict[str, Any]: ...
    def service_logs(self, kind: str, tail: int = 200) -> list[str]: ...
    def apk_path(self) -> Path | None: ...
    def log(self, message: str) -> None: ...


def is_lan_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    return bool(address.is_private or address.is_loopback or address.is_link_local)


class _TLSServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], handler, context: ssl.SSLContext, app: AppFacade):
        self.tls_context = context
        self.app = app
        super().__init__(address, handler)

    def get_request(self):  # type: ignore[override]
        connection, address = super().get_request()
        try:
            connection.settimeout(12.0)
            wrapped = self.tls_context.wrap_socket(connection, server_side=True)
            wrapped.settimeout(None)
            return wrapped, address
        except (ssl.SSLError, OSError):
            try:
                connection.close()
            except OSError:
                pass
            raise

    def handle_error(self, request, client_address) -> None:  # noqa: TRY003
        # Connection resets, failed TLS handshakes and scanner traffic are
        # routine here.  Never print them or the request line into the log.
        return


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "QQBotsLauncher"
    sys_version = ""
    protocol_version = "HTTP/1.0"

    # ------------------------------------------------------------------
    @property
    def app(self) -> AppFacade:
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _client_ip(self) -> str:
        return str(self.client_address[0])

    def _allow_client(self) -> bool:
        return is_lan_address(self._client_ip())

    # ------------------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, status: int, payload: dict[str, Any], headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _error(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        self._json(status, {"error": code, "message": message}, headers)

    def _read_json(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length <= 0 or length > 65536:
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _auth(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return False
        token = header[7:].strip()
        if not token or len(token) > 512:
            return False
        try:
            return bool(self.app.devices.verify(token))
        except Exception:
            return False

    # ------------------------------------------------------------------
    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch()

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch()

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch()

    def _dispatch(self) -> None:
        try:
            if not self._allow_client():
                self._error(403, "forbidden", "只允许局域网内的设备访问")
                return
            limiter: FailureLimiter = self.server.limiter  # type: ignore[attr-defined]
            ip = self._client_ip()
            blocked = limiter.blocked_for(ip)
            if blocked:
                self._error(
                    429,
                    "rate_limited",
                    "尝试次数过多，请稍后再试",
                    {"Retry-After": str(blocked)},
                )
                return
            self._route(ip)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            self.app.log("手机接口出现未处理错误（详细信息已隐藏）")
            try:
                self._error(500, "server_error", "电脑端处理失败")
            except Exception:
                pass

    def _route(self, ip: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        parts = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "v1":
            self._error(404, "not_found", "接口不存在")
            return
        route = parts[2:]
        method = self.command
        limiter: FailureLimiter = self.server.limiter  # type: ignore[attr-defined]

        # --- pairing: the only unauthenticated route -----------------
        if route == ["pair"]:
            if method != "POST":
                self._error(405, "method_not_allowed", "只支持 POST")
                return
            body = self._read_json()
            if body is None:
                self._error(400, "validation_error", "请求格式不正确")
                return
            code = body.get("code")
            device_id = body.get("device_id")
            device_name = body.get("device_name")
            if not isinstance(code, str) or not isinstance(device_id, str) or not isinstance(device_name, str):
                self._error(400, "validation_error", "配对信息不完整")
                return
            if not valid_device_id(device_id) or not 1 <= len(device_name) <= 64:
                self._error(400, "validation_error", "设备信息不正确")
                return
            status = self.app.pairing.verify(code)
            if status != "ok":
                limiter.record_failure(ip)
                if status == "unavailable":
                    self._error(403, "pairing_unavailable", "电脑上没有开启配对，请重新生成二维码")
                elif status == "expired":
                    self._error(403, "pairing_expired", "二维码已过期，请重新生成")
                elif status == "exhausted":
                    self._error(403, "pairing_exhausted", "这次配对已失效，请重新生成二维码")
                else:
                    self._error(403, "pairing_invalid", "配对码不正确，请重新扫描二维码")
                return
            token = random_token(32)
            try:
                device = self.app.devices.add(token, device_id, device_name)
            except Exception:
                self.app.log("保存手机配对时失败")
                self._error(500, "server_error", "电脑端保存配对失败")
                return
            limiter.record_success(ip)
            self._json(
                200,
                {
                    "token": token,
                    "device_id": device["device_id"],
                    "name": device["name"],
                    "server": {
                        "name": "QQ Bots Launcher",
                        "version": self._version(),
                        "host_name": self.app.server_host_name(),
                    },
                },
            )
            return

        # --- all remaining routes require a device token -------------
        if not self._auth():
            limiter.record_failure(ip)
            self._error(401, "unauthorized", "连接已失效，请在电脑上重新配对")
            return

        if route == ["info"]:
            if method not in ("GET", "HEAD"):
                self._error(405, "method_not_allowed", "只支持 GET")
                return
            self._json(
                200,
                {
                    "name": "QQ Bots Launcher",
                    "version": self._version(),
                    "host_name": self.app.server_host_name(),
                },
            )
            return

        if route == ["services"]:
            if method not in ("GET", "HEAD"):
                self._error(405, "method_not_allowed", "只支持 GET")
                return
            self._json(200, {"services": self.app.service_snapshot()})
            return

        if len(route) == 3 and route[0] == "services" and route[2] in ("start", "stop", "restart"):
            if method != "POST":
                self._error(405, "method_not_allowed", "只支持 POST")
                return
            kind = route[1]
            action = route[2]
            if kind not in ("astrbot", "snowluma"):
                self._error(404, "not_found", "服务不存在")
                return
            body = self._read_json() or {}
            allow_external = bool(body.get("allow_external", False))
            try:
                result = self.app.service_action(kind, action, allow_external=allow_external)
            except ExternalProcessError as exc:
                self._error(409, "external_confirmation_required", str(exc))
                return
            except LauncherError as exc:
                self._error(409, "service_error", str(exc))
                return
            except Exception:
                self.app.log(f"执行手机服务操作时出错：{kind}/{action}")
                self._error(500, "server_error", "电脑端操作失败")
                return
            self._json(200, result)
            return

        if len(route) == 3 and route[0] == "services" and route[2] == "logs":
            if method not in ("GET", "HEAD"):
                self._error(405, "method_not_allowed", "只支持 GET")
                return
            kind = route[1]
            if kind not in ("astrbot", "snowluma"):
                self._error(404, "not_found", "服务不存在")
                return
            query = urllib.parse.parse_qs(parsed.query)
            try:
                tail = int((query.get("tail") or ["200"])[0])
            except ValueError:
                tail = 200
            tail = max(1, min(tail, 500))
            lines = self.app.service_logs(kind, tail)
            self._json(200, {"lines": lines})
            return

        if route == ["apk"]:
            if method not in ("GET", "HEAD"):
                self._error(405, "method_not_allowed", "只支持 GET")
                return
            path = self.app.apk_path()
            if path is None:
                self._error(404, "apk_unavailable", "电脑端还没有放好手机安装包")
                return
            try:
                file_size = path.stat().st_size
                if file_size > 512 * 1024 * 1024:
                    self._error(404, "apk_unavailable", "手机安装包过大")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Length", str(file_size))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Disposition", 'attachment; filename="QQBotsLauncher.apk"')
                self.end_headers()
                if self.command != "HEAD":
                    with path.open("rb") as handle:
                        while True:
                            chunk = handle.read(1024 * 128)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
            except (OSError, ValueError):
                try:
                    self._error(404, "apk_unavailable", "手机安装包读取失败")
                except Exception:
                    pass
            return

        self._error(404, "not_found", "接口不存在")

    def _version(self) -> str:
        from .version import APP_VERSION

        return APP_VERSION


class LauncherServer:
    def __init__(self, app: AppFacade) -> None:
        self.app = app
        self._lock = threading.RLock()
        self._httpd: _TLSServer | None = None
        self._thread: threading.Thread | None = None
        self._tempdir: tempfile.TemporaryDirectory[str] | None = None
        self._limiter = FailureLimiter()

    @property
    def running(self) -> bool:
        httpd = self._httpd
        thread = self._thread
        return bool(httpd is not None and thread is not None and thread.is_alive())

    @property
    def port(self) -> int:
        return int(self.app.store.get("server_port", 8765))

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            material = self.app.ensure_tls_material()
            port = int(self.app.store.get("server_port", 8765))
            self._cleanup_stale_tls_dirs()
            tempdir = tempfile.TemporaryDirectory(prefix="tls-", dir=self.app.paths.runtime)
            cert_file = Path(tempdir.name) / "server.crt"
            key_file = Path(tempdir.name) / "server.key"
            cert_file.write_text(material.cert_pem, encoding="ascii")
            key_file.write_text(material.key_pem, encoding="ascii")
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(str(cert_file), str(key_file))
            try:
                httpd = _TLSServer(("0.0.0.0", port), ApiHandler, context, self.app)
            except OSError:
                self._remove_tempdir(tempdir)
                raise
            httpd.limiter = self._limiter  # type: ignore[attr-defined]
            httpd.timeout = 0.5  # type: ignore[attr-defined]
            thread = threading.Thread(target=httpd.serve_forever, name="qqbl-api", daemon=True)
            self._httpd = httpd
            self._thread = thread
            self._tempdir = tempdir
            thread.start()
            self.app.log(f"手机接口已在本机端口 {port} 启动（仅局域网）")

    def stop(self) -> None:
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            tempdir = self._tempdir
            self._httpd = None
            self._thread = None
            self._tempdir = None
            if httpd is not None:
                try:
                    httpd.shutdown()
                except Exception:
                    pass
                try:
                    httpd.server_close()
                except Exception:
                    pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=3.0)
            if tempdir is not None:
                self._remove_tempdir(tempdir)

    def restart(self) -> None:
        self.stop()
        self.start()

    def apply_settings(self, enabled: bool) -> None:
        """Start or stop according to current settings; raise OSError on bind error."""
        if enabled:
            if self.running:
                return
            self.start()
        else:
            self.stop()

    @staticmethod
    def _remove_tempdir(tempdir: tempfile.TemporaryDirectory[str]) -> None:
        try:
            tempdir.cleanup()
        except OSError:
            pass

    def _cleanup_stale_tls_dirs(self) -> None:
        runtime: Path = self.app.paths.runtime
        try:
            for child in runtime.glob("tls-*"):
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass

    def cleanup(self) -> None:
        self.stop()
