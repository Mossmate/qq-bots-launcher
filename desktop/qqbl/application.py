"""QApplication bootstrap shared by the script entry point and the package."""

from __future__ import annotations

import sys
from types import TracebackType

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .app_state import AppState
from .ui.common import show_error
from .ui.window import MainWindow
from .version import APP_NAME, APP_VERSION


def _install_exception_hook(window: MainWindow) -> None:
    def handle(exc_type, exc, _tb: TracebackType | None) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        message = f"{exc_type.__name__}: {exc}"
        try:
            window.state.log("程序遇到未处理的错误：" + message)
        except Exception:
            pass
        try:
            show_error(window, "出了点问题", window.state.redactor.redact(message))
        except Exception:
            pass

    sys.excepthook = handle


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("QQBotsLauncher")
    # The window hides to the tray on close and shuts itself down explicitly.
    app.setQuitOnLastWindowClosed(False)

    try:
        state = AppState()
    except Exception as exc:
        show_error(None, "启动失败", f"程序没能启动：{exc}")
        return 1

    icon_file = state.paths.icon_file
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))

    window = MainWindow(state)
    _install_exception_hook(window)
    app.aboutToQuit.connect(window._shut_down_once)
    window.show()
    try:
        return int(app.exec())
    except Exception as exc:
        try:
            state.log("程序退出时出错：" + str(exc))
        except Exception:
            pass
        return 1
