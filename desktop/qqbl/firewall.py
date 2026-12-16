"""Optional, explicitly triggered Windows Firewall rule for phone access."""

from __future__ import annotations

import base64
import subprocess
import sys

from .errors import LauncherError

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def allow_private_firewall(port: int) -> None:
    """Ask Windows (through UAC) for a private-profile inbound rule.

    Nothing here runs automatically.  The user must press the button and
    approve the UAC prompt; the rule is tied to this executable and one TCP
    port on private networks only.
    """
    if not getattr(sys, "frozen", False):
        raise LauncherError("防火墙放行只在打包后的程序中可用。")
    exe = sys.executable.replace("'", "''")
    try:
        port = int(port)
    except (TypeError, ValueError) as exc:
        raise LauncherError("端口不正确。") from exc
    if not 1024 <= port <= 65535:
        raise LauncherError("端口不正确。")
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$rule = 'QQ Bots Launcher'\n"
        "Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule\n"
        f"New-NetFirewallRule -DisplayName $rule -Direction Inbound -Action Allow -Program '{exe}' "
        f"-Protocol TCP -LocalPort {port} -Profile Private -Enabled True | Out-Null\n"
        "exit 0\n"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    outer = (
        "$p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru "
        f"-ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand','{encoded}'); "
        "exit $p.ExitCode"
    )
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", outer],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LauncherError("无法启动防火墙设置。") from exc
    if completed.returncode != 0:
        raise LauncherError("没有添加防火墙规则。如果刚刚取消了管理员权限提示，可以再点一次。")
