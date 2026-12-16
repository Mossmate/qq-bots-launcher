"""Simple redacted append-only logs."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

MAX_LOG_BYTES = 2 * 1024 * 1024
KEEP_ROTATIONS = 2


class LogFile:
    """A tiny append-only log writer with rotation and redaction."""

    def __init__(self, path: Path, redact: Callable[[str], str] | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._redact = redact or (lambda value: value)
        self._lock = threading.Lock()

    def _rotate_if_needed(self) -> None:
        try:
            if not self.path.exists() or self.path.stat().st_size < MAX_LOG_BYTES:
                return
            for index in range(KEEP_ROTATIONS, 0, -1):
                source = self.path if index == 1 else self.path.with_name(f"{self.path.name}.{index - 1}")
                target = self.path.with_name(f"{self.path.name}.{index}")
                if source.exists():
                    target.unlink(missing_ok=True)
                    source.replace(target)
        except OSError:
            pass

    def append(self, text: str, prefix_timestamp: bool = True) -> None:
        lines = (text or "").splitlines() or [""]
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            self._rotate_if_needed()
            try:
                with self.path.open("a", encoding="utf-8", errors="replace") as handle:
                    for line in lines:
                        clean = self._redact(line)
                        if prefix_timestamp:
                            handle.write(f"[{timestamp}] {clean}\n")
                        else:
                            handle.write(f"{clean}\n")
            except OSError:
                pass

    def tail(self, lines: int = 200) -> list[str]:
        lines = max(1, min(int(lines), 500))
        try:
            data = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        return data[-lines:]


def child_log_loop(stream, log_file: LogFile) -> None:
    """Read a child's merged output and store redacted lines."""
    try:
        while True:
            raw = stream.readline()
            if not raw:
                break
            if isinstance(raw, bytes):
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            else:
                line = raw.rstrip("\r\n")
            log_file.append(line, prefix_timestamp=False)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass
