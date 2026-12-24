"""Install AstrBot into an isolated environment and import existing services.

SnowLuma is intentionally never downloaded or extracted by the launcher.  The
user prepares it themselves (including its licence prompts); this module only
validates an existing directory and inspects an existing AstrBot directory.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .errors import InstallCancelled, InstallError, LauncherError
from .jsonio import JsonFileError, read_json_object, write_json_object
from .security import generate_password

ASTRBOT_VERSION = "4.29.4"
ASTRBOT_WHEEL_NAME = "astrbot-4.29.4-py3-none-any.whl"
ASTRBOT_WHEEL_URL = (
    "https://files.pythonhosted.org/packages/b2/82/"
    "e7834f2b0f3347c2f7bef532ee7ecfea780a79df143016efd9442ab65075/"
    "astrbot-4.29.4-py3-none-any.whl"
)
ASTRBOT_WHEEL_SHA256 = "189e9b07bff6fb91fe0ebaa3e9273af6b028f190023dcc43cbbbe4d3ec00a5b5"
ASTRBOT_ADMIN_USERNAME = "astrbot"
# 依赖安装优先走国内可访问的 PyPI 镜像，失败后再回退到官方 PyPI。
# 也可以用环境变量 QQBOTS_LAUNCHER_PYPI_INDEX 指定自己的镜像地址。
PYPI_INDEXES = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://pypi.org/simple",
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

ProgressCallback = Callable[[str, int | None], None]
LoggerCallback = Callable[[str], None]


def _emit(progress: ProgressCallback | None, text: str, percent: int | None = None) -> None:
    if progress is not None:
        progress(text, percent)


def _pypi_indexes() -> list[str]:
    candidates: list[str] = []
    override = os.environ.get("QQBOTS_LAUNCHER_PYPI_INDEX", "").strip()
    if override.startswith(("https://", "http://")):
        candidates.append(override)
    for index in PYPI_INDEXES:
        if index not in candidates:
            candidates.append(index)
    return candidates


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise InstallCancelled("已取消安装。")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tail_lines(text: str, count: int = 8) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    return "；".join(lines[-count:])[:600]


def _run_command(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    title: str,
    cancel: threading.Event | None = None,
    logger: LoggerCallback | None = None,
) -> str:
    _check_cancel(cancel)
    if logger:
        logger(f"{title}…")
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
    except OSError as exc:
        raise InstallError(f"{title}失败：无法启动安装工具。") from exc
    deadline = time.monotonic() + timeout
    output = ""
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate_process_tree(process.pid)
                raise InstallError(f"{title}超时。请检查网络后重试。")
            try:
                output, _ = process.communicate(timeout=min(0.4, remaining))
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    _terminate_process_tree(process.pid)
                    try:
                        process.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        pass
                    raise InstallCancelled("已取消安装。") from None
    finally:
        if process.poll() is None:
            _terminate_process_tree(process.pid)
    if process.returncode != 0:
        detail = _tail_lines(output)
        message = f"{title}失败"
        if detail:
            message += f"：{detail}"
        if logger:
            logger(message)
        raise InstallError(message)
    if logger:
        logger(f"{title}完成")
    return output


def _terminate_process_tree(pid: int) -> None:
    try:
        import psutil

        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.Error:
                pass
        try:
            parent.terminate()
        except psutil.Error:
            pass
        _, alive = psutil.wait_procs(children + [parent], timeout=5)
        for proc in alive:
            try:
                proc.kill()
            except psutil.Error:
                pass
    except Exception:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def _download(
    url: str,
    destination: Path,
    expected_sha256: str,
    progress: ProgressCallback | None,
    cancel: threading.Event | None,
) -> None:
    _check_cancel(cancel)
    if destination.is_file():
        if _sha256_file(destination) == expected_sha256:
            _emit(progress, "已找到下载好的 AstrBot 安装包", 55)
            return
        try:
            destination.unlink()
        except OSError:
            pass
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    try:
        partial.unlink()
    except OSError:
        pass
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "QQBotsLauncher/1.0"},
    )
    _emit(progress, "正在下载 AstrBot 安装包", 50)
    try:
        with urllib.request.urlopen(request, timeout=45) as response, partial.open("wb") as handle:
            total_header = response.headers.get("Content-Length")
            try:
                total = int(total_header) if total_header else 0
            except ValueError:
                total = 0
            read = 0
            last_emit = 0.0
            while True:
                _check_cancel(cancel)
                chunk = response.read(1024 * 128)
                if not chunk:
                    break
                handle.write(chunk)
                read += len(chunk)
                now = time.monotonic()
                if total and now - last_emit > 0.25:
                    percent = 52 + int(read * 16 / total)
                    _emit(progress, f"正在下载 AstrBot 安装包（{read // (1024 * 1024)} MB）", min(percent, 68))
                    last_emit = now
    except InstallCancelled:
        try:
            partial.unlink()
        except OSError:
            pass
        raise
    except (urllib.error.URLError, OSError, ValueError) as exc:
        try:
            partial.unlink()
        except OSError:
            pass
        raise InstallError("下载 AstrBot 安装包失败，请检查网络连接后重试。") from exc
    if _sha256_file(partial) != expected_sha256:
        try:
            partial.unlink()
        except OSError:
            pass
        raise InstallError("AstrBot 安装包校验值不正确，已取消安装。")
    os.replace(partial, destination)
    _emit(progress, "AstrBot 安装包校验通过", 70)


def _pbkdf2_password(password: str) -> str:
    import secrets

    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 600000
    ).hex()
    return f"pbkdf2_sha256$600000${salt}${digest}"


def _dashboard_hash_fields(password: str) -> dict[str, str]:
    return {
        "password": hashlib.md5(password.encode("utf-8")).hexdigest(),
        "pbkdf2_password": _pbkdf2_password(password),
    }


def _find_astrbot_executable(root: Path) -> Path | None:
    for relative in (
        Path("venv") / "Scripts" / "astrbot.exe",
        Path(".venv") / "Scripts" / "astrbot.exe",
        Path("Scripts") / "astrbot.exe",
    ):
        candidate = root / relative
        if candidate.is_file():
            return candidate
    return None


def _remove_tree_contents(root: Path) -> None:
    """Delete what we created without following links outside root."""
    for child in list(root.iterdir()):
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


class AstrBotInstaller:
    def __init__(self, paths, store) -> None:
        self.paths = paths
        self.store = store

    # ------------------------------------------------------------------
    def validate_root(self, root: Path) -> Path:
        try:
            target = root.expanduser().resolve()
        except OSError as exc:
            raise InstallError("选择的目录不可用。") from exc
        if target == target.anchor or len(target.parts) < 2:
            raise InstallError("请选择更具体的安装目录。")
        return target

    def _prepare_target(self, target: Path) -> bool:
        existed = target.exists()
        if existed:
            if not target.is_dir():
                raise InstallError("目标路径不是文件夹，请重新选择。")
            try:
                has_anything = any(target.iterdir())
            except OSError as exc:
                raise InstallError("无法读取目标文件夹，请检查权限。") from exc
            if has_anything:
                raise InstallError("目标文件夹不是空的，请选择空文件夹，或使用“导入已有安装”。")
        else:
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise InstallError("无法创建安装目录，请检查路径和权限。") from exc
        return existed

    def install(
        self,
        target_dir: Path,
        dashboard_port: int,
        progress: ProgressCallback | None = None,
        cancel: threading.Event | None = None,
        logger: LoggerCallback | None = None,
    ) -> dict[str, Any]:
        target = self.validate_root(target_dir)
        if not (1024 <= int(dashboard_port) <= 65535):
            raise InstallError("请填写可用的面板端口。")
        existed_before = self._prepare_target(target)
        uv_binary = self.paths.uv_binary
        if uv_binary is None:
            raise InstallError("找不到安装工具 uv，请确认程序文件完整。")
        uv = str(uv_binary)
        temp_dir = target / ".tmp"
        try:
            temp_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise InstallError("无法在安装目录里创建临时文件夹，请检查路径和权限。") from exc
        env = os.environ.copy()
        env.update(
            {
                "UV_PYTHON_INSTALL_DIR": str(target / "python"),
                "UV_CACHE_DIR": str(self.paths.runtime / "cache" / "uv"),
                "UV_NO_PROGRESS": "1",
                "UV_HTTP_TIMEOUT": "120",
                "TMP": str(temp_dir),
                "TEMP": str(temp_dir),
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            }
        )
        try:
            _emit(progress, "正在准备 Python 运行环境", 20)
            _run_command(
                [uv, "python", "install", "3.12"],
                cwd=target,
                env=env,
                timeout=1200,
                title="准备 Python 运行环境",
                cancel=cancel,
                logger=logger,
            )
            _emit(progress, "正在创建独立的 Python 环境", 45)
            _run_command(
                [uv, "venv", "--python", "3.12", "--managed-python", str(target / "venv")],
                cwd=target,
                env=env,
                timeout=300,
                title="创建 Python 环境",
                cancel=cancel,
                logger=logger,
            )
            _emit(progress, "正在下载 AstrBot 安装包", 50)
            cache_dir = self.paths.runtime / "cache" / "downloads"
            wheel = cache_dir / ASTRBOT_WHEEL_NAME
            _download(ASTRBOT_WHEEL_URL, wheel, ASTRBOT_WHEEL_SHA256, progress, cancel)
            _emit(progress, "正在安装 AstrBot", 65)
            python_exe = target / "venv" / "Scripts" / "python.exe"
            if not python_exe.is_file():
                raise InstallError("Python 环境没有创建成功。")
            last_error: InstallError | None = None
            for index in _pypi_indexes():
                _check_cancel(cancel)
                if logger:
                    logger(f"尝试软件源：{index}")
                try:
                    _run_command(
                        [
                            uv,
                            "pip",
                            "install",
                            "--python",
                            str(python_exe),
                            "--default-index",
                            index,
                            str(wheel),
                        ],
                        cwd=target,
                        env=env,
                        timeout=900,
                        title="安装 AstrBot 及其依赖",
                        cancel=cancel,
                        logger=logger,
                    )
                    last_error = None
                    break
                except InstallCancelled:
                    raise
                except InstallError as exc:
                    last_error = exc
                    if logger:
                        logger(f"软件源安装失败，将尝试下一个：{exc}")
            if last_error is not None:
                raise InstallError("安装 AstrBot 及其依赖失败，请检查网络连接后重试。") from last_error
            _emit(progress, "正在初始化 AstrBot 配置", 88)
            executable = _find_astrbot_executable(target)
            if executable is None:
                raise InstallError("AstrBot 安装完成，但没有找到启动程序。")
            password = generate_password(24)
            init_env = env.copy()
            init_env["ASTRBOT_DASHBOARD_INITIAL_PASSWORD"] = password
            _run_command(
                [str(executable), "init", "-y"],
                cwd=target,
                env=init_env,
                timeout=300,
                title="初始化 AstrBot 配置",
                cancel=cancel,
                logger=logger,
            )
            config_path = target / "data" / "cmd_config.json"
            if not config_path.is_file():
                raise InstallError("AstrBot 配置没有初始化成功。")
            data, bom = read_json_object(config_path)
            import copy

            data = copy.deepcopy(data)
            dashboard = data.get("dashboard")
            if not isinstance(dashboard, dict):
                dashboard = {}
                data["dashboard"] = dashboard
            dashboard.update(
                {
                    "host": "127.0.0.1",
                    "port": int(dashboard_port),
                    "username": ASTRBOT_ADMIN_USERNAME,
                    "password_change_required": False,
                    "password_storage_upgraded": True,
                }
            )
            dashboard.update(_dashboard_hash_fields(password))
            write_json_object(config_path, data, bom=bom)
            self.store.set_secret("astrbot_admin_username", ASTRBOT_ADMIN_USERNAME)
            self.store.set_secret("astrbot_admin_password", password)
            shutil.rmtree(temp_dir, ignore_errors=True)
            _emit(progress, "AstrBot 安装完成", 100)
            if logger:
                logger(f"AstrBot {ASTRBOT_VERSION} 安装完成")
            return {
                "root": str(target),
                "port": int(dashboard_port),
                "username": ASTRBOT_ADMIN_USERNAME,
                "version": ASTRBOT_VERSION,
            }
        except BaseException:
            if existed_before:
                if target.is_dir():
                    _remove_tree_contents(target)
            else:
                shutil.rmtree(target, ignore_errors=True)
            raise

    # ------------------------------------------------------------------
    def import_existing(self, root_dir: Path) -> dict[str, Any]:
        root = Path(root_dir).expanduser().resolve()
        if not root.is_dir():
            raise InstallError("选择的目录不存在。")
        executable = _find_astrbot_executable(root)
        if executable is None:
            raise InstallError("这个目录里没有找到 AstrBot 的启动程序。")
        if not (root / ".astrbot").is_dir():
            raise InstallError("这个目录看起来不是 AstrBot 的安装目录，请检查后再试。")
        config_path = root / "data" / "cmd_config.json"
        if not config_path.is_file():
            raise InstallError("这个 AstrBot 目录还没有初始化配置。")
        try:
            data, _ = read_json_object(config_path)
        except JsonFileError as exc:
            raise InstallError(str(exc)) from exc
        dashboard = data.get("dashboard")
        port = 6185
        username = ASTRBOT_ADMIN_USERNAME
        if isinstance(dashboard, dict):
            try:
                value = int(dashboard.get("port", port))
                if 1024 <= value <= 65535:
                    port = value
            except (TypeError, ValueError):
                pass
            if isinstance(dashboard.get("username"), str) and dashboard["username"].strip():
                username = dashboard["username"].strip()
        return {
            "root": str(root),
            "port": port,
            "username": username,
        }


def _snowluma_config_json(path: Path) -> dict[str, Any]:
    """Read an optional SnowLuma config file, returning an empty dict on failure."""
    try:
        if not path.is_file():
            return {}
        data, _ = read_json_object(path)
        return data if isinstance(data, dict) else {}
    except (OSError, JsonFileError):
        return {}


def inspect_snowluma(root_dir: Path) -> dict[str, Any]:
    """Inspect an extracted SnowLuma folder without changing or launching it.

    The first-run paperwork lives in SnowLuma's own ``config`` directory.  In
    particular a OneBot connection file is only created after the user signs in
    to QQ, so its absence must not be treated as "SnowLuma is not installed".
    """
    root = Path(root_dir).expanduser().resolve()
    if not root.is_dir():
        raise InstallError("没有找到 SnowLuma 目录，请检查选择的路径。")
    node = root / "node.exe"
    script = root / "index.mjs"
    if not node.is_file() or not script.is_file():
        raise InstallError("这个目录里没有完整的 SnowLuma，请确认解压的是 Windows 完整版。")
    config_dir = root / "config"
    consent = _snowluma_config_json(config_dir / "consent.json")
    webui = _snowluma_config_json(config_dir / "webui.json")
    consent_given = bool(
        str(consent.get("version", "")).strip() and str(consent.get("acceptedAt", "")).strip()
    )
    raw_change = webui.get("mustChangePassword")
    must_change_password: bool | None = raw_change if isinstance(raw_change, bool) else None
    setup_complete = consent_given and must_change_password is False
    log_dir = root / "logs"
    latest_log = ""
    if log_dir.is_dir():
        candidates: list[tuple[float, str]] = []
        try:
            for path in log_dir.glob("*.log"):
                if path.is_file():
                    candidates.append((path.stat().st_mtime, str(path)))
        except OSError:
            candidates = []
        if candidates:
            latest_log = max(candidates)[1]
    version = ""
    for name in ("package.json", "release.json"):
        path = root / name
        if not path.is_file():
            continue
        try:
            data, _ = read_json_object(path)
            candidate = data.get("version")
            if isinstance(candidate, str) and candidate:
                version = candidate
                break
        except JsonFileError:
            continue
    return {
        "root": str(root),
        "version": version,
        "installed": True,
        "config_dir": str(config_dir),
        "log_dir": str(log_dir),
        "latest_log": latest_log,
        "consent_given": consent_given,
        "must_change_password": must_change_password,
        "setup_complete": setup_complete,
        "config_initialized": config_dir.is_dir(),
        "onebot_config": (config_dir / "onebot.json").is_file(),
    }
