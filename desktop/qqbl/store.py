"""Persistent settings and DPAPI-protected secrets."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .paths import AppPaths
from .security import dpapi_protect, dpapi_unprotect


class SecretStoreUnavailable(RuntimeError):
    pass


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class Store:
    """Small settings store plus a DPAPI encrypted secret dictionary.

    Settings are intentionally limited to launcher preferences and locations.
    Credentials, the TLS private key and similar values never enter settings.json.
    """

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.settings: dict[str, Any] = paths.default_settings()
        self.secrets: dict[str, str] = {}
        self.secrets_unreadable = False
        self._load_settings()
        self._load_secrets()

    # ------------------------------------------------------------------
    def _load_settings(self) -> None:
        path = self.paths.settings_file
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            merged = self.paths.default_settings()
            for key in merged:
                if key in raw:
                    merged[key] = raw[key]
            self.settings = merged

    def _load_secrets(self) -> None:
        path = self.paths.secrets_file
        if not path.exists():
            return
        try:
            plain = dpapi_unprotect(path.read_bytes())
            data = json.loads(plain.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("secret payload is not an object")
            self.secrets = {str(key): str(value) for key, value in data.items() if value is not None}
        except Exception:
            self.secrets_unreadable = True
            self.secrets = {}

    def save_settings(self) -> None:
        data = json.dumps(self.settings, ensure_ascii=False, indent=2).encode("utf-8")
        _atomic_write(self.paths.settings_file, data)

    def save_secrets(self) -> None:
        raw = json.dumps(self.secrets, ensure_ascii=False).encode("utf-8")
        blob = dpapi_protect(raw)
        _atomic_write(self.paths.secrets_file, blob)
        self.secrets_unreadable = False

    # ------------------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, default)

    def update_settings(self, values: dict[str, Any]) -> None:
        defaults = self.paths.default_settings()
        for key, value in values.items():
            if key in defaults:
                self.settings[key] = value
        self.save_settings()

    def secret(self, key: str, default: str = "") -> str:
        return self.secrets.get(key, default)

    def has_secret(self, key: str) -> bool:
        return bool(self.secrets.get(key))

    def set_secret(self, key: str, value: str | None) -> None:
        if value:
            self.secrets[key] = str(value)
        else:
            self.secrets.pop(key, None)
        self.save_secrets()

    def delete_secrets(self, *keys: str) -> None:
        changed = False
        for key in keys:
            if key in self.secrets:
                del self.secrets[key]
                changed = True
        if changed:
            self.save_secrets()

    def secret_values(self) -> list[str]:
        """Strings that should never appear in logs or UI error text."""
        values: list[str] = []
        for value in self.secrets.values():
            if not isinstance(value, str):
                continue
            value = value.strip()
            if not value:
                continue
            if "\n" in value:
                # PEM keys are long; add the meaningful lines too so a stray
                # single line is also removed from captured upstream output.
                for line in value.splitlines():
                    if len(line.strip()) >= 24:
                        values.append(line.strip())
            elif len(value) >= 6:
                values.append(value)
        return values
