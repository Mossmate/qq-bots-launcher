from __future__ import annotations

import http.client
import json
import socket
import ssl
from pathlib import Path

import pytest

from qqbl.devices import DeviceStore
from qqbl.errors import ExternalProcessError, LauncherError
from qqbl.pairing import PairingManager
from qqbl.paths import AppPaths
from qqbl.redaction import DynamicRedactor
from qqbl.security import generate_tls_material
from qqbl.server import LauncherServer, is_lan_address
from qqbl.store import Store


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeApp:
    def __init__(self, tmp_path: Path, port: int) -> None:
        self.paths = AppPaths(tmp_path / "home")
        self.store = Store(self.paths)
        self.store.update_settings({"server_port": port})
        self.services = None
        self.devices = DeviceStore(self.paths.devices_file)
        self.pairing = PairingManager()
        self.redactor = DynamicRedactor()
        self.material = generate_tls_material()
        self.logs: list[str] = []
        self.calls: list[tuple[str, str, bool]] = []
        self.external_kinds: set[str] = set()
        self.last_tail: int | None = None
        self.apk: Path | None = None
        self.snapshot = [
            {
                "id": "astrbot",
                "title": "AstrBot",
                "state": "running",
                "installed": True,
                "ready": True,
                "port": 6185,
                "pid": 1234,
            }
        ]

    def ensure_tls_material(self):
        return self.material

    def server_host_name(self) -> str:
        return "test-pc"

    def service_snapshot(self):
        return self.snapshot

    def service_action(self, kind: str, action: str, allow_external: bool = False):
        self.calls.append((kind, action, allow_external))
        if kind in self.external_kinds and action in ("stop", "restart") and not allow_external:
            raise ExternalProcessError()
        if kind not in ("astrbot", "snowluma"):
            raise LauncherError("服务不存在")
        return {"ok": True, "kind": kind, "action": action}

    def service_logs(self, kind: str, tail: int = 200):
        self.last_tail = tail
        return [f"{kind} line 1", f"{kind} line 2"]

    def apk_path(self):
        return self.apk

    def log(self, message: str) -> None:
        self.logs.append(message)


class ApiClient:
    def __init__(self, port: int) -> None:
        self.port = port
        self.context = ssl._create_unverified_context()

    def request(
        self,
        method: str,
        path: str,
        *,
        payload=None,
        token: str | None = None,
        raw_body: bytes | None = None,
    ):
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=5)
        body = raw_body
        headers = {"Accept": "application/json"}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            response_body = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            data = None
            if response_body:
                try:
                    data = json.loads(response_body.decode("utf-8"))
                except ValueError:
                    data = response_body
            return response.status, response_headers, data, response_body
        finally:
            connection.close()


@pytest.fixture
def server(tmp_path):
    port = _free_port()
    app = FakeApp(tmp_path, port)
    instance = LauncherServer(app)
    instance.start()
    client = ApiClient(port)
    try:
        yield app, client, instance
    finally:
        instance.stop()


def _pair(app: FakeApp, client: ApiClient, device_id: str = "test-device-001") -> str:
    session = app.pairing.start()
    status, _, data, _ = client.request(
        "POST",
        "/api/v1/pair",
        payload={"code": session.code, "device_id": device_id, "device_name": "测试手机"},
    )
    assert status == 200, data
    return data["token"]


def test_pairing_is_one_time_and_token_is_not_persisted(server, tmp_path) -> None:
    app, client, instance = server
    assert instance.running is True
    session = app.pairing.start()
    qr_code = session.code

    bad, _, bad_data, _ = client.request(
        "POST",
        "/api/v1/pair",
        payload={"code": qr_code, "device_id": "x", "device_name": "x"},
    )
    assert bad == 400
    assert bad_data["error"] == "validation_error"
    # A rejected request must not consume the code.
    assert app.pairing.verify(qr_code) == "ok"
    app.pairing.start()
    session = app.pairing.current()
    assert session is not None

    status, _, data, _ = client.request(
        "POST",
        "/api/v1/pair",
        payload={"code": session.code, "device_id": "test-device-001", "device_name": "测试手机"},
    )
    assert status == 200, data
    token = data["token"]
    assert data["device_id"] == "test-device-001"
    assert data["name"] == "测试手机"
    assert data["server"]["name"] == "QQ Bots Launcher"
    assert data["server"]["host_name"] == "test-pc"
    raw_devices = app.paths.devices_file.read_text(encoding="utf-8")
    assert token not in raw_devices
    assert "token_hash" in raw_devices
    assert app.pairing.status()["active"] is False

    reused, _, reused_data, _ = client.request(
        "POST",
        "/api/v1/pair",
        payload={"code": session.code, "device_id": "test-device-002", "device_name": "另一台手机"},
    )
    assert reused == 403
    assert reused_data["error"] == "pairing_unavailable"

    unauthorized, _, unauthorized_data, _ = client.request("GET", "/api/v1/info")
    assert unauthorized == 401
    assert unauthorized_data["error"] == "unauthorized"

    info_status, headers, info, _ = client.request("GET", "/api/v1/info", token=token)
    assert info_status == 200
    assert info["host_name"] == "test-pc"
    assert headers["cache-control"] == "no-store"
    head_status, _, _, head_body = client.request("HEAD", "/api/v1/info", token=token)
    assert head_status == 200
    assert head_body == b""

    services_status, _, services_data, _ = client.request("GET", "/api/v1/services", token=token)
    assert services_status == 200
    assert services_data["services"][0]["id"] == "astrbot"

    method_status, _, method_data, _ = client.request("GET", "/api/v1/pair")
    assert method_status == 405
    assert method_data["error"] == "method_not_allowed"


def test_authenticated_service_actions_and_external_confirmation(server) -> None:
    app, client, _ = server
    token = _pair(app, client, "device-service-test")
    app.external_kinds.add("astrbot")

    status, _, data, _ = client.request(
        "POST",
        "/api/v1/services/astrbot/stop",
        token=token,
        payload={},
    )
    assert status == 409
    assert data["error"] == "external_confirmation_required"

    status, _, data, _ = client.request(
        "POST",
        "/api/v1/services/astrbot/stop",
        token=token,
        payload={"allow_external": True},
    )
    assert status == 200
    assert data["ok"] is True
    assert app.calls[-1] == ("astrbot", "stop", True)

    status, _, data, _ = client.request(
        "POST",
        "/api/v1/services/unknown/start",
        token=token,
        payload={},
    )
    assert status == 404
    assert data["error"] == "not_found"

    status, _, data, _ = client.request(
        "POST",
        "/api/v1/services/astrbot/start",
        token=token,
        payload={"allow_external": False},
    )
    assert status == 200

    status, _, data, _ = client.request(
        "GET",
        "/api/v1/services/astrbot/logs?tail=9999",
        token=token,
    )
    assert status == 200
    assert data["lines"] == ["astrbot line 1", "astrbot line 2"]
    assert app.last_tail == 500

    status, _, data, _ = client.request("GET", "/api/v1/services/astrbot/logs?tail=abc", token=token)
    assert status == 200
    assert app.last_tail == 200

    status, _, data, _ = client.request("GET", "/api/v1/services/unknown/logs", token=token)
    assert status == 404


def test_apk_download_requires_auth_and_reports_missing_file(server, tmp_path) -> None:
    app, client, _ = server
    token = _pair(app, client, "device-apk-test")
    missing, _, data, _ = client.request("GET", "/api/v1/apk", token=token)
    assert missing == 404
    assert data["error"] == "apk_unavailable"

    apk_file = tmp_path / "sample.apk"
    apk_file.write_bytes(b"PK\x03\x04fake-apk-content")
    app.apk = apk_file
    status, headers, _, body = client.request("GET", "/api/v1/apk", token=token)
    assert status == 200
    assert body == b"PK\x03\x04fake-apk-content"
    assert headers["content-type"] == "application/vnd.android.package-archive"
    assert "QQBotsLauncher.apk" in headers["content-disposition"]
    no_auth, _, no_auth_data, _ = client.request("GET", "/api/v1/apk")
    assert no_auth == 401
    assert no_auth_data["error"] == "unauthorized"


def test_authentication_failures_are_rate_limited(server) -> None:
    app, client, _ = server
    for index in range(10):
        status, _, data, _ = client.request("GET", "/api/v1/info", token=f"invalid-token-{index:02d}")
        assert status == 401
        assert data["error"] == "unauthorized"
    status, headers, data, _ = client.request("GET", "/api/v1/info", token="invalid-token-99")
    assert status == 429
    assert data["error"] == "rate_limited"
    assert int(headers["retry-after"]) > 0
    assert app.paths.devices_file.exists() is False


def test_private_address_check() -> None:
    assert is_lan_address("127.0.0.1") is True
    assert is_lan_address("192.168.1.5") is True
    assert is_lan_address("10.0.0.4") is True
    assert is_lan_address("::1") is True
    assert is_lan_address("8.8.8.8") is False
    assert is_lan_address("not-an-ip") is False
