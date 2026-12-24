"""Coordination layer between the UI/API, the settings store and subprocesses."""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .applog import LogFile
from .connector import ConnectionManager
from .devices import DeviceStore
from .errors import (
    ExternalProcessError,
    InstallError,
    LauncherError,
    PairingUnavailable,
    ServiceError,
)
from .firewall import allow_private_firewall
from .http_utils import port_open
from .installer import AstrBotInstaller, inspect_snowluma
from .pairing import PairingManager, build_qr_payload
from .paths import AppPaths, PathsError
from .redaction import DynamicRedactor
from .security import (
    SecretProtectionError,
    TLSMaterial,
    generate_tls_material,
    inspect_tls_material,
)
from .server import LauncherServer
from .services import SERVICE_TITLES, ServiceManager
from .store import Store
from .version import APP_NAME, APP_VERSION
from .winstartup import set_autostart as _write_autostart

ProgressCallback = Callable[[str, int | None], None]


def _same_path(first: str | Path, second: str | Path) -> bool:
    try:
        return Path(first).expanduser().resolve() == Path(second).expanduser().resolve()
    except OSError:
        return Path(first) == Path(second)


def _lan_candidates() -> list[str]:
    found: list[str] = []

    def add(value: str) -> None:
        try:
            address = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError:
            return
        if address.version != 4 or not address.is_private or address.is_loopback or address.is_link_local:
            return
        text = str(address)
        if text not in found:
            found.append(text)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.2)
            # UDP connect performs a route lookup and never sends a packet.
            sock.connect(("10.255.255.255", 1))
            add(sock.getsockname()[0])
    except OSError:
        pass
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(item[4][0])
    except OSError:
        pass
    # Prefer the usual home/LAN ranges over VPN/CGNAT looking addresses.
    def rank(value: str) -> int:
        if value.startswith("192.168."):
            return 0
        if value.startswith("10."):
            return 1
        if value.startswith("172."):
            return 2
        return 3

    return sorted(found, key=rank)


class AppState:
    def __init__(self, paths: AppPaths | None = None, start_server: bool = True) -> None:
        self.paths = paths or AppPaths()
        self.store = Store(self.paths)
        self.redactor = DynamicRedactor()
        self.redactor.update(self.store.secret_values())
        self.logfile = LogFile(self.paths.logs / "desktop.log", self.redactor.redact)
        self.services = ServiceManager(self.paths, self.store, self.redactor)
        self.devices = DeviceStore(self.paths.devices_file)
        self.pairing = PairingManager()
        self.connector = ConnectionManager(self.store)
        self.installer = AstrBotInstaller(self.paths, self.store)
        self.server = LauncherServer(self)
        self._tls: TLSMaterial | None = None
        self._tls_lock = threading.RLock()
        self._operation_lock = threading.RLock()
        self._mobile_lock = threading.RLock()
        self._server_error = ""
        self._pairing_created_at: float | None = None
        self._closed = False
        try:
            self.log(f"QQ Bots Launcher {APP_VERSION} 已启动")
        except Exception:
            pass
        if start_server and bool(self.store.get("server_enabled", False)):
            try:
                self.server.start()
            except Exception as exc:
                self._server_error = self._safe_error(exc, "手机访问启动失败")
                self.store.update_settings({"server_enabled": False})
                self.log(self._server_error)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _safe_error(self, exc: BaseException, fallback: str) -> str:
        text = str(exc).strip()
        if not text:
            text = fallback
        return self.redactor.redact(text)

    def refresh_redactor(self) -> None:
        self.redactor.update(self.store.secret_values())

    def log(self, message: str) -> None:
        self.logfile.append(self.redactor.redact(message))

    @staticmethod
    def validate_port(value: Any, label: str = "端口") -> int:
        try:
            port = int(value)
        except (TypeError, ValueError) as exc:
            raise ServiceError(f"{label}必须是数字。") from exc
        if not 1024 <= port <= 65535:
            raise ServiceError(f"{label}应在 1024 到 65535 之间。")
        return port

    def settings(self) -> dict[str, Any]:
        return dict(self.store.settings)

    def paths_summary(self) -> dict[str, str]:
        return {
            "home": str(self.paths.home),
            "data": str(self.paths.data),
            "components": str(self.paths.components),
        }

    def fallback_warning(self) -> str:
        if self.paths.fallback_from is None:
            return ""
        fallback = self.paths.home
        if self.paths.fallback_home is not None:
            fallback = self.paths.fallback_home
        return (
            f"程序所在目录不可写，数据已改存到：{fallback}。"
            f" （原位置：{self.paths.fallback_from}）"
        )

    # ------------------------------------------------------------------
    # mobile server / TLS / pairing
    # ------------------------------------------------------------------
    def ensure_tls_material(self) -> TLSMaterial:
        with self._tls_lock:
            if self._tls is not None:
                return self._tls
            cert = self.store.secret("tls_cert")
            key = self.store.secret("tls_key")
            if cert and key:
                try:
                    material = inspect_tls_material(cert, key)
                    self._tls = material
                    return material
                except Exception:
                    self.log("手机连接证书损坏，正在重新生成并清除旧配对。")
                    if self.devices.list_public():
                        self.devices.clear()
                    self.pairing.cancel()
            material = generate_tls_material()
            self.store.set_secret("tls_cert", material.cert_pem)
            self.store.set_secret("tls_key", material.key_pem)
            self.refresh_redactor()
            self._tls = material
            return material

    def server_host_name(self) -> str:
        try:
            name = socket.gethostname().strip()
        except OSError:
            name = ""
        return name[:64] if name else "电脑"

    def local_lan_ip(self) -> str | None:
        candidates = _lan_candidates()
        return candidates[0] if candidates else None

    def pairing_url(self, lan_ip: str | None = None) -> str | None:
        ip = lan_ip or self.local_lan_ip()
        if not ip:
            return None
        return f"https://{ip}:{int(self.store.get('server_port', 8765))}"

    def server_snapshot(self) -> dict[str, Any]:
        ip = self.local_lan_ip()
        return {
            "enabled": bool(self.store.get("server_enabled", False)),
            "running": self.server.running,
            "port": int(self.store.get("server_port", 8765)),
            "host_name": self.server_host_name(),
            "lan_ip": ip,
            "url": self.pairing_url(ip),
            "error": self._server_error,
            "device_count": len(self.devices.list_public()),
        }

    def _validate_mobile_port(self, port: int) -> None:
        service_ports = {
            int(self.store.get(k, 0))
            for k in ("astrbot_port", "snowluma_port", "onebot_port")
        }
        if port in service_ports:
            raise LauncherError("手机访问端口与组件端口重复，请换一个端口。")

    def update_mobile_server(
        self,
        enabled: bool,
        port: Any,
        apk_path: str | None = None,
    ) -> dict[str, Any]:
        with self._mobile_lock:
            new_port = self.validate_port(port, "手机访问端口")
            resolved_apk = str(self.store.get("apk_path", ""))
            if apk_path is not None:
                candidate = apk_path.strip()
                if candidate:
                    apk_file = Path(candidate).expanduser()
                    if apk_file.suffix.lower() != ".apk":
                        raise LauncherError("请选择手机安装包（.apk）文件。")
                    if not apk_file.is_file():
                        raise LauncherError("选择的手机安装包不存在。")
                    resolved_apk = str(apk_file.resolve())
                else:
                    resolved_apk = ""
            if enabled:
                self._validate_mobile_port(new_port)
            old_port = int(self.store.get("server_port", 8765))
            old_enabled = bool(self.store.get("server_enabled", False))
            values = {
                "server_enabled": bool(enabled),
                "server_port": new_port,
                "apk_path": resolved_apk,
            }
            self.store.update_settings(values)
            if not enabled:
                self.pairing.cancel()
                self.server.stop()
                self._server_error = ""
                self.log("手机访问已关闭。")
                return self.server_snapshot()
            if self.server.running and new_port != old_port:
                self.pairing.cancel()
                self.server.stop()
            try:
                if not self.server.running:
                    self.server.start()
            except Exception as exc:
                self.store.update_settings({"server_enabled": False})
                self._server_error = self._safe_error(exc, "手机访问启动失败")
                self.pairing.cancel()
                self.server.stop()
                self.log(self._server_error)
                raise LauncherError(
                    f"无法在端口 {new_port} 启动手机访问，可能是端口已被占用或程序目录不可写。"
                ) from None
            self._server_error = ""
            if not old_enabled:
                self.log("手机访问已打开（仅局域网设备可以连接）。")
            return self.server_snapshot()

    def start_pairing(self) -> dict[str, Any]:
        with self._mobile_lock:
            ip = self.local_lan_ip()
            if not ip:
                raise PairingUnavailable("没有找到可用的局域网地址，请先连接 Wi-Fi 或网线。")
            self._validate_mobile_port(int(self.store.get("server_port", 8765)))
            if not self.server.running:
                self.store.update_settings({"server_enabled": True})
                try:
                    self.server.start()
                except Exception as exc:
                    self.store.update_settings({"server_enabled": False})
                    self._server_error = self._safe_error(exc, "手机访问启动失败")
                    self.log(self._server_error)
                    raise LauncherError("无法启动手机访问，请检查端口或先关闭电脑上的防火墙提示。") from None
                self._server_error = ""
            material = self.ensure_tls_material()
            session = self.pairing.start()
            url = self.pairing_url(ip)
            assert url is not None
            payload = build_qr_payload(url, material.spki_b64, session.code)
            self._pairing_created_at = time.monotonic()
            self.log("已生成手机配对二维码。")
            return {
                "payload": payload,
                "url": url,
                "spki": material.spki_b64,
                "expires_in": session.remaining(),
                "server_name": APP_NAME,
                "host_name": self.server_host_name(),
            }

    def cancel_pairing(self) -> None:
        self.pairing.cancel()
        self._pairing_created_at = None

    def pairing_state(self) -> dict[str, Any]:
        state = self.pairing.status()
        if not state.get("active"):
            self._pairing_created_at = None
        return state

    def revoke_device(self, device_id: str) -> bool:
        return self.devices.revoke(device_id)

    def device_list(self) -> list[dict[str, Any]]:
        return self.devices.list_public()

    def allow_firewall(self) -> None:
        port = self.validate_port(self.store.get("server_port", 8765), "手机访问端口")
        allow_private_firewall(port)
        self.log(f"已尝试为手机访问添加私有网络防火墙规则（端口 {port}）。")

    # ------------------------------------------------------------------
    # launcher preferences
    # ------------------------------------------------------------------
    def update_preferences(
        self,
        *,
        theme: str | None = None,
        close_to_tray: bool | None = None,
        start_services_on_start: bool | None = None,
        autostart: bool | None = None,
    ) -> None:
        values: dict[str, Any] = {}
        if theme is not None:
            if theme not in ("system", "light", "dark", "darkred"):
                raise LauncherError("没有这个主题选项。")
            values["theme"] = theme
        if close_to_tray is not None:
            values["close_to_tray"] = bool(close_to_tray)
        if start_services_on_start is not None:
            values["start_services_on_start"] = bool(start_services_on_start)
        if autostart is not None:
            wanted = bool(autostart)
            if wanted != bool(self.store.get("autostart", False)):
                _write_autostart(wanted)
            values["autostart"] = wanted
        if values:
            self.store.update_settings(values)
            self.log("启动器设置已保存。")

    # ------------------------------------------------------------------
    # service facade / phone API
    # ------------------------------------------------------------------
    def service_snapshot(self) -> list[dict[str, Any]]:
        return self.services.snapshot()

    def service_action(
        self, kind: str, action: str, allow_external: bool = False
    ) -> dict[str, Any]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("服务不存在。")
        with self._operation_lock:
            if action == "start":
                return self.services.start(kind)
            if action == "stop":
                return self.services.stop(kind, allow_external=allow_external)
            if action == "restart":
                return self.services.restart(kind, allow_external=allow_external)
            raise ServiceError("操作不存在。")

    def service_logs(self, kind: str, tail: int = 200) -> list[str]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("服务不存在。")
        lines = self.services.log_file(kind).tail(tail)
        return [self.redactor.redact(line) for line in lines]

    def apk_path(self) -> Path | None:
        return self.paths.resolve_apk(str(self.store.get("apk_path", "")))

    def service_panel_url(self, kind: str) -> str:
        if kind == "astrbot":
            port = int(self.store.get("astrbot_port", 6185))
        elif kind == "snowluma":
            port = int(self.store.get("snowluma_port", 5099))
        else:
            raise LauncherError("服务不存在。")
        return f"http://127.0.0.1:{port}/"

    def panel_credentials(self, kind: str) -> dict[str, str]:
        if kind == "astrbot":
            return {
                "username": self.store.secret("astrbot_admin_username", "astrbot"),
                "password": self.store.secret("astrbot_admin_password", ""),
                "url": self.service_panel_url("astrbot"),
            }
        if kind == "snowluma":
            return {
                "username": self.store.secret("snowluma_admin_username", "admin"),
                "password": self.store.secret("snowluma_admin_password", ""),
                "url": self.service_panel_url("snowluma"),
            }
        raise LauncherError("服务不存在。")

    def credentials_available(self, kind: str) -> bool:
        return bool(self.panel_credentials(kind)["password"])

    def set_panel_credentials(self, kind: str, username: str, password: str) -> None:
        if kind not in SERVICE_TITLES:
            raise LauncherError("服务不存在。")
        username = (username or "").strip()
        if not username or len(username) > 64:
            raise LauncherError("请填写管理员账号。")
        if not password:
            raise LauncherError("请填写管理员密码。")
        if len(password) > 512:
            raise LauncherError("密码过长。")
        self.store.set_secret(f"{kind}_admin_username", username)
        self.store.set_secret(f"{kind}_admin_password", password)
        self.refresh_redactor()
        self.log(f"已更新 {SERVICE_TITLES[kind]} 面板登录信息（已加密保存）。")

    # ------------------------------------------------------------------
    # service ports & install/import
    # ------------------------------------------------------------------
    def _check_port_values(self, values: dict[str, int]) -> None:
        if len(set(values.values())) != len(values):
            raise ServiceError("端口不能重复，请为每个服务使用不同的端口。")
        for label, value in values.items():
            if not 1024 <= value <= 65535:
                raise ServiceError(f"{label}端口超出范围。")

    def update_service_ports(
        self, astrbot_port: Any, snowluma_port: Any, onebot_port: Any
    ) -> dict[str, int]:
        with self._operation_lock:
            new_values = {
                "astrbot_port": self.validate_port(astrbot_port, "AstrBot 端口"),
                "snowluma_port": self.validate_port(snowluma_port, "SnowLuma 端口"),
                "onebot_port": self.validate_port(onebot_port, "OneBot 端口"),
            }
            all_values = dict(new_values)
            all_values["server_port"] = int(self.store.get("server_port", 8765))
            self._check_port_values(all_values)
            old = {key: int(self.store.get(key, 0)) for key in new_values}
            # A running service must not have its own launch port changed underneath
            # it.  OneBot changes need both ends stopped because their config files
            # will be rewritten.
            snapshots = {item["id"]: item for item in self.services.snapshot()}
            for kind, key in (("astrbot", "astrbot_port"), ("snowluma", "snowluma_port")):
                if new_values[key] != old[key]:
                    state = snapshots.get(kind, {}).get("state")
                    if state in ("running", "starting", "external"):
                        raise ServiceError(f"请先停止 {SERVICE_TITLES[kind]}，再修改它的端口。")
            if new_values["onebot_port"] != old["onebot_port"]:
                for kind in ("astrbot", "snowluma"):
                    state = snapshots.get(kind, {}).get("state")
                    if state in ("running", "starting", "external"):
                        raise ServiceError(
                            "修改 OneBot 端口前，请先停止 AstrBot 和 SnowLuma，然后重新完成连接配置。"
                        )
            self.store.update_settings(new_values)
            self.log("组件端口设置已保存。")
            return new_values

    def install_astrbot(
        self,
        target_dir: str | Path,
        dashboard_port: Any,
        progress: ProgressCallback | None = None,
        cancel: threading.Event | None = None,
    ) -> dict[str, Any]:
        with self._operation_lock:
            port = self.validate_port(dashboard_port, "AstrBot 面板端口")
            current = self.services.snapshot_one("astrbot")
            if current["state"] in ("running", "starting", "external"):
                raise ServiceError("请先停止 AstrBot，再安装到新的目录。")
            self._check_port_values(
                {
                    "AstrBot 面板端口": port,
                    "SnowLuma 面板端口": int(self.store.get("snowluma_port", 5099)),
                    "OneBot 端口": int(self.store.get("onebot_port", 6199)),
                    "手机访问端口": int(self.store.get("server_port", 8765)),
                }
            )
            self.log("开始安装 AstrBot。")
            result = self.installer.install(
                Path(target_dir), port, progress=progress, cancel=cancel, logger=self.log
            )
            self.store.update_settings(
                {
                    "astrbot_dir": result["root"],
                    "astrbot_port": int(result["port"]),
                }
            )
            self.refresh_redactor()
            self.log("AstrBot 已安装并完成初始化。")
            return result

    def import_astrbot(
        self,
        directory: str | Path,
        panel_username: str | None = None,
        panel_password: str | None = None,
    ) -> dict[str, Any]:
        with self._operation_lock:
            current = self.services.snapshot_one("astrbot")
            if current["state"] in ("running", "starting", "external"):
                raise ServiceError("请先停止当前这个 AstrBot，再切换安装目录。")
            result = self.installer.import_existing(Path(directory))
            port = self.validate_port(result["port"], "AstrBot 面板端口")
            self._check_port_values(
                {
                    "AstrBot 面板端口": port,
                    "SnowLuma 面板端口": int(self.store.get("snowluma_port", 5099)),
                    "OneBot 端口": int(self.store.get("onebot_port", 6199)),
                    "手机访问端口": int(self.store.get("server_port", 8765)),
                }
            )
            old_dir = str(self.store.get("astrbot_dir", ""))
            same_dir = Path(old_dir) == Path(result["root"])
            username = (panel_username or "").strip() or str(result.get("username") or "astrbot")
            password = (panel_password or "").strip()
            self.store.update_settings(
                {"astrbot_dir": result["root"], "astrbot_port": port}
            )
            if password:
                self.store.set_secret("astrbot_admin_username", username)
                self.store.set_secret("astrbot_admin_password", password)
            elif same_dir and self.store.has_secret("astrbot_admin_password"):
                pass
            else:
                self.store.delete_secrets(
                    "astrbot_admin_username", "astrbot_admin_password"
                )
                self.store.set_secret("astrbot_admin_username", username)
            self.refresh_redactor()
            self.log("已导入 AstrBot 目录。")
            return result

    def select_snowluma_directory(self, directory: str | Path) -> dict[str, Any]:
        """Remember a selected SnowLuma folder after checking its essential files.

        First-run paperwork is detected later in ``snowluma_setup_info``; this
        method only settles which folder belongs to the launcher.
        """
        with self._operation_lock:
            info = inspect_snowluma(Path(directory))
            old_dir = str(self.store.get("snowluma_dir", ""))
            if not _same_path(old_dir, info["root"]):
                self.store.update_settings(
                    {"snowluma_dir": info["root"], "snowluma_terms_confirmed": False}
                )
                self.store.delete_secrets(
                    "snowluma_admin_username", "snowluma_admin_password"
                )
                self.refresh_redactor()
                self.log("已选择 SnowLuma 程序目录。")
            info["error"] = ""
            return info

    def snowluma_setup_info(self) -> dict[str, Any]:
        raw = str(self.store.get("snowluma_dir", "")).strip()
        empty: dict[str, Any] = {
            "root": raw,
            "version": "",
            "installed": False,
            "config_dir": "",
            "log_dir": "",
            "latest_log": "",
            "consent_given": False,
            "must_change_password": None,
            "setup_complete": False,
            "config_initialized": False,
            "onebot_config": False,
            "error": "",
        }
        if not raw:
            empty["error"] = "还没有选择 SnowLuma 文件夹。"
            return empty
        try:
            info = inspect_snowluma(Path(raw))
        except (LauncherError, OSError, ValueError) as exc:
            empty["error"] = self._safe_error(exc, "读取 SnowLuma 目录失败。")
            return empty
        info["error"] = ""
        return info

    def start_snowluma_setup(self) -> dict[str, Any]:
        """Launch SnowLuma for its first-run pages without accepting its terms."""
        with self._operation_lock:
            setup = self.snowluma_setup_info()
            if not setup.get("installed"):
                raise InstallError(
                    setup.get("error") or "还没有找到完整的 SnowLuma 程序目录。"
                )
            current = self.services.snapshot_one("snowluma")
            if current["state"] in ("running", "external"):
                return current
            self.log("正在以首次设置模式启动 SnowLuma。")
            return self.services.start("snowluma", setup_mode=True)

    def complete_snowluma_setup(self) -> dict[str, Any]:
        """Record SnowLuma's own first-run consent/password result.

        This only reads SnowLuma's config files, so it is safe while SnowLuma is
        still running.  The old manager used to reject that case and left users
        guessing what was wrong.
        """
        with self._operation_lock:
            raw = str(self.store.get("snowluma_dir", "")).strip()
            if not raw:
                raise InstallError("还没有选择 SnowLuma 文件夹，请先点“选择解压目录”。")
            info = inspect_snowluma(Path(raw))
            if not info.get("consent_given"):
                raise InstallError(
                    "还没有检测到 SnowLuma 的许可协议确认。请先启动 SnowLuma，在打开的网页里同意协议。"
                )
            if info.get("must_change_password") is True:
                raise InstallError(
                    "SnowLuma 还在要求修改初始密码，请先在它的网页里改好密码。"
                )
            if not info.get("setup_complete"):
                raise InstallError(
                    "还没有检测到完整的 SnowLuma 首次设置结果，请稍等几秒再刷新。"
                )
            self.store.update_settings(
                {"snowluma_dir": info["root"], "snowluma_terms_confirmed": True}
            )
            self.refresh_redactor()
            self.log("SnowLuma 的首次设置已完成，已登记为准备就绪。")
            return info

    # ------------------------------------------------------------------
    # connection between the services
    # ------------------------------------------------------------------
    def connection_status(self) -> dict[str, Any]:
        return self.connector.status()

    def setup_ready_light(self) -> bool:
        """Quick readiness check without port probing or HTTP requests.

        The window uses this when picking its first page.  It deliberately avoids
        snapshot_one(), whose network probes may take up to a second when a
        service is running.
        """
        try:
            return bool(
                self.services.setup_ready("astrbot")
                and self.services.setup_ready("snowluma")
                and self.connector.status().get("configured")
            )
        except Exception:
            return False

    def setup_overview(self) -> dict[str, Any]:
        astrbot = self.services.snapshot_one("astrbot")
        snowluma = self.services.snapshot_one("snowluma")
        connection = self.connector.status()
        return {
            "astrbot": astrbot,
            "snowluma": snowluma,
            "snowluma_setup": self.snowluma_setup_info(),
            "connection": connection,
            "astrbot_credentials": self.credentials_available("astrbot"),
            "snowluma_credentials": self.credentials_available("snowluma"),
        }

    def configure_connection(
        self,
        allow_external: bool = False,
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        with self._operation_lock:
            if not self.services.is_installed("astrbot"):
                raise LauncherError("还没有安装 AstrBot，请先完成前面的安装步骤。")
            if not self.services.is_installed("snowluma"):
                raise LauncherError("还没有导入 SnowLuma，请先按向导完成准备。")
            if not self.store.get("snowluma_terms_confirmed", False):
                raise LauncherError(
                    "SnowLuma 还没有完成首次设置。请先在“安装与配置”里选中它的文件夹，再点“完成并导入”。"
                )
            if not self.connector.snowluma_config_available():
                raise LauncherError(
                    "SnowLuma 还没有可用的 OneBot 连接配置。请先启动 SnowLuma，在它的面板里登录 QQ 并保存连接设置，再回来点“完成连接配置”。"
                )
            snapshots = {item["id"]: item for item in self.services.snapshot()}
            for kind in ("astrbot", "snowluma"):
                state = snapshots[kind]["state"]
                if state == "port_conflict":
                    raise ServiceError(
                        f"端口被其他程序占用，无法完成 {SERVICE_TITLES[kind]} 的连接配置。"
                    )
                if state == "external" and not allow_external:
                    raise ExternalProcessError(
                        f"{SERVICE_TITLES[kind]} 是外部启动的，完成连接配置需要先停止它，是否继续？"
                    )
            was_running = {
                kind: snapshots[kind]["state"] in ("running", "starting", "external")
                for kind in ("astrbot", "snowluma")
            }
            stopped: dict[str, bool] = {}
            if progress:
                progress("正在准备写入连接配置", None)
            try:
                for kind in ("snowluma", "astrbot"):
                    if was_running[kind]:
                        if progress:
                            progress(f"正在停止 {SERVICE_TITLES[kind]}", None)
                        self.services.stop(kind, allow_external=allow_external)
                        stopped[kind] = True
                result = self.connector.configure()
            except BaseException:
                self._restore_services(was_running)
                raise
            self.refresh_redactor()
            warnings: list[str] = []
            restarted: list[str] = []
            for kind in ("astrbot", "snowluma"):
                if was_running[kind]:
                    if progress:
                        progress(f"正在重新启动 {SERVICE_TITLES[kind]}", None)
                    try:
                        self.services.start(kind)
                        restarted.append(kind)
                    except LauncherError as exc:
                        warnings.append(
                            f"{SERVICE_TITLES[kind]} 未能重新启动：{self._safe_error(exc, '启动失败')}"
                        )
            result["restarted"] = restarted
            result["warnings"] = warnings
            result["status"] = self.connector.status()
            for warning in warnings:
                self.log(warning)
            self.log(
                "已完成 AstrBot 与 SnowLuma 的连接配置。"
                if result.get("changed_files")
                else "连接配置已经是最新的。"
            )
            return result

    def _restore_services(self, was_running: dict[str, bool]) -> None:
        for kind in ("astrbot", "snowluma"):
            if not was_running.get(kind):
                continue
            try:
                self.services.start(kind)
            except LauncherError:
                pass

    # ------------------------------------------------------------------
    # grouped service controls (desktop convenience)
    # ------------------------------------------------------------------
    def all_services(
        self,
        action: str,
        allow_external: bool = False,
        progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        if action not in ("start", "stop"):
            raise ServiceError("操作不存在。")
        with self._operation_lock:
            snapshots = {item["id"]: item for item in self.services.snapshot()}
            if action == "start":
                for kind in ("astrbot", "snowluma"):
                    state = snapshots[kind]["state"]
                    if state in ("not_installed", "needs_import"):
                        raise ServiceError(
                            f"{SERVICE_TITLES[kind]} 还没有准备好，请先在安装与配置页完成它。"
                        )
                    if state == "port_conflict":
                        raise ServiceError(
                            f"{SERVICE_TITLES[kind]} 的端口被其他程序占用，无法启动。"
                        )
                order = ("astrbot", "snowluma")
            else:
                if any(
                    snapshots[kind]["state"] == "external" for kind in ("astrbot", "snowluma")
                ) and not allow_external:
                    raise ExternalProcessError("有服务是外部启动的，全部停止前需要确认。")
                order = ("snowluma", "astrbot")
            errors: list[str] = []
            for kind in order:
                state = snapshots[kind]["state"]
                if action == "start":
                    if state in ("running", "starting", "external"):
                        continue
                    if progress:
                        progress(f"正在启动 {SERVICE_TITLES[kind]}", None)
                    try:
                        self.services.start(kind)
                    except LauncherError as exc:
                        errors.append(f"{SERVICE_TITLES[kind]}：{self._safe_error(exc, '启动失败')}")
                else:
                    if state in ("stopped", "not_installed", "needs_import", "port_conflict"):
                        continue
                    if progress:
                        progress(f"正在停止 {SERVICE_TITLES[kind]}", None)
                    try:
                        self.services.stop(kind, allow_external=allow_external)
                    except LauncherError as exc:
                        errors.append(f"{SERVICE_TITLES[kind]}：{self._safe_error(exc, '停止失败')}")
            return {"services": self.services.snapshot(), "errors": errors}

    # ------------------------------------------------------------------
    def shutdown(self) -> None:
        with self._mobile_lock:
            if self._closed:
                return
            self._closed = True
            self.pairing.cancel()
            self.server.cleanup()
            self.services.stop_owned()
            self.log("QQ Bots Launcher 已退出。")
