"""The five pages shown in the desktop window.

Pages only talk to the launcher state and the shared widgets.  Anything that
can take time (installing, starting a service, writing connection settings)
goes through ``window.run_task`` so the window stays responsive.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import qrcode
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QIntValidator, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..errors import (
    ExternalProcessError,
    InstallCancelled,
)
from .common import (
    InlineNotice,
    LogDialog,
    LoginInfoDialog,
    StatusBadge,
    ask_confirm,
    ask_credentials,
    body_label,
    button,
    card,
    field_row,
    format_memory,
    format_timestamp,
    format_uptime,
    hint_label,
    page_header,
    read_guide,
    open_path,
    open_url,
)
from .theme import THEME_LABELS


# SnowLuma 的官方 Release 页面已经不可访问。这里固定到社区归档页，
# 避免按钮随着一个已经不存在的上游地址失效。
SNOWLUMA_RELEASES = "https://github.com/TomyJan/SnowLuma/releases/tag/v2.4.2"


# ----------------------------------------------------------------------
# Shared page scaffolding
# ----------------------------------------------------------------------
class BasePage(QWidget):
    key = ""

    def __init__(self, window, title: str, subtitle: str) -> None:
        super().__init__()
        self.window = window
        self.state = window.state
        self.setObjectName("Page")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        scroll = self.scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("Content")
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(30, 24, 30, 28)
        self.content_layout.setSpacing(14)
        self.content_layout.addWidget(page_header(title, subtitle))

        self.alert = InlineNotice()
        self.alert.setObjectName("Notice")
        self.content_layout.addWidget(self.alert)

        self.body_layout = QVBoxLayout()
        self.body_layout.setSpacing(14)
        self.content_layout.addLayout(self.body_layout)
        self.content_layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    def _show_error(self, exc: BaseException, prefix: str = "") -> None:
        text = self.state.redactor.redact(str(exc).strip()) or "操作没有完成，请稍后再试。"
        self.alert.show_text(f"{prefix}{text}", "danger")
        self.scroll.verticalScrollBar().setValue(0)

    def _notice(self, text: str, tone: str = "success") -> None:
        self.alert.show_text(text, tone)
        self.scroll.verticalScrollBar().setValue(0)

    def notify(self, text: str, tone: str = "success") -> None:
        """Called by the window for background work that started outside the page."""
        self.alert.show_text(text, tone)

    def tick(self) -> None:
        """Called periodically while this page is visible."""

    def on_show(self) -> None:
        """Called when the page becomes the visible page."""

    # ------------------------------------------------------------------
    def _pick_directory(self, caption: str, start: str = "") -> str:
        start_dir = start.strip() or str(self.state.paths.components)
        result = QFileDialog.getExistingDirectory(self, caption, start_dir)
        return result or ""

    @staticmethod
    def _card_box(title: str = "") -> tuple[QFrame, QVBoxLayout]:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        if title:
            heading = QLabel(title)
            heading.setObjectName("CardTitle")
            layout.addWidget(heading)
        return frame, layout

    @staticmethod
    def _line_edit(text: str = "", placeholder: str = "") -> QLineEdit:
        edit = QLineEdit(text)
        edit.setPlaceholderText(placeholder)
        return edit

    @staticmethod
    def _set_path_text(edit: QLineEdit, value: str) -> None:
        edit.setText(value)
        edit.setCursorPosition(0)
        edit.setToolTip(value)

    @staticmethod
    def _port_edit(value: Any, parent: QWidget) -> QLineEdit:
        edit = QLineEdit(str(value))
        edit.setValidator(QIntValidator(1024, 65535, parent))
        edit.setMaxLength(5)
        return edit

    @staticmethod
    def _directory_row(edit: QLineEdit, browse_button: QPushButton) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(edit, 1)
        row.addWidget(browse_button)
        return holder


# ----------------------------------------------------------------------
# 启动管理
# ----------------------------------------------------------------------
STATE_TEXT = {
    "running": ("运行中", "success"),
    "stopped": ("已停止", "neutral"),
    "starting": ("正在启动", "warning"),
    "stopping": ("正在停止", "warning"),
    "restarting": ("正在重启", "warning"),
    "external": ("外部启动", "info"),
    "port_conflict": ("端口被占用", "warning"),
    "not_installed": ("未安装", "neutral"),
    "needs_import": ("待导入", "neutral"),
    "error": ("状态异常", "danger"),
}

SERVICE_DESCRIPTIONS = {
    "astrbot": "会话框架和插件运行在这里。模型、人格和插件在它自己的面板里修改。",
    "snowluma": "负责和 QQ 客户端通信，再通过 OneBot 把消息交给 AstrBot。",
}


class ServicesPage(BasePage):
    key = "services"

    def __init__(self, window) -> None:
        super().__init__(
            window,
            "启动管理",
            "在这里启动或停止 AstrBot 和 SnowLuma，并看到它们现在的运行情况。",
        )
        self._busy = False
        self._refreshing = False
        self._refresh_pending = False
        # Action currently in flight for each service, used to show transitions
        # such as "正在启动" until the next real snapshot arrives.
        self._pending_actions: dict[str, str] = {}
        self._cards: dict[str, dict[str, Any]] = {}

        top = QHBoxLayout()
        top.setSpacing(8)
        self.start_all_button = button("全部启动", "PrimaryButton")
        self.stop_all_button = button("全部停止", "SecondaryButton")
        self.start_all_button.clicked.connect(lambda: self._run_all("start"))
        self.stop_all_button.clicked.connect(lambda: self._run_all("stop"))
        top.addWidget(self.start_all_button)
        top.addWidget(self.stop_all_button)
        top.addStretch(1)
        self.body_layout.addLayout(top)

        for kind in ("astrbot", "snowluma"):
            self._build_service_card(kind)

    def _build_service_card(self, kind: str) -> None:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("AstrBot" if kind == "astrbot" else "SnowLuma")
        title.setObjectName("CardTitle")
        badge = StatusBadge()
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(badge)
        layout.addLayout(header)

        description = body_label(SERVICE_DESCRIPTIONS[kind])
        layout.addWidget(description)

        meta = hint_label("")
        layout.addWidget(meta)

        note = hint_label("")
        note.setVisible(False)
        layout.addWidget(note)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        start_button = button("启动", "PrimaryButton")
        stop_button = button("停止", "SecondaryButton")
        restart_button = button("重启", "SecondaryButton")
        panel_button = button("打开面板", "SecondaryButton")
        login_button = button("登录信息", "SecondaryButton")
        log_button = button("查看日志", "QuietButton")
        start_button.clicked.connect(lambda: self._run_single(kind, "start"))
        stop_button.clicked.connect(lambda: self._run_single(kind, "stop"))
        restart_button.clicked.connect(lambda: self._run_single(kind, "restart"))
        panel_button.clicked.connect(lambda: self._open_panel(kind))
        login_button.clicked.connect(lambda: self._open_login_info(kind))
        log_button.clicked.connect(lambda: self._open_logs(kind))
        for widget in (
            start_button,
            stop_button,
            restart_button,
            panel_button,
            login_button,
            log_button,
        ):
            actions.addWidget(widget)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.body_layout.addWidget(frame)
        self._cards[kind] = {
            "frame": frame,
            "badge": badge,
            "meta": meta,
            "note": note,
            "start": start_button,
            "stop": stop_button,
            "restart": restart_button,
            "panel": panel_button,
            "login": login_button,
            "log": log_button,
        }
        for widget in (start_button, stop_button, restart_button, panel_button, login_button, log_button):
            widget.setEnabled(False)

    def refresh(self) -> None:
        """Ask for a snapshot on a worker thread; never probe ports here."""
        if self._refreshing:
            self._refresh_pending = True
            return
        self._refreshing = True

        def work(progress):
            return self.state.service_snapshot()

        def done(snapshots):
            self._refreshing = False
            self._apply_snapshots(snapshots)
            if self._refresh_pending:
                self._refresh_pending = False
                self.refresh()

        def failed(exc):
            self._refreshing = False
            self._show_error(exc, "读取服务状态失败：")
            if self._refresh_pending:
                self._refresh_pending = False
                self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _apply_snapshots(self, snapshots: list[dict[str, Any]]) -> None:
        seen = set()
        for snapshot in snapshots:
            kind = snapshot.get("id")
            if kind in self._cards:
                seen.add(kind)
                self._apply_snapshot(snapshot)
        for kind in self._cards:
            if kind not in seen:
                self._apply_snapshot(
                    {
                        "id": kind,
                        "title": "AstrBot" if kind == "astrbot" else "SnowLuma",
                        "state": "error",
                        "installed": False,
                        "ready": False,
                        "port": 0,
                        "pid": None,
                        "memory_mb": None,
                        "uptime_seconds": None,
                        "message": "状态读取失败",
                    }
                )

    def _apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        kind = snapshot["id"]
        card_widgets = self._cards.get(kind)
        if card_widgets is None:
            return
        state = str(snapshot.get("state") or "stopped")
        display_state = self._display_state(kind, state)
        label, tone = STATE_TEXT.get(display_state, (display_state, "neutral"))
        card_widgets["badge"].set_state(label, tone)

        pid = snapshot.get("pid")
        port = snapshot.get("port") or 0
        if state in ("running", "starting", "external"):
            pieces = []
            if pid:
                pieces.append(f"PID {pid}")
            if port:
                pieces.append(f"端口 {port}")
            if snapshot.get("memory_mb"):
                pieces.append(f"内存 {format_memory(snapshot.get('memory_mb'))}")
            if snapshot.get("uptime_seconds") is not None:
                pieces.append(f"运行 {format_uptime(snapshot.get('uptime_seconds'))}")
            meta_text = "  ·  ".join(pieces)
        elif state == "stopped" and snapshot.get("installed"):
            meta_text = f"已停止  ·  端口 {port}" if port else "已停止"
        else:
            meta_text = f"端口 {port}" if port else ""
        meta = card_widgets["meta"]
        if meta.text() != meta_text:
            meta.setText(meta_text)
        if meta.isHidden() == bool(meta_text):
            meta.setVisible(bool(meta_text))

        note = str(snapshot.get("message") or "").strip()
        if state == "external":
            note = "这项服务是在启动器外面打开的。停止或重启前会先问一下你。"
        elif state == "not_installed" or state == "needs_import":
            note = snapshot.get("message") or "先到“安装与配置”里完成准备。"
        note = self.state.redactor.redact(note) if note else ""
        note_label = card_widgets["note"]
        if note_label.text() != note:
            note_label.setText(note)
        if note_label.isHidden() == bool(note):
            note_label.setVisible(bool(note))
        note_label.setTextFormat(Qt.TextFormat.PlainText)

        installed = bool(snapshot.get("installed"))
        ready = bool(snapshot.get("ready"))
        busy = self._busy
        card_widgets["start"].setEnabled(
            not busy and ready and state in ("stopped", "error")
        )
        card_widgets["stop"].setEnabled(
            not busy and state in ("running", "starting", "external")
        )
        card_widgets["restart"].setEnabled(
            not busy and state in ("running", "external")
        )
        card_widgets["panel"].setEnabled(
            not busy and state in ("running", "external")
        )
        card_widgets["login"].setEnabled(not busy and installed)
        card_widgets["log"].setEnabled(not busy)

    def _display_state(self, kind: str, actual: str) -> str:
        """Overlay an in-flight action on the last observed service state."""
        pending = self._pending_actions.get(kind)
        if not pending:
            return actual
        # Real problems must stay visible instead of being masked by a spinner.
        if actual in ("port_conflict", "not_installed", "needs_import", "error"):
            return actual
        if pending == "start":
            return actual if actual in ("running", "external") else "starting"
        if pending == "stop":
            return actual if actual == "stopped" else "stopping"
        if pending == "restart":
            return "restarting" if actual != "external" else "external"
        return actual

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.start_all_button.setEnabled(not busy)
        self.stop_all_button.setEnabled(not busy)
        self.refresh()

    # ------------------------------------------------------------------
    def _run_single(self, kind: str, action: str, allow_external: bool = False) -> None:
        if self._busy:
            return
        self.alert.clear()
        self._pending_actions[kind] = action
        self._set_busy(True)
        label = {"start": "正在启动", "stop": "正在停止", "restart": "正在重启"}.get(action, "正在操作")
        title = "AstrBot" if kind == "astrbot" else "SnowLuma"
        self._notice(f"{title} {label}…", "info")
        self.state.log(f"{label} {kind}。")

        def work(progress):
            return self.state.service_action(kind, action, allow_external=allow_external)

        def done(result):
            self._pending_actions.pop(kind, None)
            self._set_busy(False)
            title = result.get("title") if isinstance(result, dict) else kind
            verb = {"start": "已经启动。", "stop": "已经停止。", "restart": "已经重新启动。"}.get(action, "操作完成。")
            self._notice(f"{title} {verb}")
            self.refresh()

        def failed(exc):
            self._pending_actions.pop(kind, None)
            self._set_busy(False)
            if isinstance(exc, ExternalProcessError) and not allow_external and action != "start":
                title = "AstrBot" if kind == "astrbot" else "SnowLuma"
                confirmed = ask_confirm(
                    self,
                    "有外部启动的服务",
                    f"{title} 是在启动器外面打开的。继续会先把它停掉，再按启动器的方式重新启动。要继续吗？",
                    "继续",
                )
                if confirmed:
                    self._run_single(kind, action, allow_external=True)
                else:
                    self._notice("已取消，服务保持原样。", "info")
                    return
                return
            self._show_error(exc)

        self.window.run_task(work, on_success=done, on_error=failed)

    def _run_all(self, action: str, allow_external: bool = False) -> None:
        if self._busy:
            return
        self.alert.clear()
        for kind in ("astrbot", "snowluma"):
            self._pending_actions[kind] = action
        self._set_busy(True)
        label = {"start": "正在启动", "stop": "正在停止", "restart": "正在重启"}.get(action, "正在操作")
        self._notice(f"所选服务{label}…", "info")

        def work(progress):
            return self.state.all_services(action, allow_external=allow_external, progress=progress)

        def done(result):
            self._pending_actions.clear()
            self._set_busy(False)
            errors = result.get("errors") or []
            if errors:
                self._notice("有些服务没有完成，详情见下面：\n" + "\n".join(errors), "warning")
            elif action == "start":
                self._notice("启动操作已经完成。")
            else:
                self._notice("停止操作已经完成。")
            self.refresh()

        def failed(exc):
            self._pending_actions.clear()
            self._set_busy(False)
            if isinstance(exc, ExternalProcessError) and not allow_external:
                if ask_confirm(
                    self,
                    "有外部启动的服务",
                    "有服务是在启动器外面打开的。继续会先把它们停掉。要继续吗？",
                    "继续",
                ):
                    self._run_all(action, allow_external=True)
                else:
                    self._notice("已取消，服务保持原样。", "info")
                return
            self._show_error(exc)

        def progress(text, percent):
            self.state.log(text)

        self.window.run_task(
            work, on_success=done, on_error=failed, on_progress=progress
        )

    def _open_panel(self, kind: str) -> None:
        if not open_url(self.state.service_panel_url(kind)):
            self._notice("无法打开浏览器，可以在浏览器里手动访问：" + self.state.service_panel_url(kind), "warning")

    def _open_login_info(self, kind: str) -> None:
        title = "AstrBot" if kind == "astrbot" else "SnowLuma"
        dialog = LoginInfoDialog(self.window, self.state, kind, title)
        dialog.exec()

    def _open_logs(self, kind: str) -> None:
        title = "AstrBot" if kind == "astrbot" else "SnowLuma"
        dialog = LogDialog(self.window, self.state, kind, title)
        dialog.show()
        self._log_dialog = getattr(self, "_log_dialog", [])
        self._log_dialog.append(dialog)

    def on_show(self) -> None:
        self.refresh()

    def tick(self) -> None:
        # Keep polling during actions so services can show their transitional
        # states (for example "正在启动" while AstrBot is still booting).
        self.refresh()


# ----------------------------------------------------------------------
# 安装与配置
# ----------------------------------------------------------------------
class SetupPage(BasePage):
    key = "setup"

    def __init__(self, window) -> None:
        super().__init__(
            window,
            "安装与配置",
            "把 AstrBot 和 SnowLuma 准备好，再让它们通过 OneBot 连起来。按下面的顺序做就行。",
        )
        self._busy = False
        self._refreshing = False
        self._refresh_pending = False
        self._cancel_event: threading.Event | None = None
        self._progress_kind = ""
        self._snowluma_setup: dict[str, Any] = {}
        self._snowluma_state = ""
        self._auto_web_opened = False

        self._build_progress()
        self._build_astrbot_card()
        self._build_snowluma_card()
        self._build_connection_card()
        self._load_fields_from_store()

    # ------------------------------------------------------------------
    def _build_progress(self) -> None:
        self.progress_wrap = QWidget()
        layout = QVBoxLayout(self.progress_wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.progress_label = hint_label("")
        layout.addWidget(self.progress_label)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setMinimumHeight(8)
        row.addWidget(self.progress_bar, 1)
        self.cancel_button = button("取消安装", "SecondaryButton")
        self.cancel_button.clicked.connect(self._cancel_operation)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.progress_wrap.setVisible(False)
        self.body_layout.addWidget(self.progress_wrap)

    def _step_header(self, layout: QVBoxLayout, number: str, title: str) -> StatusBadge:
        row = QHBoxLayout()
        row.setSpacing(10)
        number_label = QLabel(number)
        number_label.setObjectName("StepNum")
        number_label.setFixedSize(26, 26)
        number_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading = QLabel(title)
        heading.setObjectName("CardTitle")
        badge = StatusBadge()
        row.addWidget(number_label)
        row.addWidget(heading)
        row.addStretch(1)
        row.addWidget(badge)
        layout.addLayout(row)
        return badge

    def _build_astrbot_card(self) -> None:
        frame, layout = self._card_box()
        self.astrbot_badge = self._step_header(layout, "1", "装好 AstrBot")
        layout.addWidget(
            body_label(
                "程序会下载 Python 3.12 和官方 AstrBot，把它装进你选的文件夹，并生成新的面板管理员账号。第一次需要联网，会花几分钟。"
            )
        )
        self.astrbot_dir_edit = self._line_edit()
        self.astrbot_dir_edit.setPlaceholderText("AstrBot 的安装目录")
        self.choose_astrbot_button = button("选择目录", "SecondaryButton")
        self.choose_astrbot_button.clicked.connect(self._choose_astrbot_dir)
        layout.addWidget(
            field_row(
                "安装目录",
                self._directory_row(self.astrbot_dir_edit, self.choose_astrbot_button),
            )
        )
        self.astrbot_port_edit = self._port_edit("", self)
        self.astrbot_port_edit.setMaximumWidth(120)
        layout.addWidget(field_row("面板端口", self.astrbot_port_edit))
        self.astrbot_hint = hint_label("")
        self.astrbot_hint.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.astrbot_hint)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.import_astrbot_button = button("导入已有安装", "SecondaryButton")
        self.import_astrbot_button.clicked.connect(self._import_astrbot)
        self.install_astrbot_button = button("安装 AstrBot", "PrimaryButton")
        self.install_astrbot_button.clicked.connect(self._install_astrbot)
        row.addWidget(self.import_astrbot_button)
        row.addWidget(self.install_astrbot_button)
        layout.addLayout(row)
        self.body_layout.addWidget(frame)

    def _build_snowluma_card(self) -> None:
        frame, layout = self._card_box()
        self.snowluma_badge = self._step_header(layout, "2", "准备 SnowLuma")
        layout.addWidget(
            body_label(
                "SnowLuma 的许可协议要你自己在它的网页里同意，启动器不会替你接受。跟着下面几步做，第一次设置完就能点“完成并导入”。"
            )
        )
        manual = body_label(
            "1. 点“打开下载页”，下载 Windows 完整版压缩包，解压到一个好找的文件夹，建议放在程序旁边的 components/snowluma。\n"
            "2. 回来点“选择解压目录”，选中那个文件夹。\n"
            "3. 点“启动 SnowLuma 并打开网页”。如果 SnowLuma 已经在运行，启动器会自动打开它的网页。\n"
            "4. 在打开的 SnowLuma 网页里同意协议，用初始密码登录并按提示改好密码。\n"
            "5. 回到这里，等徽标变成“待导入”，再点“完成并导入”。"
        )
        manual.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(manual)
        self.snowluma_dir_edit = self._line_edit()
        self.snowluma_dir_edit.setReadOnly(True)
        self.snowluma_dir_edit.setPlaceholderText("点右边按钮选择解压后的 SnowLuma 文件夹")
        self.choose_snowluma_button = button("选择解压目录", "SecondaryButton")
        self.choose_snowluma_button.clicked.connect(self._choose_snowluma_dir)
        layout.addWidget(
            field_row(
                "程序目录",
                self._directory_row(self.snowluma_dir_edit, self.choose_snowluma_button),
            )
        )
        self.snowluma_password_hint = InlineNotice()
        self.snowluma_password_hint.show_text(
            "初始密码不在启动器里。如果是自己双击 launcher.bat 启动的，看 SnowLuma 的黑色启动窗口，"
            "里面会写 Initial WebUI Credentials 和一行密码（用户名通常是 admin）。"
            "如果是从启动器启动的、没有黑色窗口，就点“打开日志文件夹”，打开最新的 snowluma-日期.log 搜同样的英文。"
            "第一次登录后 SnowLuma 会要求改密码，改完初始密码就失效了。",
            "info",
        )
        layout.addWidget(self.snowluma_password_hint)
        self.snowluma_hint = hint_label("")
        self.snowluma_hint.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.snowluma_hint)
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.download_button = button("打开下载页", "SecondaryButton")
        self.download_button.setToolTip("打开社区归档的 SnowLuma v2.4.2 下载页（非官方）")
        self.download_button.clicked.connect(self._open_snowluma_download)
        self.snowluma_log_button = button("打开日志文件夹", "SecondaryButton")
        self.snowluma_log_button.setToolTip("打开 SnowLuma 的日志文件夹，初始密码通常写在这里的最新日志中")
        self.snowluma_log_button.clicked.connect(self._open_snowluma_logs)
        self.snowluma_log_button.setEnabled(False)
        tools.addWidget(self.download_button)
        tools.addWidget(self.snowluma_log_button)
        tools.addStretch(1)
        self.snowluma_start_button = button("启动 SnowLuma 并打开网页", "SecondaryButton")
        self.snowluma_start_button.clicked.connect(self._snowluma_open_or_start)
        self.snowluma_start_button.setEnabled(False)
        tools.addWidget(self.snowluma_start_button)
        layout.addLayout(tools)
        row = QHBoxLayout()
        row.addStretch(1)
        self.import_snowluma_button = button("完成并导入", "PrimaryButton")
        self.import_snowluma_button.setToolTip("在 SnowLuma 网页里完成协议确认并改好密码后，才能点这里")
        self.import_snowluma_button.setEnabled(False)
        self.import_snowluma_button.clicked.connect(self._import_snowluma)
        row.addWidget(self.import_snowluma_button)
        layout.addLayout(row)
        self.snowluma_help_hint = hint_label(
            "如果实在不会操作，请向你的AI Agent寻求帮助。"
        )
        layout.addWidget(self.snowluma_help_hint)
        self.body_layout.addWidget(frame)

    def _build_connection_card(self) -> None:
        frame, layout = self._card_box()
        self.connection_badge = self._step_header(layout, "3", "完成连接配置")
        layout.addWidget(
            body_label(
                "确认 AstrBot 的 OneBot 接入和 SnowLuma 的连接指向彼此。第一次连接前，要先在 SnowLuma 的面板里登录 QQ 并保存连接设置；"
                "之后回到这里点一下，启动器会给这个 QQ 账号补上连向 AstrBot 的设置。"
                "SnowLuma 还没运行时，先到“启动管理”里启动它。写配置前会先停掉正在运行的服务，完成后自动重新启动。"
            )
        )
        self.connection_detail = hint_label("")
        self.connection_detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.connection_detail)
        self.connection_hint = hint_label("")
        layout.addWidget(self.connection_hint)
        row = QHBoxLayout()
        row.addStretch(1)
        self.connect_button = button("完成连接配置", "PrimaryButton")
        self.connect_button.clicked.connect(lambda: self._configure_connection(False))
        row.addWidget(self.connect_button)
        layout.addLayout(row)
        self.body_layout.addWidget(frame)

    # ------------------------------------------------------------------
    def _load_fields_from_store(self) -> None:
        store = self.state.store
        self._set_path_text(self.astrbot_dir_edit, str(store.get("astrbot_dir", "")))
        self.astrbot_port_edit.setText(str(store.get("astrbot_port", 6185)))
        self._set_path_text(self.snowluma_dir_edit, str(store.get("snowluma_dir", "")))
        self.connection_hint.setText(
            f"OneBot 接入端口是 {store.get('onebot_port', 6199)}，可以在“设置”里修改。"
        )

    def _refresh_fields_after_install(self) -> None:
        store = self.state.store
        self._set_path_text(self.astrbot_dir_edit, str(store.get("astrbot_dir", "")))
        self.astrbot_port_edit.setText(str(store.get("astrbot_port", 6185)))
        self._set_path_text(self.snowluma_dir_edit, str(store.get("snowluma_dir", "")))

    def _choose_astrbot_dir(self) -> None:
        selected = self._pick_directory("选择 AstrBot 安装目录", self.astrbot_dir_edit.text())
        if selected:
            self._set_path_text(self.astrbot_dir_edit, selected)

    def _choose_snowluma_dir(self) -> None:
        selected = self._pick_directory("选择 SnowLuma 解压目录", self.snowluma_dir_edit.text())
        if not selected:
            return
        try:
            info = self.state.select_snowluma_directory(selected)
        except Exception as exc:
            self._show_error(exc)
            return
        self._set_path_text(self.snowluma_dir_edit, str(info.get("root") or selected))
        self._auto_web_opened = False
        self._notice("已选择 SnowLuma 文件夹。接着按第 3 步启动它，完成网页里的首次设置。", "info")
        self.refresh()

    def _open_snowluma_download(self) -> None:
        if not open_url(SNOWLUMA_RELEASES):
            self._notice(
                "打不开浏览器，可以在浏览器里手动访问：" + SNOWLUMA_RELEASES,
                "warning",
            )

    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool, cancellable: bool = False, label: str = "") -> None:
        self._busy = busy
        editable = (
            self.astrbot_dir_edit,
            self.astrbot_port_edit,
        )
        for widget in editable:
            widget.setEnabled(not busy)
        for widget in (
            self.choose_astrbot_button,
            self.install_astrbot_button,
            self.import_astrbot_button,
            self.choose_snowluma_button,
            self.download_button,
            self.snowluma_log_button,
            self.snowluma_start_button,
            self.import_snowluma_button,
            self.connect_button,
        ):
            widget.setEnabled(not busy)
        self.progress_wrap.setVisible(busy)
        if not busy:
            self._cancel_event = None
            self.cancel_button.setVisible(False)
            self.cancel_button.setEnabled(True)
            return
        self.progress_label.setText(label or "正在处理，请稍等…")
        self._cancel_event = threading.Event()
        self.cancel_button.setVisible(cancellable)
        self.cancel_button.setEnabled(cancellable)
        self.cancel_button.setText("取消安装")
        if cancellable:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
        else:
            self.progress_bar.setRange(0, 0)
        self.refresh()

    def _on_progress(self, text: str, percent: Any) -> None:
        if not self._busy:
            return
        safe_text = self.state.redactor.redact(str(text))
        self.progress_label.setText(safe_text)
        if percent is None:
            self.progress_bar.setRange(0, 0)
        else:
            try:
                value = max(0, min(100, int(percent)))
            except (TypeError, ValueError):
                return
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(value)

    def _cancel_operation(self) -> None:
        if self._cancel_event is None:
            return
        self._cancel_event.set()
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("正在取消…")
        self.progress_label.setText("正在取消安装，请稍等…")

    # ------------------------------------------------------------------
    def _install_astrbot(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        target_text = self.astrbot_dir_edit.text().strip()
        port_text = self.astrbot_port_edit.text().strip()
        if not target_text:
            self._notice("先选一下 AstrBot 的安装目录。", "warning")
            return
        target = Path(target_text).expanduser()
        try:
            if target.exists():
                if not target.is_dir():
                    self._notice("这个位置是一个文件，请选择一个文件夹。", "warning")
                    return
                if any(target.iterdir()):
                    self._notice(
                        "这个目录不是空的。全新安装需要一个空文件夹；如果里面已经是 AstrBot，请点“导入已有安装”。",
                        "warning",
                    )
                    return
        except OSError as exc:
            self._notice(f"无法检查这个目录：{exc}", "danger")
            return
        try:
            port = self.state.validate_port(port_text, "AstrBot 面板端口")
        except Exception as exc:
            self._notice(str(exc), "warning")
            return

        self._set_busy(True, cancellable=True, label="准备安装 AstrBot…")
        cancel_event = self._cancel_event

        def work(progress):
            return self.state.install_astrbot(
                target, port, progress=progress, cancel=cancel_event
            )

        def done(result):
            self._set_busy(False)
            self._refresh_fields_after_install()
            self._notice("AstrBot 已经装好了。接下来准备 SnowLuma。")
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            if isinstance(exc, InstallCancelled):
                self._notice("已取消安装。", "info")
                self.refresh()
                return
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed, on_progress=self._on_progress)

    def _import_astrbot(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        directory = self._pick_directory("选择已有的 AstrBot 目录", self.astrbot_dir_edit.text())
        if not directory:
            return
        current = self.state.panel_credentials("astrbot")
        username, password, choice = ask_credentials(
            self,
            "导入已有 AstrBot",
            "如果记得 AstrBot 面板的管理员账号和密码，可以顺手填上，以后用“打开面板”会方便一些。暂时不填就点“跳过”。",
            username=current.get("username") or "astrbot",
            allow_skip=True,
        )
        if choice == "cancel":
            return
        save_credentials = choice == "save"

        self._set_busy(True, label="正在检查 AstrBot 目录…")

        def work(progress):
            return self.state.import_astrbot(
                directory,
                username if save_credentials else None,
                password if save_credentials else None,
            )

        def done(result):
            self._set_busy(False)
            self._refresh_fields_after_install()
            if not self.state.credentials_available("astrbot"):
                self._notice(
                    "AstrBot 目录已导入。登录信息还没保存，需要时可以在“启动管理”的 AstrBot 卡片上点“登录信息”补上。",
                    "warning",
                )
            else:
                self._notice("AstrBot 已经导入。")
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _snowluma_is_running(self) -> bool:
        return self._snowluma_state in ("running", "starting", "external")

    def _open_snowluma_web(self, *, auto: bool = False) -> bool:
        url = self.state.service_panel_url("snowluma")
        if open_url(url):
            return True
        if auto:
            self._notice(
                "SnowLuma 已经启动，但没能自动打开浏览器。请手动打开 " + url,
                "warning",
            )
        else:
            self._notice("打不开浏览器，请手动在浏览器里输入：" + url, "warning")
        return False

    def _open_snowluma_logs(self) -> None:
        log_dir = str((self._snowluma_setup or {}).get("log_dir") or "")
        if not log_dir or not Path(log_dir).is_dir():
            self._notice("还没有 SnowLuma 的日志。先按第 3 步启动一次 SnowLuma。", "warning")
            return
        if not open_path(log_dir):
            self._notice("打不开资源管理器。日志文件夹在：" + log_dir, "warning")

    def _snowluma_open_or_start(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        if self._snowluma_is_running():
            self._auto_web_opened = True
            self._open_snowluma_web()
            return
        self._set_busy(True, label="正在启动 SnowLuma，启动后会在浏览器里打开它的网页…")

        def work(progress):
            return self.state.start_snowluma_setup()

        def done(snapshot):
            self._set_busy(False)
            self._snowluma_state = str(snapshot.get("state") or "") if isinstance(snapshot, dict) else ""
            self._auto_web_opened = True
            self._open_snowluma_web()
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _import_snowluma(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        setup = self._snowluma_setup or {}
        if not setup.get("installed"):
            self._notice(
                setup.get("error") or "请先点“选择解压目录”，选中解压后的 SnowLuma 文件夹。",
                "warning",
            )
            return
        if not setup.get("setup_complete"):
            self._notice(
                "SnowLuma 的首次设置还没有完成。请在它的网页里同意协议、改好密码，再回来看看。",
                "warning",
            )
            return
        self._set_busy(True, label="正在检查 SnowLuma 的首次设置…")

        def work(progress):
            return self.state.complete_snowluma_setup()

        def done(result):
            self._set_busy(False)
            self._refresh_fields_after_install()
            self._notice("SnowLuma 已就绪。接下来可以点“完成连接配置”。")
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _configure_connection(self, allow_external: bool) -> None:
        if self._busy:
            return
        self.alert.clear()
        self._set_busy(True, label="正在准备连接配置…")

        def work(progress):
            return self.state.configure_connection(
                allow_external=allow_external, progress=progress
            )

        def done(result):
            self._set_busy(False)
            clear = result.get("changed_files", 0) if isinstance(result, dict) else 0
            status = result.get("status", {}) if isinstance(result, dict) else {}
            warnings = result.get("warnings", []) if isinstance(result, dict) else []
            if status.get("configured"):
                text = "连接已配置。" if clear else "连接已经是最新的。"
                if warnings:
                    text += "\n" + "\n".join(warnings)
                    self._notice(text, "warning")
                else:
                    self._notice(text)
            elif warnings:
                self._notice("\n".join(warnings), "warning")
            else:
                detail = status.get("details") or "连接尚未完成。"
                self._notice(detail, "warning")
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            if isinstance(exc, ExternalProcessError) and not allow_external:
                self.refresh()
                if ask_confirm(
                    self,
                    "有外部启动的服务",
                    "完成连接配置需要先停掉在启动器外面打开的服务，写好设置后会重新启动它们。要继续吗？",
                    "继续",
                ):
                    self._configure_connection(True)
                else:
                    self._notice("已取消，服务保持原样。", "info")
                return
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed, on_progress=self._on_progress)

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """Fetch setup state off the GUI thread and apply it on the GUI thread."""
        if self._refreshing:
            self._refresh_pending = True
            return
        self._refreshing = True

        def work(progress):
            return self.state.setup_overview()

        def done(overview):
            self._refreshing = False
            self._apply_overview(overview)
            if self._refresh_pending:
                self._refresh_pending = False
                self.refresh()

        def failed(exc):
            self._refreshing = False
            self._show_error(exc, "读取准备状态失败：")
            if self._refresh_pending:
                self._refresh_pending = False
                self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _apply_overview(self, overview: dict[str, Any]) -> None:
        astrbot = overview.get("astrbot") or {}
        snowluma = overview.get("snowluma") or {}
        connection = overview.get("connection") or {}

        self._set_install_badge(self.astrbot_badge, astrbot)
        hints = []
        if astrbot.get("installed"):
            hints.append(
                f"程序目录：{self.state.store.get('astrbot_dir', '')}  ·  面板端口 {astrbot.get('port', '')}"
            )
            if not overview.get("astrbot_credentials"):
                hints.append("还没有保存面板登录信息。之后可以在“启动管理”的 AstrBot 卡片上点“登录信息”补上。")
        else:
            hints.append("还没有安装 AstrBot。选一个空文件夹，点“安装 AstrBot”。")
        astrbot_text = "\n".join(hints)
        if self.astrbot_hint.text() != astrbot_text:
            self.astrbot_hint.setText(astrbot_text)

        snow_setup = overview.get("snowluma_setup") or {}
        self._snowluma_setup = snow_setup
        self._snowluma_state = str(snowluma.get("state") or "")
        self._set_snow_badge(self.snowluma_badge, snowluma, snow_setup)
        snow_state = self._snowluma_state
        snow_running = snow_state in ("running", "external")
        snow_installed = bool(snowluma.get("installed"))
        snow_ready = bool(snowluma.get("ready"))
        setup_complete = bool(snow_setup.get("setup_complete"))
        hints = []
        if snow_installed:
            hints.append(
                f"程序目录：{self.state.store.get('snowluma_dir', '')}  ·  面板端口 {snowluma.get('port', '')}"
            )
            if snow_ready:
                hints.append("SnowLuma 已经准备好，可以在“启动管理”里启动或停止。")
                if not overview.get("snowluma_credentials"):
                    hints.append("登录信息还没有保存。需要时可以在“启动管理”的 SnowLuma 卡片上点“登录信息”补上。")
            elif snow_running:
                hints.append(
                    "SnowLuma 正在运行。浏览器应该已经打开它的网页；如果没打开，点“打开 SnowLuma 网页”。"
                )
            elif snow_state == "starting":
                hints.append("SnowLuma 正在启动，启动后会自动打开它的网页。")
            elif setup_complete:
                hints.append("SnowLuma 的首次设置已经完成。点“完成并导入”，状态就会变成“准备就绪”。")
            elif snow_setup.get("consent_given") and snow_setup.get("must_change_password") is True:
                hints.append("协议已经确认。请在 SnowLuma 网页里把初始密码改掉，改好后再回来刷新。")
            elif snow_setup.get("consent_given"):
                hints.append("协议已经确认。请稍等 SnowLuma 把设置写完，或者回到网页继续完成首次设置。")
            elif snow_setup.get("config_initialized"):
                hints.append("SnowLuma 已经启动过，但网页里的协议确认还没有完成。点“打开 SnowLuma 网页”继续。")
            else:
                hints.append("SnowLuma 还没完成首次设置。点“启动 SnowLuma 并打开网页”，按里面的提示走完。")
        else:
            error = str(snow_setup.get("error") or "").strip()
            if error:
                hints.append(error + " 请点“选择解压目录”选中解压后的文件夹。")
            else:
                hints.append("还没有选择 SnowLuma 文件夹。先按上面的步骤下载、解压，再点“选择解压目录”。")
        snowluma_text = "\n".join(hints)
        if self.snowluma_hint.text() != snowluma_text:
            self.snowluma_hint.setText(snowluma_text)

        busy = self._busy
        if snow_installed and not snow_ready:
            self.snowluma_start_button.setText(
                "打开 SnowLuma 网页" if snow_running else "启动 SnowLuma 并打开网页"
            )
            self.snowluma_start_button.setEnabled(not busy)
        else:
            self.snowluma_start_button.setEnabled(False)
        self.snowluma_start_button.setVisible(not snow_ready)
        self.import_snowluma_button.setVisible(not snow_ready)
        self.import_snowluma_button.setEnabled(not busy and snow_installed and setup_complete)
        self.snowluma_log_button.setEnabled(not busy and snow_installed)
        self.choose_snowluma_button.setEnabled(not busy)
        self.download_button.setEnabled(not busy)

        if snow_installed and not snow_ready and snow_running and not self._auto_web_opened and not busy:
            self._auto_web_opened = True
            self._open_snowluma_web(auto=True)
        elif not (snow_installed and not snow_ready and snow_running):
            self._auto_web_opened = False

        configured = bool(connection.get("configured"))
        if configured:
            self.connection_badge.set_state("连接已配置", "success")
            detail_text = "AstrBot 的 OneBot 接入和 SnowLuma 的连接已经对上。"
        elif not astrbot.get("installed") or not snowluma.get("installed"):
            self.connection_badge.set_state("等待准备", "neutral")
            detail_text = "前两步完成后，再回来点“完成连接配置”。"
        else:
            self.connection_badge.set_state("尚未完成", "warning")
            detail_text = str(connection.get("details") or "连接还没有配置好。")
        if self.connection_detail.text() != detail_text:
            self.connection_detail.setText(detail_text)
        self.connection_detail.setTextFormat(Qt.TextFormat.PlainText)

    def _set_install_badge(self, badge: StatusBadge, snapshot: dict[str, Any]) -> None:
        state = snapshot.get("state")
        if state in ("running", "starting"):
            badge.set_state("运行中", "success")
        elif snapshot.get("installed") and snapshot.get("ready"):
            badge.set_state("准备就绪", "success")
        elif state == "port_conflict":
            badge.set_state("端口被占用", "warning")
        elif snapshot.get("installed"):
            badge.set_state("待确认", "warning")
        elif state == "error":
            badge.set_state("状态异常", "danger")
        else:
            badge.set_state("未安装", "neutral")

    def _set_snow_badge(
        self,
        badge: StatusBadge,
        snapshot: dict[str, Any],
        setup: dict[str, Any],
    ) -> None:
        state = snapshot.get("state")
        installed = bool(snapshot.get("installed"))
        if not installed:
            if setup.get("error") and setup.get("root"):
                badge.set_state("目录无效", "warning")
            else:
                badge.set_state("未导入", "neutral")
            return
        if snapshot.get("ready"):
            badge.set_state("准备就绪", "success")
        elif state == "port_conflict":
            badge.set_state("端口被占用", "warning")
        elif state == "error":
            badge.set_state("状态异常", "danger")
        elif setup.get("setup_complete"):
            badge.set_state("待导入", "warning")
        elif state in ("running", "external"):
            badge.set_state("首次设置中", "info")
        elif state == "starting":
            badge.set_state("启动中", "warning")
        elif setup.get("consent_given") and setup.get("must_change_password") is True:
            badge.set_state("还需改密码", "warning")
        elif setup.get("consent_given"):
            badge.set_state("正在保存设置", "warning")
        elif setup.get("config_initialized"):
            badge.set_state("还需同意协议", "warning")
        else:
            badge.set_state("还需首次设置", "warning")

    def on_show(self) -> None:
        self.refresh()

    def tick(self) -> None:
        if not self._busy:
            self.refresh()


# ----------------------------------------------------------------------
# 手机连接
# ----------------------------------------------------------------------
class MobilePage(BasePage):
    key = "mobile"

    def __init__(self, window) -> None:
        super().__init__(
            window,
            "手机连接",
            "让同一 Wi-Fi 下的手机查看服务状态、启动或停止服务，并下载手机端更新。连接过程使用证书固定，只有扫过二维码的手机才能访问。",
        )
        self._busy = False
        self._qr_busy = False
        self._pairing_active = False
        self._qr_pixmap: QPixmap | None = None
        self._devices_signature: tuple[Any, ...] | None = None
        self._log_dialogs: list[Any] = []

        self._build_access_card()
        self._build_qr_card()
        self._build_devices_card()
        self._load_fields_from_store()
        self.refresh()
        self._refresh_devices()

    # ------------------------------------------------------------------
    def _build_access_card(self) -> None:
        frame, layout = self._card_box("手机访问")
        self.enable_check = QCheckBox("允许局域网里的手机访问")
        self.enable_check.toggled.connect(self._enabled_changed)
        layout.addWidget(self.enable_check)
        self.server_port_edit = self._port_edit("", self)
        self.server_port_edit.setMaximumWidth(120)
        layout.addWidget(field_row("访问端口", self.server_port_edit))
        self.apk_edit = self._line_edit()
        self.apk_edit.setPlaceholderText("可选：手机安装包的路径，供手机端下载更新")
        self.choose_apk_button = button("选择安装包", "SecondaryButton")
        self.choose_apk_button.clicked.connect(self._choose_apk)
        layout.addWidget(
            field_row("手机安装包", self._directory_row(self.apk_edit, self.choose_apk_button))
        )
        self.server_status = hint_label("")
        layout.addWidget(self.server_status)
        layout.addWidget(
            hint_label(
                "生成二维码时会自动打开这项访问。二维码 5 分钟内有效，只能用一次。"
            )
        )
        row = QHBoxLayout()
        row.addStretch(1)
        self.save_button = button("保存并应用", "PrimaryButton")
        self.save_button.clicked.connect(self._save_server)
        row.addWidget(self.save_button)
        layout.addLayout(row)
        self.body_layout.addWidget(frame)

    def _build_qr_card(self) -> None:
        frame, layout = self._card_box("配对手机")
        layout.addWidget(
            body_label(
                "手机和电脑连到同一个 Wi-Fi 后，在手机上点“扫描二维码”，对着下面的二维码即可。配对成功一次后，手机会记住这台电脑。"
            )
        )
        self.qr_box = QLabel("点击下方按钮生成配对二维码")
        self.qr_box.setObjectName("QrBox")
        self.qr_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_box.setFixedSize(300, 300)
        self.qr_box.setWordWrap(True)
        qr_wrap = QHBoxLayout()
        qr_wrap.addStretch(1)
        qr_wrap.addWidget(self.qr_box)
        qr_wrap.addStretch(1)
        layout.addLayout(qr_wrap)
        self.qr_status = QLabel("")
        self.qr_status.setObjectName("QrMeta")
        self.qr_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_status.setWordWrap(True)
        layout.addWidget(self.qr_status)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.qr_button = button("生成配对二维码", "PrimaryButton")
        self.qr_button.clicked.connect(self._generate_qr)
        row.addWidget(self.qr_button)
        self.cancel_qr_button = button("取消二维码", "SecondaryButton")
        self.cancel_qr_button.clicked.connect(self._cancel_qr)
        self.cancel_qr_button.setVisible(False)
        row.addWidget(self.cancel_qr_button)
        self.firewall_button = button("允许防火墙访问", "SecondaryButton")
        self.firewall_button.clicked.connect(self._allow_firewall)
        row.addWidget(self.firewall_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.body_layout.addWidget(frame)

    def _build_devices_card(self) -> None:
        frame, layout = self._card_box("已配对的手机")
        self.devices_note = hint_label("")
        layout.addWidget(self.devices_note)
        self.devices_host = QWidget()
        self.devices_layout = QVBoxLayout(self.devices_host)
        self.devices_layout.setContentsMargins(0, 0, 0, 0)
        self.devices_layout.setSpacing(6)
        layout.addWidget(self.devices_host)
        self.body_layout.addWidget(frame)

    # ------------------------------------------------------------------
    def _load_fields_from_store(self) -> None:
        store = self.state.store
        self.enable_check.setChecked(bool(store.get("server_enabled", False)))
        self.server_port_edit.setText(str(store.get("server_port", 8765)))
        self._set_path_text(self.apk_edit, str(store.get("apk_path", "")))

    def _choose_apk(self) -> None:
        start = self.apk_edit.text().strip() or str(self.state.paths.home)
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择手机安装包", start, "Android 安装包 (*.apk)"
        )
        if filename:
            self._set_path_text(self.apk_edit, filename)

    def _enabled_changed(self, checked: bool) -> None:
        # Keep the page responsive: changes are applied only on save.
        self.alert.clear()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (
            self.enable_check,
            self.server_port_edit,
            self.apk_edit,
            self.choose_apk_button,
            self.save_button,
            self.qr_button,
            self.cancel_qr_button,
            self.firewall_button,
        ):
            widget.setEnabled(not busy)
        if busy:
            self.alert.clear()

    def _save_server(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        try:
            port = self.state.validate_port(self.server_port_edit.text().strip(), "手机访问端口")
        except Exception as exc:
            self._notice(str(exc), "warning")
            return
        enabled = self.enable_check.isChecked()
        apk_text = self.apk_edit.text().strip()
        self._set_busy(True)

        def work(progress):
            return self.state.update_mobile_server(enabled, port, apk_text)

        def done(result):
            self._set_busy(False)
            self._load_fields_from_store()
            if result.get("running"):
                self._notice("手机访问已经打开，仅同一局域网里的设备可以连接。")
            elif enabled:
                self._notice("手机访问设置已保存。")
            else:
                self._notice("手机访问已经关闭。")
            self._refresh_pairing_ui()
            self.refresh()

        def failed(exc):
            self._set_busy(False)
            self._load_fields_from_store()
            self._show_error(exc)
            self._refresh_pairing_ui()
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    # ------------------------------------------------------------------
    def _generate_qr(self) -> None:
        if self._busy or self._qr_busy:
            return
        self.alert.clear()
        self._qr_busy = True
        self.qr_button.setEnabled(False)
        self.qr_button.setText("正在生成…")

        def work(progress):
            return self.state.start_pairing()

        def done(result):
            self._qr_busy = False
            self.qr_button.setEnabled(True)
            self._pairing_active = True
            self.qr_button.setText("重新生成二维码")
            self.cancel_qr_button.setVisible(True)
            self.enable_check.setChecked(True)
            payload = str(result.get("payload") or "")
            try:
                self._qr_pixmap = self._make_qr_pixmap(payload)
                self.qr_box.setPixmap(
                    self._qr_pixmap.scaled(
                        252,
                        252,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.FastTransformation,
                    )
                )
            except Exception as exc:
                self._qr_pixmap = None
                self.qr_box.setText("二维码生成失败")
                self._show_error(exc, "无法生成二维码：")
                return
            self.qr_status.setText("正在等待手机扫码，取景时请让二维码完整入镜。")
            self._notice("二维码已生成。请在 5 分钟内用手机扫描。")
            self.refresh()

        def failed(exc):
            self._qr_busy = False
            self.qr_button.setEnabled(True)
            self._pairing_active = False
            self.qr_button.setText("生成配对二维码")
            self.cancel_qr_button.setVisible(False)
            self.qr_box.setText("点击下方按钮生成配对二维码")
            self._show_error(exc)
            self.refresh()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _cancel_qr(self) -> None:
        if self._busy:
            return
        try:
            self.state.cancel_pairing()
        except Exception as exc:
            self._show_error(exc)
            return
        self._clear_qr("二维码已经取消。", "info")
        self.refresh()

    def _allow_firewall(self) -> None:
        if self._busy:
            return
        self.alert.clear()
        self.firewall_button.setEnabled(False)
        self.firewall_button.setText("正在添加防火墙规则…")
        try:
            port = self.state.validate_port(self.state.store.get("server_port", 8765), "手机访问端口")
        except Exception as exc:
            self.firewall_button.setEnabled(True)
            self.firewall_button.setText("允许防火墙访问")
            self._notice(str(exc), "warning")
            return

        def work(progress):
            return self.state.allow_firewall()

        def done(result):
            self.firewall_button.setEnabled(True)
            self.firewall_button.setText("允许防火墙访问")
            self._notice(
                f"已请求为端口 {port} 添加仅限私有网络的防火墙规则。Windows 如果弹出权限确认，请选择“是”。"
            )

        def failed(exc):
            self.firewall_button.setEnabled(True)
            self.firewall_button.setText("允许防火墙访问")
            self._show_error(exc)

        self.window.run_task(work, on_success=done, on_error=failed)

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        try:
            snapshot = self.state.server_snapshot()
        except Exception as exc:
            self._show_error(exc, "读取手机访问状态失败：")
            return
        if snapshot.get("error"):
            text = f"手机访问没有成功启动：{snapshot.get('error')}"
        elif snapshot.get("running"):
            url = snapshot.get("url") or f"https://{snapshot.get('lan_ip') or '…'}:{snapshot.get('port')}"
            text = f"正在运行：{url}  ·  已配对 {snapshot.get('device_count', 0)} 台手机"
        elif snapshot.get("enabled"):
            text = "手机访问已开启，但还没有开始监听。点“保存并应用”再试一次。"
        else:
            text = "手机访问现在没有打开。生成二维码时会自动打开。"
        self.server_status.setText(self.state.redactor.redact(text))
        self.server_status.setTextFormat(Qt.TextFormat.PlainText)
        if snapshot.get("running") and not self._pairing_active:
            self.qr_status.setText("")
        self._refresh_pairing_ui()
        self._refresh_devices()

    def _refresh_pairing_ui(self) -> None:
        try:
            pairing = self.state.pairing_state()
        except Exception:
            return
        active = bool(pairing.get("active"))
        if active:
            self._pairing_active = True
            remaining = int(pairing.get("remaining", 0) or 0)
            minutes, seconds = divmod(max(0, remaining), 60)
            self.qr_status.setText(
                f"正在等待手机扫码，二维码还剩 {minutes}:{seconds:02d}。使用后会自动失效。"
            )
            self.qr_button.setText("重新生成二维码")
            self.cancel_qr_button.setVisible(True)
        elif self._pairing_active:
            self._clear_qr("二维码已经失效，需要的话重新生成。", "info")
            self.refresh()

    def _clear_qr(self, status_text: str = "", tone: str = "info") -> None:
        self._pairing_active = False
        self._qr_pixmap = None
        self.qr_box.clear()
        self.qr_box.setText("点击下方按钮生成配对二维码")
        self.qr_status.setText(status_text)
        self.qr_button.setText("生成配对二维码")
        self.qr_button.setEnabled(not self._busy)
        self.cancel_qr_button.setVisible(False)
        if status_text and tone:
            # Avoid showing a notice for the normal idle state; only explicit
            # cancellation/expiry messages call this with a tone.
            self.alert.show_text(status_text, tone)

    def _refresh_devices(self) -> None:
        try:
            devices = self.state.device_list()
        except Exception as exc:
            self.devices_note.setText("读取已配对设备失败。")
            self._show_error(exc)
            return
        signature = tuple(
            (
                item.get("device_id"),
                item.get("name"),
                item.get("last_seen"),
            )
            for item in devices
        )
        count = len(devices)
        if count:
            self.devices_note.setText(f"共 {count} 台。移除后，那台手机需要重新扫码才能再连接。")
        else:
            self.devices_note.setText("还没有配对的手机。生成二维码，让手机扫一下就能连上。")
        if signature == self._devices_signature:
            return
        self._devices_signature = signature
        while self.devices_layout.count():
            item = self.devices_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not devices:
            empty = hint_label("配对成功后，这里会出现手机的名称。")
            self.devices_layout.addWidget(empty)
            return
        for device in devices:
            row_widget = QWidget()
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 4, 0, 4)
            row.setSpacing(10)
            name = str(device.get("name") or "未命名手机")
            created = format_timestamp(str(device.get("created_at") or ""))
            seen = format_timestamp(str(device.get("last_seen") or ""))
            label = body_label("")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(f"{name}\n配对时间：{created}  ·  最近连接：{seen}")
            row.addWidget(label, 1)
            remove = button("移除", "QuietButton")
            remove.setEnabled(not self._busy)
            device_id = str(device.get("device_id") or "")
            remove.clicked.connect(
                lambda checked=False, did=device_id, dname=name: self._remove_device(did, dname)
            )
            row.addWidget(remove)
            self.devices_layout.addWidget(row_widget)

    def _remove_device(self, device_id: str, name: str) -> None:
        if not device_id:
            return
        if not ask_confirm(
            self,
            "移除这台手机",
            f"“{name}”移除后，手机上的连接会失效，需要重新扫码才能再连。要继续吗？",
            "移除",
        ):
            return
        try:
            removed = self.state.revoke_device(device_id)
        except Exception as exc:
            self._show_error(exc)
            return
        if removed:
            self._notice("这台手机已经移除。")
        else:
            self._notice("没有找到这台手机，列表可能已经更新。", "warning")
        self._devices_signature = None
        self._refresh_devices()

    # ------------------------------------------------------------------
    @staticmethod
    def _make_qr_pixmap(payload: str) -> QPixmap:
        if not payload:
            raise ValueError("配对内容为空")
        code = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            border=2,
        )
        code.add_data(payload)
        code.make(fit=True)
        matrix = code.get_matrix()
        modules = len(matrix)
        scale = max(3, 260 // max(1, modules))
        size = modules * scale
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(QColor("#ffffff"))
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#111111"))
            for row_index, row in enumerate(matrix):
                for col_index, dark in enumerate(row):
                    if dark:
                        painter.drawRect(
                            col_index * scale, row_index * scale, scale, scale
                        )
        finally:
            painter.end()
        return QPixmap.fromImage(image)

    def tick(self) -> None:
        if self._busy:
            return
        self.refresh()


# ----------------------------------------------------------------------
# 设置
# ----------------------------------------------------------------------
class SettingsPage(BasePage):
    key = "settings"

    def __init__(self, window) -> None:
        super().__init__(
            window,
            "设置",
            "调整启动器自己的外观、端口和启动方式。AstrBot 与 SnowLuma 的内部配置不在这里改。",
        )
        self._ports_busy = False
        self._build_preferences_card()
        self._build_ports_card()
        self._build_paths_card()
        self._load_preferences_from_store()
        self._load_ports_from_store()
        self._refresh_paths()

    def _build_preferences_card(self) -> None:
        frame, layout = self._card_box("外观与启动")
        self.theme_combo = QComboBox()
        for label, value in THEME_LABELS:
            self.theme_combo.addItem(label, value)
        layout.addWidget(field_row("主题", self.theme_combo))
        self.close_to_tray_check = QCheckBox("关闭窗口时最小化到托盘，不退出程序")
        layout.addWidget(self.close_to_tray_check)
        self.autostart_check = QCheckBox("登录 Windows 后自动启动这个程序")
        layout.addWidget(self.autostart_check)
        self.start_services_check = QCheckBox("程序打开时自动启动 AstrBot 和 SnowLuma")
        layout.addWidget(self.start_services_check)
        self.warning_label = hint_label("")
        layout.addWidget(self.warning_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.save_preferences_button = button("保存并应用", "PrimaryButton")
        self.save_preferences_button.clicked.connect(self._save_preferences)
        row.addWidget(self.save_preferences_button)
        layout.addLayout(row)
        self.body_layout.addWidget(frame)

    def _build_ports_card(self) -> None:
        frame, layout = self._card_box("组件端口")
        layout.addWidget(
            hint_label("修改端口前，请先停止对应的服务。OneBot 端口改完后，要回到“安装与配置”重新点一次“完成连接配置”。")
        )
        ports_row = QWidget()
        row = QHBoxLayout(ports_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.astrbot_port_edit = self._port_edit("", self)
        self.snowluma_port_edit = self._port_edit("", self)
        self.onebot_port_edit = self._port_edit("", self)
        for label, edit in (
            ("AstrBot", self.astrbot_port_edit),
            ("SnowLuma", self.snowluma_port_edit),
            ("OneBot", self.onebot_port_edit),
        ):
            column = QVBoxLayout()
            column.setSpacing(4)
            text = QLabel(label)
            text.setObjectName("FieldLabel")
            column.addWidget(text)
            edit.setMaximumWidth(130)
            column.addWidget(edit)
            row.addLayout(column)
        row.addStretch(1)
        layout.addWidget(ports_row)
        row_buttons = QHBoxLayout()
        row_buttons.addStretch(1)
        self.save_ports_button = button("保存端口", "PrimaryButton")
        self.save_ports_button.clicked.connect(self._save_ports)
        row_buttons.addWidget(self.save_ports_button)
        layout.addLayout(row_buttons)
        self.body_layout.addWidget(frame)

    def _build_paths_card(self) -> None:
        frame, layout = self._card_box("文件位置")
        self.data_path_value = QLabel("")
        self.data_path_value.setObjectName("PathValue")
        self.data_path_value.setTextFormat(Qt.TextFormat.PlainText)
        self.data_path_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_path_value.setWordWrap(True)
        self.open_data_button = button("打开", "SecondaryButton")
        self.open_data_button.clicked.connect(lambda: self._open_directory("data"))
        layout.addWidget(self._path_row("程序数据", self.data_path_value, self.open_data_button))

        self.components_path_value = QLabel("")
        self.components_path_value.setObjectName("PathValue")
        self.components_path_value.setTextFormat(Qt.TextFormat.PlainText)
        self.components_path_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.components_path_value.setWordWrap(True)
        self.open_components_button = button("打开", "SecondaryButton")
        self.open_components_button.clicked.connect(lambda: self._open_directory("components"))
        layout.addWidget(self._path_row("组件目录", self.components_path_value, self.open_components_button))
        layout.addWidget(
            body_label(
                "备份或搬到别的电脑时，把整个程序文件夹一起复制；组件目录如果改到了别处，也要一起备份。"
                "data/secrets.bin 受 Windows 登录账户保护，换账户或换电脑后需要重新填写面板凭据。"
            )
        )
        self.body_layout.addWidget(frame)

    @staticmethod
    def _path_row(label_text: str, value_label: QLabel, open_button: QPushButton) -> QWidget:
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        label = QLabel(label_text)
        label.setObjectName("FieldLabel")
        label.setFixedWidth(88)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label)
        layout.addWidget(value_label, 1)
        layout.addWidget(open_button)
        return holder

    # ------------------------------------------------------------------
    def _load_preferences_from_store(self) -> None:
        store = self.state.store
        theme = str(store.get("theme", "system"))
        index = self.theme_combo.findData(theme)
        self.theme_combo.setCurrentIndex(index if index >= 0 else 0)
        self.close_to_tray_check.setChecked(bool(store.get("close_to_tray", True)))
        self.autostart_check.setChecked(bool(store.get("autostart", False)))
        self.start_services_check.setChecked(
            bool(store.get("start_services_on_start", False))
        )
        warning = self.state.fallback_warning()
        self.warning_label.setText(warning)
        self.warning_label.setVisible(bool(warning))
        self.warning_label.setTextFormat(Qt.TextFormat.PlainText)

    def _load_ports_from_store(self) -> None:
        store = self.state.store
        self.astrbot_port_edit.setText(str(store.get("astrbot_port", 6185)))
        self.snowluma_port_edit.setText(str(store.get("snowluma_port", 5099)))
        self.onebot_port_edit.setText(str(store.get("onebot_port", 6199)))

    def _refresh_paths(self) -> None:
        self.data_path_value.setText(str(self.state.paths.data))
        self.components_path_value.setText(str(self.state.paths.components))

    def _save_preferences(self) -> None:
        self.alert.clear()
        theme = self.theme_combo.currentData() or "system"
        try:
            self.state.update_preferences(
                theme=str(theme),
                close_to_tray=self.close_to_tray_check.isChecked(),
                start_services_on_start=self.start_services_check.isChecked(),
                autostart=self.autostart_check.isChecked(),
            )
        except Exception as exc:
            self._show_error(exc)
            self._load_preferences_from_store()
            return
        self.window.apply_theme(str(theme))
        self._load_preferences_from_store()
        self._notice("设置已经保存。")

    def _set_ports_busy(self, busy: bool) -> None:
        self._ports_busy = busy
        for widget in (
            self.astrbot_port_edit,
            self.snowluma_port_edit,
            self.onebot_port_edit,
            self.save_ports_button,
        ):
            widget.setEnabled(not busy)

    def _save_ports(self) -> None:
        if self._ports_busy:
            return
        self.alert.clear()
        old_onebot = int(self.state.store.get("onebot_port", 6199))
        astrbot_text = self.astrbot_port_edit.text().strip()
        snowluma_text = self.snowluma_port_edit.text().strip()
        onebot_text = self.onebot_port_edit.text().strip()
        self._set_ports_busy(True)

        def work(progress):
            return self.state.update_service_ports(astrbot_text, snowluma_text, onebot_text)

        def done(result):
            self._set_ports_busy(False)
            self._load_ports_from_store()
            new_onebot = int(result.get("onebot_port", old_onebot))
            if new_onebot != old_onebot:
                self._notice(
                    "端口已保存。OneBot 端口变了，请到“安装与配置”重新点一次“完成连接配置”。",
                    "warning",
                )
            else:
                self._notice("端口已保存。")
            self._refresh_paths()

        def failed(exc):
            self._set_ports_busy(False)
            self._load_ports_from_store()
            self._show_error(exc)
            self._refresh_paths()

        self.window.run_task(work, on_success=done, on_error=failed)

    def _open_directory(self, which: str) -> None:
        path = self.state.paths.data if which == "data" else self.state.paths.components
        if not open_path(path):
            self._notice(f"打不开这个位置：{path}", "warning")

    def tick(self) -> None:
        self._refresh_paths()


# ----------------------------------------------------------------------
# 使用指南
# ----------------------------------------------------------------------
class GuidePage(BasePage):
    key = "guide"

    def __init__(self, window) -> None:
        data: dict[str, Any] = {}
        error = ""
        try:
            guide = read_guide(window.state.paths.guide_file)
            platforms = guide.get("platforms") if isinstance(guide, dict) else None
            if isinstance(platforms, dict) and isinstance(platforms.get("desktop"), dict):
                data = platforms["desktop"]
            else:
                error = "指南文件缺少电脑端内容。"
        except Exception as exc:
            error = f"指南读取失败：{exc}"
        super().__init__(
            window,
            str(data.get("title") or "使用指南"),
            str(data.get("intro") or "这里写着手边可能会用到的步骤和办法。"),
        )
        if error:
            self._show_error(ValueError(error))
        groups = data.get("groups")
        if not isinstance(groups, list):
            groups = []
        if not groups:
            self.body_layout.addWidget(body_label("暂时没有可显示的指南内容。"))
        else:
            for group in groups:
                if not isinstance(group, dict):
                    continue
                self._add_group(group)

    def _add_group(self, group: dict[str, Any]) -> None:
        frame, layout = self._card_box(str(group.get("title") or "未命名步骤"))
        summary = str(group.get("summary") or "").strip()
        if summary:
            layout.addWidget(body_label(summary))
        steps = group.get("steps")
        if isinstance(steps, list) and steps:
            for index, step in enumerate(steps, start=1):
                label = body_label("")
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setText(f"{index}. {step}")
                layout.addWidget(label)
        done = str(group.get("done") or "").strip()
        if done:
            callout = QLabel(f"完成后：{done}")
            callout.setObjectName("Callout")
            callout.setWordWrap(True)
            callout.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(callout)
        faq = group.get("faq")
        if isinstance(faq, list) and faq:
            divider = QFrame()
            divider.setObjectName("Divider")
            divider.setFrameShape(QFrame.Shape.NoFrame)
            layout.addWidget(divider)
            for entry in faq:
                if not isinstance(entry, dict):
                    continue
                question = str(entry.get("question") or "").strip()
                answer = str(entry.get("answer") or "").strip()
                if not question or not answer:
                    continue
                toggle = button(f"＋ {question}", "FaqButton")
                toggle.setCheckable(True)
                toggle.setStyleSheet("text-align: left;")
                answer_label = body_label(answer)
                answer_label.setTextFormat(Qt.TextFormat.PlainText)
                answer_label.setVisible(False)
                toggle.toggled.connect(answer_label.setVisible)
                layout.addWidget(toggle)
                layout.addWidget(answer_label)
        self.body_layout.addWidget(frame)
