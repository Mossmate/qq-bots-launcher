"""Managed child processes for AstrBot and SnowLuma.

The launcher owns only processes it starts.  A listener that belongs to some
other copy of a service is shown as external only when its executable or
working directory matches the configured install root; otherwise the port is
reported as a conflict instead of offering to kill an unrelated program.
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from .applog import LogFile, child_log_loop
from .errors import ExternalProcessError, LauncherError, ServiceError
from .http_utils import http_probe, port_open
from .redaction import DynamicRedactor
from .store import Store

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

SERVICE_TITLES = {"astrbot": "AstrBot", "snowluma": "SnowLuma"}
START_TIMEOUTS = {"astrbot": 180.0, "snowluma": 100.0}
STOP_TIMEOUT = 20.0


def _canonical(path: Path) -> str:
    try:
        return os.path.normcase(str(path.resolve()))
    except OSError:
        return os.path.normcase(str(path))


def _is_within(path_text: str, root: Path) -> bool:
    if not path_text:
        return False
    try:
        child = _canonical(Path(path_text))
        base = _canonical(root)
        return child == base or child.startswith(base + os.sep)
    except (OSError, ValueError):
        return False


def find_pid_on_port(port: int) -> int | None:
    try:
        for connection in psutil.net_connections(kind="tcp"):
            try:
                if connection.status == psutil.CONN_LISTEN and connection.laddr and connection.laddr.port == int(port):
                    if connection.pid:
                        return int(connection.pid)
            except (AttributeError, ValueError):
                continue
    except (psutil.Error, OSError):
        pass
    # netstat fallback works without extra privileges on most Windows setups.
    try:
        completed = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    suffix = f":{int(port)}"
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        local, remote, state, pid = parts[1], parts[2], parts[3], parts[4]
        if state.upper() == "LISTENING" and local.endswith(suffix):
            try:
                return int(pid)
            except ValueError:
                continue
    return None


class ServiceManager:
    def __init__(self, paths, store: Store, redactor: DynamicRedactor) -> None:
        self.paths = paths
        self.store = store
        self.redactor = redactor
        self._procs: dict[str, subprocess.Popen[bytes]] = {}
        self._reader_threads: dict[str, threading.Thread] = {}
        # RLock: restart() holds the lock while calling the public start().
        self._locks = {kind: threading.RLock() for kind in SERVICE_TITLES}
        self._logs: dict[str, LogFile] = {
            kind: LogFile(paths.logs / f"{kind}.log", redactor.redact) for kind in SERVICE_TITLES
        }
        self._temp_dirs: dict[str, Path] = {}

    # ------------------------------------------------------------------
    # locations and commands
    # ------------------------------------------------------------------
    def root(self, kind: str) -> Path:
        if kind == "astrbot":
            return Path(str(self.store.get("astrbot_dir", ""))).expanduser()
        return Path(str(self.store.get("snowluma_dir", ""))).expanduser()

    def port(self, kind: str) -> int:
        if kind == "astrbot":
            return int(self.store.get("astrbot_port", 6185))
        if kind == "snowluma":
            return int(self.store.get("snowluma_port", 5099))
        raise ValueError(kind)

    def astrbot_executable(self) -> Path | None:
        root = self.root("astrbot")
        candidates = (
            root / "venv" / "Scripts" / "astrbot.exe",
            root / ".venv" / "Scripts" / "astrbot.exe",
            root / "Scripts" / "astrbot.exe",
        )
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def snowluma_files(self) -> tuple[Path, Path] | None:
        root = self.root("snowluma")
        node = root / "node.exe"
        script = root / "index.mjs"
        if node.is_file() and script.is_file():
            return node, script
        return None

    def is_installed(self, kind: str) -> bool:
        if kind == "astrbot":
            return self.astrbot_executable() is not None
        if kind == "snowluma":
            return self.snowluma_files() is not None
        return False

    def setup_ready(self, kind: str) -> bool:
        if kind == "snowluma":
            return self.is_installed(kind) and bool(self.store.get("snowluma_terms_confirmed", False))
        return self.is_installed(kind)

    def _build_command(
        self, kind: str, *, setup_mode: bool = False
    ) -> tuple[list[str], dict[str, str], Path]:
        if kind == "astrbot":
            executable = self.astrbot_executable()
            if executable is None:
                raise ServiceError("没有找到 AstrBot 的启动程序，请先完成安装或选择已有目录。")
            root = self.root("astrbot")
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            command = [str(executable), "run", "-p", str(self.port("astrbot"))]
            return command, env, root
        if kind == "snowluma":
            files = self.snowluma_files()
            if files is None:
                raise ServiceError("没有找到 SnowLuma 的 node.exe 或 index.mjs，请检查程序目录。")
            if not setup_mode and not self.store.get("snowluma_terms_confirmed", False):
                raise ServiceError("请先在“安装与配置”里完成 SnowLuma 的首次设置。")
            node, script = files
            root = self.root("snowluma")
            tmp_dir = self.paths.runtime / "snowluma-tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            # Setup mode opens SnowLuma before its paperwork is recorded.  The
            # user must accept the licence in SnowLuma's own page; never make
            # that decision for them through inherited environment variables.
            env.pop("SNOWLUMA_ACCEPT_EULA", None)
            env.pop("SNOWLUMA_ACCEPT_PRIVACY", None)
            if not setup_mode:
                env["SNOWLUMA_ACCEPT_EULA"] = "1"
                env["SNOWLUMA_ACCEPT_PRIVACY"] = "1"
            env.update(
                {
                    "SNOWLUMA_UPDATE_CHECK": "0",
                    "SNOWLUMA_WEBUI_PORT": str(self.port("snowluma")),
                    "TMP": str(tmp_dir),
                    "TEMP": str(tmp_dir),
                }
            )
            return [str(node), str(script)], env, root
        raise ServiceError("未知的服务。")

    def log_file(self, kind: str) -> LogFile:
        if kind not in self._logs:
            raise ServiceError("未知的服务。")
        return self._logs[kind]

    # ------------------------------------------------------------------
    # process identity and status
    # ------------------------------------------------------------------
    def _owned_alive(self, kind: str) -> subprocess.Popen[bytes] | None:
        proc = self._procs.get(kind)
        if proc is None:
            return None
        if proc.poll() is None:
            return proc
        self._procs.pop(kind, None)
        return None

    def _pid_matches_service(self, kind: str, pid: int) -> bool:
        root = self.root(kind)
        try:
            process = psutil.Process(pid)
            name = process.name().lower()
            exe = ""
            try:
                exe = process.exe()
            except (psutil.Error, OSError):
                exe = ""
            try:
                cwd = process.cwd()
            except (psutil.Error, OSError):
                cwd = ""
            try:
                cmdline = " ".join(process.cmdline())
            except (psutil.Error, OSError):
                cmdline = ""
        except (psutil.Error, OSError):
            return False
        cmdline_lower = cmdline.lower()
        if kind == "snowluma":
            if "node" not in name:
                return False
            return bool(
                (exe and _is_within(exe, root))
                or (cwd and _is_within(cwd, root))
                or (root.name.lower() in cmdline_lower and "index.mjs" in cmdline_lower)
            )
        # AstrBot's console wrapper launches Python.  Accept a process whose
        # executable/cwd lives under the configured root and whose name or
        # command line clearly points at AstrBot.
        if not ("python" in name or "astrbot" in name or "astrbot" in cmdline_lower):
            return False
        if exe and _is_within(exe, root):
            return True
        if cwd and _is_within(cwd, root):
            return True
        root_text = str(root).lower()
        return bool(root_text and root_text in cmdline_lower and "astrbot" in cmdline_lower)

    def _port_owner(self, kind: str, port: int) -> tuple[str, int | None]:
        pid = find_pid_on_port(port)
        if pid is None:
            return "port_conflict", None
        if self._pid_matches_service(kind, pid):
            return "external", pid
        return "port_conflict", pid

    def _process_metrics(self, pid: int | None, created: float | None = None) -> tuple[float | None, int | None]:
        if not pid:
            return None, None
        try:
            process = psutil.Process(pid)
            memory = round(process.memory_info().rss / (1024 * 1024), 1)
            started = created if created is not None else process.create_time()
            uptime = max(0, int(time.time() - started))
            return memory, uptime
        except (psutil.Error, OSError):
            return None, None

    def snapshot_one(self, kind: str) -> dict[str, Any]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("未知的服务。")
        port = self.port(kind)
        title = SERVICE_TITLES[kind]
        installed = self.is_installed(kind)
        ready = self.setup_ready(kind) if kind == "snowluma" else installed
        proc = self._owned_alive(kind)
        state = "stopped"
        owned = False
        pid: int | None = None
        message = ""
        created: float | None = None
        if proc is not None:
            owned = True
            pid = proc.pid
            try:
                created = psutil.Process(pid).create_time()
            except (psutil.Error, OSError):
                created = None
            if http_probe(port):
                state = "running"
            else:
                state = "starting"
        elif port_open(port):
            kind_state, owner_pid = self._port_owner(kind, port)
            if kind_state == "external":
                state = "external"
                pid = owner_pid
                if not http_probe(port):
                    state = "port_conflict"
                    message = f"端口 {port} 被其他程序占用"
            else:
                state = "port_conflict"
                pid = owner_pid
                message = f"端口 {port} 被其他程序占用"
        elif not installed:
            state = "not_installed"
        elif not ready:
            state = "needs_import"
            message = "请先完成 SnowLuma 的准备确认"
        memory_mb, uptime_seconds = self._process_metrics(pid, created)
        return {
            "id": kind,
            "title": title,
            "state": state,
            "installed": installed,
            "ready": ready,
            "owned": owned,
            "port": port,
            "pid": pid,
            "memory_mb": memory_mb,
            "uptime_seconds": uptime_seconds,
            "message": message,
        }

    def snapshot(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for kind in ("astrbot", "snowluma"):
            try:
                result.append(self.snapshot_one(kind))
            except Exception:
                result.append(
                    {
                        "id": kind,
                        "title": SERVICE_TITLES.get(kind, kind),
                        "state": "error",
                        "installed": False,
                        "ready": False,
                        "owned": False,
                        "port": 0,
                        "pid": None,
                        "memory_mb": None,
                        "uptime_seconds": None,
                        "message": "状态读取失败",
                    }
                )
        return result

    # ------------------------------------------------------------------
    # process lifecycle
    # ------------------------------------------------------------------
    def _terminate_pid_tree(self, pid: int) -> None:
        try:
            parent = psutil.Process(pid)
        except psutil.NoSuchProcess:
            return
        descendants: list[psutil.Process] = []
        try:
            descendants = parent.children(recursive=True)
        except psutil.Error:
            descendants = []
        for process in descendants:
            try:
                process.terminate()
            except psutil.Error:
                pass
        try:
            parent.terminate()
        except psutil.Error:
            pass
        alive = descendants + [parent]
        _, still_alive = psutil.wait_procs(alive, timeout=6.0)
        for process in still_alive:
            try:
                process.kill()
            except psutil.Error:
                pass

    def _wait_port_closed(self, port: int, timeout: float = STOP_TIMEOUT) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not port_open(port):
                return True
            time.sleep(0.25)
        return not port_open(port)

    def start(self, kind: str, *, setup_mode: bool = False) -> dict[str, Any]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("未知的服务。")
        if setup_mode and kind != "snowluma":
            raise ServiceError("只有 SnowLuma 支持首次设置启动。")
        with self._locks[kind]:
            if not self.is_installed(kind):
                raise ServiceError(f"{SERVICE_TITLES[kind]} 尚未安装。")
            if (
                kind == "snowluma"
                and not setup_mode
                and not self.store.get("snowluma_terms_confirmed", False)
            ):
                raise ServiceError("请先在“安装与配置”里完成 SnowLuma 的首次设置。")
            port = self.port(kind)
            proc = self._owned_alive(kind)
            if proc is not None:
                if http_probe(port):
                    return self.snapshot_one(kind)
                # It is alive from a previous action but not answering yet.
                return self._wait_own_process(kind, proc, port, time.monotonic() + START_TIMEOUTS.get(kind, 120.0))
            elif port_open(port):
                kind_state, _ = self._port_owner(kind, port)
                if kind_state == "external":
                    return self._raise_already_running(kind)
                raise ServiceError(f"端口 {port} 被其他程序占用，无法启动 {SERVICE_TITLES[kind]}。")
            label = f"{SERVICE_TITLES[kind]}（首次设置）" if setup_mode else SERVICE_TITLES[kind]
            self._logs[kind].append(f"准备启动 {label}。")
            try:
                command, env, cwd = self._build_command(kind, setup_mode=setup_mode)
            except ServiceError:
                raise
            if not cwd.exists():
                raise ServiceError(f"{SERVICE_TITLES[kind]} 的目录不存在，请检查设置。")
            flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            try:
                process = subprocess.Popen(
                    command,
                    cwd=str(cwd),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=flags,
                )
            except OSError:
                self._logs[kind].append("无法启动进程。")
                raise ServiceError(f"无法启动 {SERVICE_TITLES[kind]}，请检查程序目录是否完整。") from None
            self._procs[kind] = process
            reader = threading.Thread(
                target=self._reader,
                args=(kind, process),
                name=f"qqbl-log-{kind}",
                daemon=True,
            )
            self._reader_threads[kind] = reader
            reader.start()
            return self._wait_own_process(kind, process, port, time.monotonic() + START_TIMEOUTS.get(kind, 120.0))

    def _wait_own_process(
        self,
        kind: str,
        process: subprocess.Popen[bytes],
        port: int,
        deadline: float,
    ) -> dict[str, Any]:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self._procs.pop(kind, None)
                self._logs[kind].append(f"{SERVICE_TITLES[kind]} 启动后退出，退出码 {process.returncode}。")
                raise ServiceError(f"{SERVICE_TITLES[kind]} 启动后退出，请查看日志。")
            if http_probe(port):
                self._logs[kind].append(f"{SERVICE_TITLES[kind]} 已就绪。")
                return self.snapshot_one(kind)
            time.sleep(0.35)
        self._logs[kind].append(f"等待 {SERVICE_TITLES[kind]} 启动超时。")
        self._terminate_pid_tree(process.pid)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        self._procs.pop(kind, None)
        raise ServiceError(f"等待 {SERVICE_TITLES[kind]} 启动超时。")

    def _raise_already_running(self, kind: str) -> dict[str, Any]:
        raise ServiceError(f"{SERVICE_TITLES[kind]} 已经在运行。")

    def _reader(self, kind: str, process: subprocess.Popen[bytes]) -> None:
        if process.stdout is not None:
            child_log_loop(process.stdout, self._logs[kind])
        try:
            code = process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            code = None
        if code is not None:
            self._logs[kind].append(f"{SERVICE_TITLES[kind]} 进程已退出，退出码 {code}。")

    def stop(self, kind: str, allow_external: bool = False) -> dict[str, Any]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("未知的服务。")
        with self._locks[kind]:
            port = self.port(kind)
            proc = self._owned_alive(kind)
            if proc is not None:
                self._logs[kind].append(f"正在停止 {SERVICE_TITLES[kind]}。")
                self._terminate_pid_tree(proc.pid)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                self._procs.pop(kind, None)
                if not self._wait_port_closed(port):
                    raise ServiceError(f"{SERVICE_TITLES[kind]} 没有在预期时间内停止。")
                self._logs[kind].append(f"{SERVICE_TITLES[kind]} 已停止。")
                return self.snapshot_one(kind)
            if not port_open(port):
                return self.snapshot_one(kind)
            owner_state, pid = self._port_owner(kind, port)
            if owner_state != "external":
                raise ServiceError(f"端口 {port} 被其他程序占用，不能从启动器停止它。")
            if not allow_external:
                raise ExternalProcessError(
                    f"{SERVICE_TITLES[kind]} 是外部启动的，继续停止前需要确认。"
                )
            if pid:
                self._logs[kind].append(f"正在停止外部启动的 {SERVICE_TITLES[kind]}。")
                self._terminate_pid_tree(pid)
            if not self._wait_port_closed(port):
                raise ServiceError(f"{SERVICE_TITLES[kind]} 没有在预期时间内停止。")
            self._logs[kind].append(f"外部启动的 {SERVICE_TITLES[kind]} 已停止。")
            return self.snapshot_one(kind)

    def restart(self, kind: str, allow_external: bool = False) -> dict[str, Any]:
        if kind not in SERVICE_TITLES:
            raise ServiceError("未知的服务。")
        with self._locks[kind]:
            port = self.port(kind)
            if self._owned_alive(kind) is None and port_open(port):
                owner_state, _ = self._port_owner(kind, port)
                if owner_state == "external" and not allow_external:
                    raise ExternalProcessError(
                        f"{SERVICE_TITLES[kind]} 是外部启动的，重启前需要确认。"
                    )
            self._stop_locked(kind, allow_external=allow_external)
            return self.start(kind)

    def _stop_locked(self, kind: str, allow_external: bool = False) -> dict[str, Any] | None:
        """Stop while already holding the per-service lock."""
        port = self.port(kind)
        proc = self._owned_alive(kind)
        if proc is not None:
            self._logs[kind].append(f"正在停止 {SERVICE_TITLES[kind]}。")
            self._terminate_pid_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            self._procs.pop(kind, None)
            if not self._wait_port_closed(port):
                raise ServiceError(f"{SERVICE_TITLES[kind]} 没有在预期时间内停止。")
            self._logs[kind].append(f"{SERVICE_TITLES[kind]} 已停止。")
            return None
        if not port_open(port):
            return None
        owner_state, pid = self._port_owner(kind, port)
        if owner_state != "external":
            raise ServiceError(f"端口 {port} 被其他程序占用，不能从启动器停止它。")
        if not allow_external:
            raise ExternalProcessError(f"{SERVICE_TITLES[kind]} 是外部启动的，继续停止前需要确认。")
        if pid:
            self._logs[kind].append(f"正在停止外部启动的 {SERVICE_TITLES[kind]}。")
            self._terminate_pid_tree(pid)
        if not self._wait_port_closed(port):
            raise ServiceError(f"{SERVICE_TITLES[kind]} 没有在预期时间内停止。")
        self._logs[kind].append(f"外部启动的 {SERVICE_TITLES[kind]} 已停止。")
        return None

    def stop_owned(self) -> None:
        """Shut down only processes started by this copy of the launcher."""
        for kind in ("snowluma", "astrbot"):
            proc = self._owned_alive(kind)
            if proc is None:
                continue
            try:
                self._terminate_pid_tree(proc.pid)
                proc.wait(timeout=8)
            except (psutil.Error, OSError, subprocess.SubprocessError):
                pass
            self._procs.pop(kind, None)
            port = self.port(kind)
            self._wait_port_closed(port, timeout=8)

    def last_logs(self, kind: str, lines: int = 12) -> list[str]:
        try:
            return self.log_file(kind).tail(lines)
        except LauncherError:
            return []
