from __future__ import annotations

import json

import pytest

from qqbl.app_state import AppState
from qqbl.errors import InstallError, ServiceError
from qqbl.installer import inspect_snowluma
from qqbl.paths import AppPaths
from qqbl.redaction import DynamicRedactor
from qqbl.services import ServiceManager
from qqbl.store import Store


def _make_snowluma(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "node.exe").write_bytes(b"fake")
    (root / "index.mjs").write_text("// fake\n", encoding="utf-8")
    config = root / "config"
    config.mkdir(exist_ok=True)
    return root, config


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_inspect_detects_first_run_without_requiring_a_qq_account(tmp_path) -> None:
    root, config = _make_snowluma(tmp_path / "snowluma")
    info = inspect_snowluma(root)
    assert info["installed"] is True
    assert info["consent_given"] is False
    assert info["must_change_password"] is None
    assert info["setup_complete"] is False
    assert info["onebot_config"] is False
    assert info["config_initialized"] is True

    _write_json(config / "consent.json", {"version": "2.4.2", "acceptedAt": "2026-12-17T04:00:00Z"})
    _write_json(config / "webui.json", {"mustChangePassword": True})
    info = inspect_snowluma(root)
    assert info["consent_given"] is True
    assert info["must_change_password"] is True
    assert info["setup_complete"] is False

    _write_json(config / "webui.json", {"mustChangePassword": False})
    info = inspect_snowluma(root)
    assert info["must_change_password"] is False
    assert info["setup_complete"] is True
    assert info["onebot_config"] is False


def test_selecting_a_different_snowluma_folder_clears_old_readiness(tmp_path) -> None:
    state = AppState(AppPaths(tmp_path / "home"), start_server=False)
    first, _ = _make_snowluma(tmp_path / "snowluma-a")
    second, _ = _make_snowluma(tmp_path / "snowluma-b")

    state.store.update_settings({"snowluma_terms_confirmed": True})
    state.store.set_secret("snowluma_admin_password", "saved-password")

    info = state.select_snowluma_directory(first)
    assert info["installed"] is True
    assert state.store.get("snowluma_terms_confirmed") is False
    assert state.store.has_secret("snowluma_admin_password") is False

    state.store.update_settings({"snowluma_terms_confirmed": True})
    state.store.set_secret("snowluma_admin_password", "saved-password")
    state.select_snowluma_directory(first)
    assert state.store.get("snowluma_terms_confirmed") is True
    assert state.store.secret("snowluma_admin_password") == "saved-password"

    state.select_snowluma_directory(second)
    assert state.store.get("snowluma_terms_confirmed") is False
    assert state.store.has_secret("snowluma_admin_password") is False


def test_complete_setup_requires_real_snowluma_progress(tmp_path) -> None:
    state = AppState(AppPaths(tmp_path / "home"), start_server=False)
    root, config = _make_snowluma(tmp_path / "snowluma")
    state.select_snowluma_directory(root)

    with pytest.raises(InstallError):
        state.complete_snowluma_setup()

    _write_json(config / "consent.json", {"version": "2.4.2", "acceptedAt": "2026-12-17T04:00:00Z"})
    _write_json(config / "webui.json", {"mustChangePassword": True})
    with pytest.raises(InstallError):
        state.complete_snowluma_setup()

    _write_json(config / "webui.json", {"mustChangePassword": False})
    info = state.complete_snowluma_setup()
    assert info["setup_complete"] is True
    assert state.store.get("snowluma_terms_confirmed") is True


def test_start_setup_mode_turns_on_first_run_mode(tmp_path, monkeypatch) -> None:
    state = AppState(AppPaths(tmp_path / "home"), start_server=False)
    root, _ = _make_snowluma(tmp_path / "snowluma")
    state.select_snowluma_directory(root)

    calls = []

    def snapshot_one(kind):
        assert kind == "snowluma"
        return {"state": "stopped", "installed": True, "ready": False}

    def start(kind, *, setup_mode=False):
        calls.append((kind, setup_mode))
        return {"state": "running", "installed": True, "ready": False}

    monkeypatch.setattr(state.services, "snapshot_one", snapshot_one)
    monkeypatch.setattr(state.services, "start", start)
    result = state.start_snowluma_setup()
    assert calls == [("snowluma", True)]
    assert result["state"] == "running"


def test_running_external_snowluma_is_not_started_twice(tmp_path, monkeypatch) -> None:
    state = AppState(AppPaths(tmp_path / "home"), start_server=False)
    root, _ = _make_snowluma(tmp_path / "snowluma")
    state.select_snowluma_directory(root)

    calls = []
    monkeypatch.setattr(
        state.services,
        "snapshot_one",
        lambda kind: {"state": "external", "installed": True, "ready": False},
    )
    monkeypatch.setattr(
        state.services,
        "start",
        lambda kind, *, setup_mode=False: calls.append((kind, setup_mode)),
    )
    result = state.start_snowluma_setup()
    assert calls == []
    assert result["state"] == "external"


def test_setup_mode_does_not_inherit_snowluma_acceptance(tmp_path, monkeypatch) -> None:
    paths = AppPaths(tmp_path / "home")
    store = Store(paths)
    redactor = DynamicRedactor()
    root, _ = _make_snowluma(tmp_path / "snowluma")
    store.update_settings({"snowluma_dir": str(root)})
    manager = ServiceManager(paths, store, redactor)

    monkeypatch.setenv("SNOWLUMA_ACCEPT_EULA", "1")
    monkeypatch.setenv("SNOWLUMA_ACCEPT_PRIVACY", "1")
    command, env, cwd = manager._build_command("snowluma", setup_mode=True)
    assert command[0] == str(root / "node.exe")
    assert cwd == root
    assert "SNOWLUMA_ACCEPT_EULA" not in env
    assert "SNOWLUMA_ACCEPT_PRIVACY" not in env

    with pytest.raises(ServiceError):
        manager._build_command("snowluma")

    store.update_settings({"snowluma_terms_confirmed": True})
    _, normal_env, _ = manager._build_command("snowluma")
    assert normal_env["SNOWLUMA_ACCEPT_EULA"] == "1"
    assert normal_env["SNOWLUMA_ACCEPT_PRIVACY"] == "1"
