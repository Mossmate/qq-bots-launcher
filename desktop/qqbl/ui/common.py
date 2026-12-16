"""Small shared widgets and dialogs for the desktop UI."""

from __future__ import annotations

import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import errors as app_errors


# ----------------------------------------------------------------------
# Background tasks
# ----------------------------------------------------------------------
class WorkerSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(object)
    progress = Signal(str, object)
    finished = Signal()


class Worker(QRunnable):
    """Run a callable off the GUI thread and report through Qt signals."""

    def __init__(self, fn: Callable[[Callable[[str, int | None], None]], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()
        self.setAutoDelete(True)

    @staticmethod
    def _safe_emit(signal, *args: Any) -> None:
        # The window may be closing while a background request is still finishing.
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def run(self) -> None:
        try:
            result = self.fn(
                lambda text, percent=None: self._safe_emit(
                    self.signals.progress, text, percent
                )
            )
        except Exception as exc:  # reported to the page on the GUI thread
            self._safe_emit(self.signals.failed, exc)
        else:
            self._safe_emit(self.signals.succeeded, result)
        finally:
            self._safe_emit(self.signals.finished)


# ----------------------------------------------------------------------
# Getters that keep a page free of repetitive construction code
# ----------------------------------------------------------------------
def button(text: str, role: str = "SecondaryButton") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def card() -> QFrame:
    frame = QFrame()
    frame.setObjectName("Card")
    return frame


def body_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Body")
    label.setWordWrap(True)
    return label


def hint_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Hint")
    label.setWordWrap(True)
    return label


def page_header(title: str, subtitle: str) -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    heading = QLabel(title)
    heading.setObjectName("PageTitle")
    layout.addWidget(heading)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("PageSubtitle")
        sub.setWordWrap(True)
        layout.addWidget(sub)
    return box


def field_row(label_text: str, widget: QWidget, hint: str = "", label_width: int = 88) -> QWidget:
    row = QWidget()
    row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(12)
    label = QLabel(label_text)
    label.setObjectName("FieldLabel")
    label.setFixedWidth(label_width)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    layout.addWidget(label)
    column = QVBoxLayout()
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(5)
    column.addWidget(widget)
    if hint:
        column.addWidget(hint_label(hint))
    layout.addLayout(column, 1)
    # A field with a width cap (for example a port number) cannot stretch, so
    # give the remaining row somewhere to go. Without this, Qt centers the
    # whole field row inside the card.
    if widget.maximumWidth() < 16777215:
        layout.addStretch(1)
    return row


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


def set_tone(widget: QWidget, tone: str) -> None:
    widget.setProperty("tone", tone)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class InlineNotice(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Notice")
        self.setWordWrap(True)
        self.setVisible(False)

    def show_text(self, text: str, tone: str = "info") -> None:
        if self.text() != text:
            self.setText(text)
        if self.property("tone") != tone:
            set_tone(self, tone)
        visible = bool(text)
        if self.isHidden() == visible:
            self.setVisible(visible)

    def clear(self) -> None:
        if self.text():
            self.setText("")
        if not self.isHidden():
            self.setVisible(False)


class StatusBadge(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Badge")
        self.setText("● 未检测")

    def set_state(self, text: str, tone: str = "neutral") -> None:
        label = f"● {text}"
        if self.text() != label:
            self.setText(label)
        if self.property("tone") != tone:
            set_tone(self, tone)


# ----------------------------------------------------------------------
# Message and credential dialogs
# ----------------------------------------------------------------------
class MessageDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        text: str,
        tone: str = "info",
        confirm_text: str = "好的",
        cancel_text: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setMaximumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        message = QLabel(text)
        message.setObjectName("Notice")
        message.setWordWrap(True)
        message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_tone(message, tone)
        layout.addWidget(message)
        row = QHBoxLayout()
        row.addStretch(1)
        if cancel_text:
            cancel = button(cancel_text, "SecondaryButton")
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel)
        confirm = button(confirm_text, "PrimaryButton")
        confirm.clicked.connect(self.accept)
        confirm.setDefault(True)
        row.addWidget(confirm)
        layout.addLayout(row)


def show_message(
    parent: QWidget | None,
    title: str,
    text: str,
    tone: str = "info",
    confirm_text: str = "好的",
) -> None:
    dialog = MessageDialog(parent, title, text, tone, confirm_text)
    dialog.exec()


def show_error(parent: QWidget | None, title: str, text: str) -> None:
    show_message(parent, title, text or "操作没有完成，请稍后再试。", "danger")


def ask_confirm(parent: QWidget | None, title: str, text: str, confirm_text: str = "继续") -> bool:
    dialog = MessageDialog(parent, title, text, "info", confirm_text, "取消")
    return dialog.exec() == QDialog.DialogCode.Accepted


class CredentialsDialog(QDialog):
    """Collect a panel login pair.  Password fields are never logged."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        username: str = "",
        password: str = "",
        allow_skip: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.choice = "cancel"
        self.allow_skip = allow_skip
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        description = QLabel(message)
        description.setObjectName("Body")
        description.setWordWrap(True)
        layout.addWidget(description)

        grid = QVBoxLayout()
        grid.setSpacing(9)
        self.username_edit = QLineEdit(username)
        self.username_edit.setPlaceholderText("管理员账号")
        self.password_edit = QLineEdit(password)
        self.password_edit.setPlaceholderText("管理员密码")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        grid.addWidget(field_row("管理员账号", self.username_edit, label_width=82))
        grid.addWidget(field_row("管理员密码", self.password_edit, label_width=82))
        self.show_password = QCheckBox("显示密码")
        self.show_password.toggled.connect(self._toggle_password)
        grid.addWidget(self.show_password)
        layout.addLayout(grid)

        self.error_label = QLabel()
        self.error_label.setObjectName("Hint")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        row = QHBoxLayout()
        row.addStretch(1)
        if allow_skip:
            skip = button("跳过", "SecondaryButton")
            skip.clicked.connect(self._skip)
            row.addWidget(skip)
        cancel = button("取消", "SecondaryButton")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        save = button("保存", "PrimaryButton")
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(save)
        layout.addLayout(row)

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _set_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))

    def _save(self) -> None:
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not username or not password:
            self._set_error("账号和密码都需要填写。如果暂时不填，可以点“跳过”。" if self.allow_skip else "请把账号和密码填写完整。")
            return
        if len(username) > 64 or len(password) > 512:
            self._set_error("账号或密码太长了，请检查后再试。")
            return
        self.choice = "save"
        self.accept()

    def _skip(self) -> None:
        self.choice = "skip"
        self.accept()


def ask_credentials(
    parent: QWidget | None,
    title: str,
    message: str,
    username: str = "",
    password: str = "",
    allow_skip: bool = False,
) -> tuple[str, str, str]:
    """Return (username, password, choice) where choice is save/skip/cancel."""
    dialog = CredentialsDialog(parent, title, message, username, password, allow_skip)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return "", "", "cancel"
    if dialog.choice == "skip":
        return "", "", "skip"
    return dialog.username_edit.text().strip(), dialog.password_edit.text(), "save"


# ----------------------------------------------------------------------
# Service dialogs
# ----------------------------------------------------------------------
class LoginInfoDialog(QDialog):
    def __init__(self, parent: QWidget | None, state, kind: str, title: str) -> None:
        super().__init__(parent)
        self.state = state
        self.kind = kind
        self.title_text = title
        self.setWindowTitle(f"{title} 登录信息")
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        note = hint_label("这里的账号密码只用于你自己打开服务面板。它们经过 Windows 加密后保存，不会显示在手机或日志里。")
        layout.addWidget(note)

        self.notice = InlineNotice()
        layout.addWidget(self.notice)

        self.username_edit = QLineEdit()
        self.username_edit.setReadOnly(True)
        self.password_edit = QLineEdit()
        self.password_edit.setReadOnly(True)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        layout.addWidget(field_row("面板地址", self.url_edit, label_width=82))
        layout.addWidget(field_row("管理员账号", self.username_edit, label_width=82))
        layout.addWidget(field_row("管理员密码", self.password_edit, label_width=82))

        options = QHBoxLayout()
        options.setSpacing(8)
        self.show_password = QCheckBox("显示密码")
        self.show_password.toggled.connect(self._toggle_password)
        options.addWidget(self.show_password)
        options.addStretch(1)
        copy_user = button("复制账号", "QuietButton")
        copy_user.clicked.connect(lambda: self._copy(self.username_edit.text(), "账号"))
        options.addWidget(copy_user)
        copy_pass = button("复制密码", "QuietButton")
        copy_pass.clicked.connect(lambda: self._copy(self.password_edit.text(), "密码"))
        options.addWidget(copy_pass)
        layout.addLayout(options)

        actions = QHBoxLayout()
        panel_button = button("打开面板", "SecondaryButton")
        panel_button.clicked.connect(self._open_panel)
        actions.addWidget(panel_button)
        self.edit_button = button("填写登录信息", "SecondaryButton")
        self.edit_button.clicked.connect(self._edit)
        actions.addWidget(self.edit_button)
        actions.addStretch(1)
        close = button("关闭", "PrimaryButton")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        self._refresh()

    def _toggle_password(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _refresh(self) -> None:
        info = self.state.panel_credentials(self.kind)
        self.username_edit.setText(info["username"])
        self.password_edit.setText(info["password"])
        self.url_edit.setText(info["url"])
        if info["password"]:
            self.edit_button.setText("修改登录信息")
            self.notice.clear()
        else:
            self.edit_button.setText("填写登录信息")
            self.notice.show_text("还没有保存这个面板的登录信息。以后要打开面板时，可以点“填写登录信息”补上。", "warning")

    def _edit(self) -> None:
        username, password, choice = ask_credentials(
            self,
            f"{self.title_text} 登录信息",
            "填写这个服务面板自己的管理员账号和密码。它们会加密保存在本机。",
            username=self.username_edit.text(),
            password="",
            allow_skip=False,
        )
        if choice != "save":
            return
        try:
            self.state.set_panel_credentials(self.kind, username, password)
        except Exception as exc:
            self.notice.show_text(str(exc), "danger")
            return
        self._refresh()

    def _copy(self, text: str, what: str) -> None:
        if not text:
            self.notice.show_text(f"还没有可复制的{what}。", "warning")
            return
        QApplication.clipboard().setText(text)
        self.notice.show_text(f"已复制{what}。", "success")

    def _open_panel(self) -> None:
        try:
            webbrowser.open(self.state.service_panel_url(self.kind))
        except Exception:
            self.notice.show_text("无法打开浏览器，请手动访问上面的面板地址。", "warning")


class LogDialog(QDialog):
    def __init__(self, parent: QWidget | None, state, kind: str, title: str) -> None:
        super().__init__(parent)
        self.state = state
        self.kind = kind
        self.setWindowTitle(f"{title} 日志")
        self.setModal(False)
        self.resize(780, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        note = hint_label("显示最近 200 行输出。账号密码一类的敏感内容会被脱敏。")
        layout.addWidget(note)
        self.text = QPlainTextEdit()
        self.text.setObjectName("LogText")
        self.text.setReadOnly(True)
        self.text.setPlaceholderText("还没有日志。")
        layout.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        refresh = button("刷新", "SecondaryButton")
        refresh.clicked.connect(self.refresh)
        row.addWidget(refresh)
        close = button("关闭", "PrimaryButton")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        try:
            lines = self.state.service_logs(self.kind, 200)
        except Exception as exc:
            self.text.setPlainText(str(exc))
            return
        self.text.setPlainText("\n".join(lines))
        cursor = self.text.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.text.setTextCursor(cursor)


# ----------------------------------------------------------------------
# Formatting helpers
# ----------------------------------------------------------------------
def format_uptime(seconds: Any) -> str:
    try:
        total = max(0, int(seconds or 0))
    except (TypeError, ValueError):
        return "—"
    if total < 60:
        return f"{total} 秒"
    minutes, _ = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} 分钟"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} 小时 {minutes} 分"
    days, hours = divmod(hours, 24)
    return f"{days} 天 {hours} 小时"


def format_memory(value_mb: Any) -> str:
    try:
        amount = float(value_mb or 0)
    except (TypeError, ValueError):
        return "—"
    if amount <= 0:
        return "—"
    if amount >= 1024:
        return f"{amount / 1024:.1f} GB"
    return f"{amount:.0f} MB"


def format_timestamp(value: str) -> str:
    if not value:
        return "未知时间"
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return "未知时间"


def open_path(directory: str | Path) -> bool:
    path = Path(directory)
    if not path.exists():
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def open_url(url: str) -> bool:
    try:
        return QDesktopServices.openUrl(QUrl(url))
    except Exception:
        return False


def read_guide(path: str | Path) -> dict[str, Any]:
    import json

    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("指南文件格式不正确")
    return raw
