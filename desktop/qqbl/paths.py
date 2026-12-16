"""Application directories and defaults.

Nothing in this module points at a particular machine: the home directory is
derived from the executable location (or an explicit override for tests and
development).  The component installers always start from these defaults and
the user can change the directories in the desktop application.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any

HOME_ENV = "QQBOTS_LAUNCHER_HOME"

DEFAULT_ASTRBOT_PORT = 6185
DEFAULT_SNOWLUMA_PORT = 5099
DEFAULT_ONEBOT_PORT = 6199
DEFAULT_SERVER_PORT = 8765

DEFAULT_PORTS = {
    "astrbot_port": DEFAULT_ASTRBOT_PORT,
    "snowluma_port": DEFAULT_SNOWLUMA_PORT,
    "onebot_port": DEFAULT_ONEBOT_PORT,
    "server_port": DEFAULT_SERVER_PORT,
}

PORT_SETTING_KEYS = tuple(DEFAULT_PORTS)


class PathsError(RuntimeError):
    pass


def _writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".qqbl-write-", dir=directory, delete=True):
            return True
    except OSError:
        return False


def _fallback_home() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "QQBotsLauncher"
    return Path.home() / ".qqbots-launcher"


class AppPaths:
    """Resolved locations for one running copy of the application."""

    def __init__(self, home: Path | None = None) -> None:
        self.fallback_from: Path | None = None
        self.fallback_home: Path | None = None
        if home is None:
            override = os.environ.get(HOME_ENV)
            if override:
                home = Path(override).expanduser()
                if not _writable(home):
                    raise PathsError("指定的程序目录不可写")
            elif getattr(sys, "frozen", False):
                home = Path(sys.executable).resolve().parent
                if not _writable(home):
                    self.fallback_from = home
                    home = _fallback_home()
                    if not _writable(home):
                        raise PathsError("找不到可写的数据目录")
                    self.fallback_home = home
            else:
                # desktop/qqbl/paths.py -> project root
                home = Path(__file__).resolve().parents[2]
                if not _writable(home):
                    self.fallback_from = home
                    home = _fallback_home()
                    if not _writable(home):
                        raise PathsError("找不到可写的数据目录")
                    self.fallback_home = home
        else:
            home = Path(home).expanduser()
            if not _writable(home):
                raise PathsError("指定的程序目录不可写")
        self.home = home.resolve()
        self.data = self.home / "data"
        self.logs = self.data / "logs"
        self.components = self.home / "components"
        self.runtime = self.data / "runtime"
        for directory in (self.data, self.logs, self.components, self.runtime):
            directory.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    @property
    def settings_file(self) -> Path:
        return self.data / "settings.json"

    @property
    def secrets_file(self) -> Path:
        return self.data / "secrets.bin"

    @property
    def devices_file(self) -> Path:
        return self.data / "devices.json"

    @property
    def guide_file(self) -> Path:
        return self.resource_file("guide.zh.json")

    @property
    def icon_file(self) -> Path:
        ico = self.resource_file("icon.ico")
        return ico if ico.exists() else self.resource_file("icon.png")

    @property
    def uv_binary(self) -> Path | None:
        for candidate in (
            self.resource_file(Path("bin") / "uv.exe"),
            self.resource_file(Path("bin") / "uv"),
        ):
            if candidate.is_file():
                return candidate
        # A PATH installation is useful while developing; packaged builds ship
        # the binary above so a clean PC does not need uv pre-installed.
        for entry in os.environ.get("PATH", "").split(os.pathsep):
            if not entry:
                continue
            candidate = Path(entry) / "uv.exe"
            if candidate.is_file():
                return candidate
        return None

    def resource_file(self, relative: str | Path) -> Path:
        relative = Path(relative)
        if getattr(sys, "frozen", False):
            base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
            # PyInstaller one-dir builds also keep added files under _internal.
            for candidate in (base / "resources" / relative, base / relative):
                if candidate.exists():
                    return candidate
            return base / "resources" / relative
        return Path(__file__).resolve().parent.parent / "resources" / relative

    # ------------------------------------------------------------------
    def default_settings(self) -> dict[str, Any]:
        return {
            "astrbot_dir": str(self.components / "astrbot"),
            "snowluma_dir": str(self.components / "snowluma"),
            **DEFAULT_PORTS,
            "theme": "system",
            "start_services_on_start": False,
            "autostart": False,
            "close_to_tray": True,
            "server_enabled": False,
            "apk_path": "",
            "snowluma_terms_confirmed": False,
        }

    def bundled_apk(self) -> Path | None:
        """APK shipped next to the desktop program, if one is present."""
        candidates: list[Path] = []
        if getattr(sys, "frozen", False):
            roots = [Path(sys.executable).resolve().parent]
        else:
            roots = [self.home, self.home / "dist"]
        for root in roots:
            try:
                if not root.is_dir():
                    continue
                candidates.extend(root.glob("QQBotsLauncher*.apk"))
            except OSError:
                continue
        candidates = [path for path in candidates if path.is_file()]
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.stat().st_mtime)

    def resolve_apk(self, configured: str) -> Path | None:
        if configured:
            try:
                value = Path(configured).expanduser().resolve()
                if value.is_file() and value.suffix.lower() == ".apk":
                    return value
            except OSError:
                pass
        return self.bundled_apk()
