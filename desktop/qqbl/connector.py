"""Write only the connection fields shared by AstrBot and SnowLuma.

This module deliberately knows nothing about the rest of either service's
configuration.  It reads the existing JSON, updates or adds the one OneBot
adapter/client that links the two programs, and writes the files back with a
rollback copy kept in memory.  Everything else is left untouched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import LauncherError
from .jsonio import JsonFileError, read_json_object, write_json_object
from .security import random_token

CLIENT_NAME = "qqbl-astrbot"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
SNOWLUMA_ACCOUNT_FILE = re.compile(r"onebot_\d+\.json")


@dataclass
class _PlannedWrite:
    path: Path
    data: dict[str, Any]
    bom: bool
    original_data: dict[str, Any]


class ConnectionManager:
    def __init__(self, store) -> None:
        self.store = store

    # ------------------------------------------------------------------
    def onebot_port(self) -> int:
        return int(self.store.get("onebot_port", 6199))

    def astrbot_config_path(self) -> Path:
        return Path(str(self.store.get("astrbot_dir", ""))) / "data" / "cmd_config.json"

    def snowluma_config_dir(self) -> Path:
        return Path(str(self.store.get("snowluma_dir", ""))) / "config"

    @staticmethod
    def _snowluma_account_paths(config_dir: Path) -> list[Path]:
        if not config_dir.is_dir():
            return []
        return [
            path
            for path in sorted(config_dir.glob("onebot_*.json"))
            if path.is_file() and SNOWLUMA_ACCOUNT_FILE.fullmatch(path.name)
        ]

    def snowluma_config_available(self) -> bool:
        """Whether SnowLuma has any OneBot config the launcher can update.

        SnowLuma writes either a shared onebot.json or per-account files named
        onebot_<QQ>.json.  The latter are canonical (mode "snapshot") once the
        user has logged in to a QQ account and saved the connection.
        """
        config_dir = self.snowluma_config_dir()
        if (config_dir / "onebot.json").is_file():
            return True
        return bool(self._snowluma_account_paths(config_dir))

    # ------------------------------------------------------------------
    @staticmethod
    def _read(path: Path, label: str) -> tuple[dict[str, Any], bool]:
        if not path.is_file():
            raise LauncherError(f"没有找到{label}，请先完成相应程序的首轮启动。")
        try:
            return read_json_object(path)
        except JsonFileError as exc:
            raise LauncherError(f"{label}无法读取：{exc}") from exc

    @staticmethod
    def _list_field(parent: dict[str, Any], key: str, label: str) -> list[Any]:
        value = parent.get(key)
        if value is None:
            value = []
            parent[key] = value
        if not isinstance(value, list):
            raise LauncherError(f"{label}的 {key} 字段格式不正确。")
        return value

    @staticmethod
    def _dict_field(parent: dict[str, Any], key: str, label: str, create: bool = False) -> dict[str, Any]:
        value = parent.get(key)
        if value is None and create:
            value = {}
            parent[key] = value
        if not isinstance(value, dict):
            raise LauncherError(f"{label}的 {key} 字段格式不正确。")
        return value

    # ------------------------------------------------------------------
    def _astrbot_adapter(self, data: dict[str, Any]) -> tuple[dict[str, Any] | None, list[Any]]:
        platforms = data.get("platform")
        if platforms is None:
            platforms = []
            data["platform"] = platforms
        if not isinstance(platforms, list):
            raise LauncherError("AstrBot 的 platform 字段格式不正确。")
        for item in platforms:
            if isinstance(item, dict) and str(item.get("type", "")).lower() == "aiocqhttp":
                return item, platforms
        return None, platforms

    @staticmethod
    def _new_platform_id(platforms: list[Any]) -> str:
        used = {
            str(item.get("id"))
            for item in platforms
            if isinstance(item, dict) and item.get("id") is not None
        }
        for candidate in ("aiocqhttp", "qqbl-aiocqhttp"):
            if candidate not in used:
                return candidate
        suffix = 2
        while f"qqbl-aiocqhttp-{suffix}" in used:
            suffix += 1
        return f"qqbl-aiocqhttp-{suffix}"

    def _plan_astrbot(self, port: int, existing_token: str) -> tuple[_PlannedWrite, bool, str]:
        path = self.astrbot_config_path()
        data, bom = self._read(path, " AstrBot 配置文件")
        original = data
        import copy

        data = copy.deepcopy(data)
        entry, platforms = self._astrbot_adapter(data)
        created = False
        if entry is None:
            created = True
            entry = {
                "id": self._new_platform_id(platforms),
                "type": "aiocqhttp",
                "enable": True,
                "ws_reverse_host": "127.0.0.1",
                "ws_reverse_port": port,
                "ws_reverse_token": "",
            }
            platforms.append(entry)
        token = existing_token.strip() if isinstance(existing_token, str) else ""
        if not token:
            token = entry.get("ws_reverse_token")
            token = token.strip() if isinstance(token, str) and token.strip() else ""
        if not token:
            stored = self.store.secret("onebot_token", "").strip()
            token = stored or random_token(32)
        entry["type"] = "aiocqhttp"
        entry["enable"] = True
        entry["ws_reverse_host"] = "127.0.0.1"
        entry["ws_reverse_port"] = int(port)
        entry["ws_reverse_token"] = token
        entry.setdefault("id", self._new_platform_id(platforms))
        return _PlannedWrite(path, data, bom, original), created, token

    # ------------------------------------------------------------------
    @staticmethod
    def _ws_url_matches(value: Any, port: int) -> bool:
        if not isinstance(value, str):
            return False
        try:
            parsed = urlsplit(value.strip())
        except ValueError:
            return False
        if parsed.scheme.lower() not in ("ws", "wss"):
            return False
        host = (parsed.hostname or "").lower()
        if host not in LOCAL_HOSTS:
            return False
        try:
            url_port = parsed.port or (443 if parsed.scheme.lower() == "wss" else 80)
        except ValueError:
            return False
        path = parsed.path or "/"
        return url_port == int(port) and path in ("/", "/ws")

    @staticmethod
    def _unique_client_name(clients: list[Any]) -> str:
        used = {
            str(item.get("name"))
            for item in clients
            if isinstance(item, dict) and item.get("name") is not None
        }
        if CLIENT_NAME not in used:
            return CLIENT_NAME
        suffix = 2
        while f"{CLIENT_NAME}-{suffix}" in used:
            suffix += 1
        return f"{CLIENT_NAME}-{suffix}"

    def _clients_ready(self, data: dict[str, Any], port: int, token: str) -> bool:
        networks = data.get("networks")
        if not isinstance(networks, dict):
            return False
        clients = networks.get("wsClients")
        if not isinstance(clients, list):
            return False
        expected_url = f"ws://127.0.0.1:{int(port)}/ws"
        return any(
            isinstance(item, dict)
            and item.get("url") == expected_url
            and item.get("accessToken") == token
            and item.get("role") in ("Universal", "universal")
            and item.get("enabled", True) is not False
            for item in clients
        )

    def _upsert_ws_client(
        self,
        clients: list[Any],
        port: int,
        token: str,
        allow_create_list_entry: bool = True,
    ) -> None:
        match: dict[str, Any] | None = None
        for item in clients:
            if not isinstance(item, dict):
                continue
            if item.get("name") == CLIENT_NAME or self._ws_url_matches(item.get("url"), port):
                match = item
                break
        if match is None:
            if not allow_create_list_entry:
                return
            match = {"name": self._unique_client_name(clients)}
            clients.append(match)
        match.setdefault("name", self._unique_client_name(clients))
        match["url"] = f"ws://127.0.0.1:{int(port)}/ws"
        match["role"] = "Universal"
        match["accessToken"] = token
        match["messageFormat"] = "array"
        match["reportSelfMessage"] = False
        match["reconnectIntervalMs"] = 5000
        match["enabled"] = True

    def _plan_snowluma(self, port: int, token: str) -> list[_PlannedWrite]:
        root = Path(str(self.store.get("snowluma_dir", "")))
        config_dir = root / "config"
        if not config_dir.is_dir():
            raise LauncherError("没有找到 SnowLuma 的 config 目录，请先完成它的首轮启动。")
        import copy

        plans: list[_PlannedWrite] = []
        global_path = config_dir / "onebot.json"
        if global_path.is_file():
            data, bom = self._read(global_path, " SnowLuma 连接配置")
            patched = copy.deepcopy(data)
            networks = self._dict_field(patched, "networks", "SnowLuma 配置", create=True)
            clients = self._list_field(networks, "wsClients", "SnowLuma 配置")
            self._upsert_ws_client(clients, port, token)
            plans.append(_PlannedWrite(global_path, patched, bom, data))

        for account_path in self._snowluma_account_paths(config_dir):
            try:
                data, bom = read_json_object(account_path)
            except JsonFileError:
                # SnowLuma may be writing this file right now.  Leave corrupt or
                # half-written account files alone instead of destroying them.
                continue
            mode = data.get("mode")
            if mode not in ("snapshot", "overlay"):
                continue
            patched = copy.deepcopy(data)
            if mode == "overlay":
                networks = patched.get("networks")
                if not isinstance(networks, dict):
                    continue
                clients = networks.get("wsClients")
                if not isinstance(clients, list):
                    continue
            else:
                # A canonical snapshot replaces onebot.json for that account,
                # so the client has to live inside this file.
                networks = self._dict_field(patched, "networks", "SnowLuma 配置", create=True)
                clients = self._list_field(networks, "wsClients", "SnowLuma 配置")
            self._upsert_ws_client(clients, port, token)
            plans.append(_PlannedWrite(account_path, patched, bom, data))

        if not plans:
            raise LauncherError(
                "SnowLuma 还没有可用的 OneBot 连接配置。请先启动 SnowLuma，"
                "在它的面板里登录 QQ 并保存连接设置，再回来点“完成连接配置”。"
            )
        return plans

    # ------------------------------------------------------------------
    def configure(self) -> dict[str, Any]:
        """Patch both configurations, preserving unrelated fields.

        The caller is responsible for stopping services before calling this.
        No secrets are returned in the result dictionary.
        """
        port = self.onebot_port()
        if not 1024 <= port <= 65535:
            raise LauncherError("OneBot 端口不在可用范围内。")
        astrbot_plan, created_adapter, token = self._plan_astrbot(port, "")
        snowluma_plans = self._plan_snowluma(port, token)
        plans = [astrbot_plan, *snowluma_plans]

        changed = [plan for plan in plans if plan.data != plan.original_data]
        if not changed:
            self.store.set_secret("onebot_token", token)
            return {
                "port": port,
                "changed_files": 0,
                "created_astrbot_adapter": created_adapter,
            }
        raw_backups = {plan.path: plan.path.read_bytes() for plan in changed}
        written: list[Path] = []
        try:
            for plan in changed:
                write_json_object(plan.path, plan.data, bom=plan.bom)
                written.append(plan.path)
            self.store.set_secret("onebot_token", token)
        except (OSError, LauncherError, JsonFileError) as exc:
            for path in written:
                try:
                    path.write_bytes(raw_backups[path])
                except OSError:
                    pass
            if isinstance(exc, LauncherError):
                raise
            raise LauncherError("写入连接配置失败，已尽量恢复原文件。") from None
        return {
            "port": port,
            "changed_files": len(changed),
            "created_astrbot_adapter": created_adapter,
        }

    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        port = self.onebot_port()
        result: dict[str, Any] = {
            "configured": False,
            "port": port,
            "astrbot": False,
            "snowluma": False,
            "details": "",
        }
        try:
            path = self.astrbot_config_path()
            if not path.is_file():
                result["details"] = "还没有可配置的 AstrBot"
                return result
            astrbot, _ = read_json_object(path)
            entry, _ = self._astrbot_adapter(astrbot)
        except (JsonFileError, LauncherError):
            result["details"] = "AstrBot 配置尚不可读"
            return result
        if entry is None:
            result["details"] = "AstrBot 尚未写入 OneBot 接入"
            return result
        token = entry.get("ws_reverse_token", "")
        try:
            astrbot_port = int(entry.get("ws_reverse_port", 0) or 0)
        except (TypeError, ValueError):
            astrbot_port = 0
        astrbot_ok = (
            bool(entry.get("enable"))
            and entry.get("ws_reverse_host") == "127.0.0.1"
            and astrbot_port == port
            and isinstance(token, str)
            and bool(token.strip())
        )
        result["astrbot"] = bool(astrbot_ok)
        if not astrbot_ok:
            result["details"] = "AstrBot 的 OneBot 接入还没有配好"
            return result

        config_dir = self.snowluma_config_dir()
        global_path = config_dir / "onebot.json"
        account_paths = self._snowluma_account_paths(config_dir)
        has_global = global_path.is_file()
        if not has_global and not account_paths:
            result["details"] = (
                "SnowLuma 还没有可用的 OneBot 连接配置。先启动 SnowLuma，"
                "在它的面板里登录 QQ 并保存连接设置，再点“完成连接配置”。"
            )
            return result

        checked_any = False
        if has_global:
            try:
                global_data, _ = read_json_object(global_path)
            except JsonFileError:
                result["details"] = "SnowLuma 配置尚不可读"
                return result
            checked_any = True
            if not self._clients_ready(global_data, port, token):
                result["details"] = "SnowLuma 的全局连接配置还没有连向 AstrBot。点“完成连接配置”会自动补上。"
                return result

        for account_path in account_paths:
            try:
                account_data, _ = read_json_object(account_path)
            except JsonFileError:
                continue
            mode = account_data.get("mode")
            if mode not in ("snapshot", "overlay"):
                continue
            if mode == "overlay":
                networks = account_data.get("networks")
                if not isinstance(networks, dict):
                    continue
                clients = networks.get("wsClients")
                if not isinstance(clients, list):
                    # An overlay may leave wsClients to the global config.
                    continue
            checked_any = True
            if not self._clients_ready(account_data, port, token):
                result["details"] = "某个 SnowLuma 账号还没有连向 AstrBot。点“完成连接配置”会自动补上。"
                return result

        if not checked_any:
            result["details"] = "SnowLuma 还没有可用的连接配置。先登录 QQ 并保存连接设置，再点“完成连接配置”。"
            return result
        result["snowluma"] = True
        result["configured"] = True
        result["details"] = "连接已配置"
        return result
