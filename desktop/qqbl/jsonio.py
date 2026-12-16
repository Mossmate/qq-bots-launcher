"""Atomic JSON file helpers that preserve the presence of a UTF-8 BOM.

AstrBot writes its configuration with a BOM while SnowLuma writes plain UTF-8.
Neither consumer cares about the BOM, but preserving what was already there
avoids noisy diffs and keeps other tools that read the files happy.
"""

from __future__ import annotations

import codecs
import json
import os
import tempfile
from pathlib import Path
from typing import Any


class JsonFileError(ValueError):
    pass


def read_json_object(path: Path) -> tuple[dict[str, Any], bool]:
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise JsonFileError(f"无法读取 {Path(path).name}") from exc
    bom = raw.startswith(codecs.BOM_UTF8)
    try:
        text = raw.decode("utf-8-sig")
        data = json.loads(text)
    except (UnicodeError, ValueError) as exc:
        raise JsonFileError(f"{Path(path).name} 不是有效的配置文件") from exc
    if not isinstance(data, dict):
        raise JsonFileError(f"{Path(path).name} 的顶层不是对象")
    return data, bom


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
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


def write_json_object(path: Path, data: dict[str, Any], bom: bool = False) -> None:
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    if bom:
        raw = codecs.BOM_UTF8 + raw
    atomic_write_bytes(path, raw)
