"""Per-user Windows startup registration (no administrator rights needed)."""

from __future__ import annotations

import sys

from .errors import LauncherError

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "QQBotsLauncher"


def set_autostart(enabled: bool) -> None:
    if not getattr(sys, "frozen", False):
        raise LauncherError("开机自启只在打包后的程序中可用。")
    try:
        import winreg
    except ImportError as exc:  # pragma: no cover - Windows only
        raise LauncherError("当前系统不支持开机自启。") from exc
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                command = f'"{sys.executable}" --minimized'
                winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, _VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        raise LauncherError("更新开机自启设置失败。") from exc
