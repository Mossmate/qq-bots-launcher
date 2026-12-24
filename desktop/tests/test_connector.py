from __future__ import annotations

import json

import pytest

from qqbl.connector import CLIENT_NAME, ConnectionManager
from qqbl.errors import LauncherError
from qqbl.paths import AppPaths
from qqbl.store import Store


def _paths_and_store(tmp_path, port: int = 6201):
    paths = AppPaths(tmp_path / "home")
    store = Store(paths)
    astrbot = tmp_path / "astrbot"
    snowluma = tmp_path / "snowluma"
    (astrbot / "data").mkdir(parents=True)
    (snowluma / "config").mkdir(parents=True)
    store.update_settings(
        {
            "astrbot_dir": str(astrbot),
            "snowluma_dir": str(snowluma),
            "onebot_port": port,
        }
    )
    return store, astrbot, snowluma


def _write_json(path, data, bom: bool = False) -> None:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + raw)


def test_configure_preserves_unrelated_fields_and_is_idempotent(tmp_path) -> None:
    store, astrbot, snowluma = _paths_and_store(tmp_path, 6201)
    token = "existing-onebot-token-1234567890"
    astrbot_config = {
        "dashboard": {"port": 6185, "username": "astrbot"},
        "platform": [
            {
                "id": "keep-me",
                "type": "aiocqhttp",
                "enable": False,
                "ws_reverse_host": "0.0.0.0",
                "ws_reverse_port": 1234,
                "ws_reverse_token": token,
                "extra": {"keep": True},
            }
        ],
        "unrelated": {"value": ["keep"]},
    }
    astrbot_file = astrbot / "data" / "cmd_config.json"
    _write_json(astrbot_file, astrbot_config, bom=True)

    global_file = snowluma / "config" / "onebot.json"
    _write_json(
        global_file,
        {
            "networks": {
                "httpServers": [{"name": "http-keep"}],
                "wsClients": [
                    {"name": "other", "url": "ws://127.0.0.1:3001/ws", "accessToken": "other-token"},
                ],
                "wsServers": [],
            },
            "custom": "keep",
        },
    )
    overlay_a = snowluma / "config" / "onebot_10001.json"
    _write_json(
        overlay_a,
        {
            "mode": "overlay",
            "networks": {
                "wsClients": [
                    {"name": "shared", "url": "ws://localhost:6201/ws", "accessToken": "old", "extra": 7}
                ]
            },
            "custom": "keep-overlay",
        },
    )
    overlay_b = snowluma / "config" / "onebot_10002.json"
    _write_json(overlay_b, {"mode": "overlay", "networks": {"wsClients": []}})
    overlay_untouched = snowluma / "config" / "onebot_10003.json"
    _write_json(overlay_untouched, {"mode": "overlay", "networks": {"wsClients": "not-a-list"}, "x": 1})
    malformed = snowluma / "config" / "onebot_10004.json"
    malformed.write_bytes(b"not json")

    manager = ConnectionManager(store)
    result = manager.configure()
    assert result == {"port": 6201, "changed_files": 4, "created_astrbot_adapter": False}
    assert token not in json.dumps(result)
    assert store.secret("onebot_token") == token

    written_astrbot = json.loads(astrbot_file.read_text(encoding="utf-8-sig"))
    platform = written_astrbot["platform"][0]
    assert platform["id"] == "keep-me"
    assert platform["enable"] is True
    assert platform["ws_reverse_host"] == "127.0.0.1"
    assert platform["ws_reverse_port"] == 6201
    assert platform["ws_reverse_token"] == token
    assert platform["extra"] == {"keep": True}
    assert written_astrbot["unrelated"] == {"value": ["keep"]}
    assert astrbot_file.read_bytes().startswith(b"\xef\xbb\xbf")

    global_written = json.loads(global_file.read_text(encoding="utf-8"))
    clients = global_written["networks"]["wsClients"]
    assert len(clients) == 2
    assert clients[0]["name"] == "other"
    new_client = next(item for item in clients if item.get("name") == CLIENT_NAME)
    assert new_client["url"] == "ws://127.0.0.1:6201/ws"
    assert new_client["accessToken"] == token
    assert new_client["role"] == "Universal"
    assert new_client["messageFormat"] == "array"
    assert new_client["reportSelfMessage"] is False
    assert new_client["reconnectIntervalMs"] == 5000
    assert new_client["enabled"] is True
    assert global_written["custom"] == "keep"

    overlay_a_written = json.loads(overlay_a.read_text(encoding="utf-8"))
    client_a = next(item for item in overlay_a_written["networks"]["wsClients"] if item.get("name") == "shared")
    assert client_a["accessToken"] == token
    assert client_a["url"] == "ws://127.0.0.1:6201/ws"
    assert client_a["extra"] == 7
    assert overlay_a_written["custom"] == "keep-overlay"
    assert len(json.loads(overlay_b.read_text(encoding="utf-8"))["networks"]["wsClients"]) == 1
    assert json.loads(overlay_untouched.read_text(encoding="utf-8"))["networks"]["wsClients"] == "not-a-list"
    assert malformed.read_bytes() == b"not json"

    status = manager.status()
    assert status["configured"] is True
    assert status["astrbot"] is True
    assert status["snowluma"] is True
    assert status["details"] == "连接已配置"
    assert manager.configure()["changed_files"] == 0

    # Breaking an overlay must be detected and repaired.
    overlay_b_written = json.loads(overlay_b.read_text(encoding="utf-8"))
    overlay_b_written["networks"]["wsClients"][0]["accessToken"] = "broken"
    _write_json(overlay_b, overlay_b_written)
    broken_status = manager.status()
    assert broken_status["configured"] is False
    assert broken_status["details"]
    assert manager.configure()["changed_files"] == 1
    assert manager.status()["configured"] is True
    repaired = json.loads(overlay_b.read_text(encoding="utf-8"))
    assert repaired["networks"]["wsClients"][0]["accessToken"] == token


def test_configure_creates_adapter_and_generates_a_shared_token(tmp_path) -> None:
    store, astrbot, snowluma = _paths_and_store(tmp_path, 6202)
    astrbot_file = astrbot / "data" / "cmd_config.json"
    _write_json(astrbot_file, {"platform": [], "keep": "yes"})
    global_file = snowluma / "config" / "onebot.json"
    _write_json(global_file, {"networks": {"wsClients": []}, "keep": 1})

    manager = ConnectionManager(store)
    result = manager.configure()
    assert result["created_astrbot_adapter"] is True
    assert result["changed_files"] == 2
    token = store.secret("onebot_token")
    assert len(token) >= 32

    astrbot_written = json.loads(astrbot_file.read_text(encoding="utf-8"))
    entry = astrbot_written["platform"][0]
    assert entry["id"] == "aiocqhttp"
    assert entry["type"] == "aiocqhttp"
    assert entry["enable"] is True
    assert entry["ws_reverse_port"] == 6202
    assert entry["ws_reverse_token"] == token
    snow_written = json.loads(global_file.read_text(encoding="utf-8"))
    client = snow_written["networks"]["wsClients"][0]
    assert client["accessToken"] == token
    assert snow_written["keep"] == 1
    assert manager.status()["configured"] is True


def test_missing_inputs_raise_clear_errors(tmp_path) -> None:
    store, astrbot, snowluma = _paths_and_store(tmp_path, 6203)
    manager = ConnectionManager(store)
    with pytest.raises(LauncherError, match="AstrBot"):
        manager.configure()

    _write_json(astrbot / "data" / "cmd_config.json", {"platform": []})
    with pytest.raises(LauncherError, match="SnowLuma"):
        manager.configure()


def test_configure_uses_per_account_snapshot_without_global_file(tmp_path) -> None:
    """SnowLuma 2.4.2 may store only onebot_<QQ>.json with mode=snapshot.

    Such a file replaces the global onebot.json, so the launcher must patch the
    account file itself instead of waiting for a global file that never appears.
    """
    store, astrbot, snowluma = _paths_and_store(tmp_path, 6204)
    token = "existing-token-for-snapshot-123456"
    astrbot_file = astrbot / "data" / "cmd_config.json"
    _write_json(
        astrbot_file,
        {
            "platform": [
                {
                    "id": "default",
                    "type": "aiocqhttp",
                    "enable": True,
                    "ws_reverse_host": "0.0.0.0",
                    "ws_reverse_port": 6199,
                    "ws_reverse_token": token,
                }
            ]
        },
    )
    account_file = snowluma / "config" / "onebot_10001.json"
    _write_json(
        account_file,
        {
            "mode": "snapshot",
            "networks": {
                "httpServers": [{"name": "http-default"}],
                "httpClients": [],
                "wsServers": [{"name": "ws-default"}],
                "wsClients": [],
            },
            "statusCommand": {"enabled": True, "swallow": False, "cooldownSeconds": 5, "trigger": "#sl"},
            "historySync": {"enabled": False},
            "notifications": {"channelIds": []},
        },
    )

    manager = ConnectionManager(store)
    assert manager.snowluma_config_available() is True
    result = manager.configure()
    assert result == {"port": 6204, "changed_files": 2, "created_astrbot_adapter": False}
    assert not (snowluma / "config" / "onebot.json").exists()

    written = json.loads(account_file.read_text(encoding="utf-8"))
    assert written["mode"] == "snapshot"
    assert written["statusCommand"]["trigger"] == "#sl"
    client = written["networks"]["wsClients"][0]
    assert client["url"] == "ws://127.0.0.1:6204/ws"
    assert client["accessToken"] == token
    assert client["role"] == "Universal"
    assert client["messageFormat"] == "array"
    assert client["reportSelfMessage"] is False
    assert client["reconnectIntervalMs"] == 5000
    assert client["enabled"] is True
    assert manager.status()["configured"] is True

    broken = json.loads(account_file.read_text(encoding="utf-8"))
    broken["networks"]["wsClients"][0]["accessToken"] = "wrong-token"
    _write_json(account_file, broken)
    broken_status = manager.status()
    assert broken_status["configured"] is False
    assert "完成连接配置" in broken_status["details"]
    assert manager.configure()["changed_files"] == 1
    assert manager.status()["configured"] is True
