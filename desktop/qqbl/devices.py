"""Paired-phone registry.  Only token hashes are persisted."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .security import sha256_hex

_LAST_SEEN_WRITE_INTERVAL = 60.0
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,80}$")
MAX_DEVICES = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_device_name(value: str) -> str:
    cleaned = "".join(ch for ch in str(value or "") if ch.isprintable() and ch not in "\r\n\t").strip()
    cleaned = cleaned[:48]
    return cleaned or "手机"


def valid_device_id(value: str) -> bool:
    return isinstance(value, str) and bool(_DEVICE_ID_RE.fullmatch(value))


class DeviceStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._records: list[dict[str, Any]] = []
        self._last_write: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return
        items = raw.get("devices") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return
        records: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            token_hash = item.get("token_hash")
            device_id = item.get("device_id")
            if not isinstance(token_hash, str) or len(token_hash) != 64:
                continue
            if not valid_device_id(str(device_id or "")):
                continue
            records.append(
                {
                    "token_hash": token_hash,
                    "device_id": str(device_id),
                    "name": clean_device_name(str(item.get("name") or "手机")),
                    "created_at": str(item.get("created_at") or _now()),
                    "last_seen": str(item.get("last_seen") or ""),
                }
            )
        self._records = records[:MAX_DEVICES]

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"schema": 1, "devices": self._records},
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")
        fd, tmp_name = tempfile.mkstemp(prefix="devices.", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def add(self, token: str, device_id: str, name: str) -> dict[str, Any]:
        if not token or not valid_device_id(device_id):
            raise ValueError("invalid device")
        token_hash = sha256_hex(token)
        now = _now()
        with self._lock:
            self._records = [r for r in self._records if r.get("device_id") != device_id]
            self._records.append(
                {
                    "token_hash": token_hash,
                    "device_id": device_id,
                    "name": clean_device_name(name),
                    "created_at": now,
                    "last_seen": now,
                }
            )
            if len(self._records) > MAX_DEVICES:
                self._records = self._records[-MAX_DEVICES:]
            self._save_locked()
            return self._public_one(self._records[-1])

    def verify(self, token: str) -> bool:
        if not isinstance(token, str) or not 12 <= len(token) <= 512:
            return False
        token_hash = sha256_hex(token)
        found: dict[str, Any] | None = None
        with self._lock:
            for record in self._records:
                if _safe_equal(record.get("token_hash", ""), token_hash):
                    found = record
                    break
            if found is None:
                return False
            now = time.monotonic()
            previous = self._last_write.get(found["device_id"], 0.0)
            if now - previous >= _LAST_SEEN_WRITE_INTERVAL:
                found["last_seen"] = _now()
                self._last_write[found["device_id"]] = now
                try:
                    self._save_locked()
                except OSError:
                    pass
            return True

    def revoke(self, device_id: str) -> bool:
        with self._lock:
            before = len(self._records)
            self._records = [r for r in self._records if r.get("device_id") != device_id]
            if len(self._records) != before:
                self._save_locked()
                self._last_write.pop(device_id, None)
                return True
            return False

    def clear(self) -> None:
        with self._lock:
            if self._records:
                self._records = []
                self._save_locked()

    def list_public(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public_one(record) for record in self._records]

    @staticmethod
    def _public_one(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "device_id": record["device_id"],
            "name": record["name"],
            "created_at": record["created_at"],
            "last_seen": record.get("last_seen", ""),
        }


def _safe_equal(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left.encode("ascii", "ignore"), right.encode("ascii", "ignore"))
