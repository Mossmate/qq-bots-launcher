"""Main window: sidebar navigation, tray behaviour and background tasks."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QTimer, Qt, QThreadPool
from PySide6.QtGui import QCloseEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..app_state import AppState
from ..version import APP_NAME, APP_VERSION
from .common import Worker, button, show_error, show_message
from .pages import GuidePage, MobilePage, ServicesPage, SettingsPage, SetupPage
from .theme import apply_native_frame, apply_palette, resolve_theme

NAV_ITEMS = (
    ("services", "启动管理"),
    ("setup", "安装与配置"),
    ("mobile", "手机连接"),
    ("settings", "设置"),
    ("guide", "使用指南"),
)


class MainWindow(QMainWindow):
    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self._workers: set[Worker] = set()
        self._pages: dict[str, QWidget] = {}
        self._nav_buttons: dict[str, QPushButton] = {}
        self._current_page = ""
        self._force_quit = False
        self._shut_down = False
        self._shutdown_started = False
        self._tick_errors: set[str] = set()
        self._tray_hint_shown = False

        icon_file = self.state.paths.icon_file
        self._icon = QIcon(str(icon_file)) if icon_file.exists() else QIcon()
        self.setWindowIcon(self._icon)
        self.setWindowTitle(APP_NAME)
        self.resize(1140, 760)
        self.setMinimumSize(980, 640)

        self._build_ui()
        self._build_tray()
        self._apply_theme(str(self.state.store.get("theme", "system")))
        self._wire_system_theme()

        initial = "services" if self.state.setup_ready_light() else "setup"
        self.go_to(initial)
        self._center_on_screen()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        if bool(self.state.store.get("start_services_on_start", False)):
            QTimer.singleShot(900, self._auto_start_services)

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("Root")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._sidebar = self._build_sidebar()
        layout.addWidget(self._sidebar)

        self._stack = QStackedWidget()
        self._stack.setObjectName("PageStack")
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(central)

        self._pages = {
            "services": ServicesPage(self),
            "setup": SetupPage(self),
            "mobile": MobilePage(self),
            "settings": SettingsPage(self),
            "guide": GuidePage(self),
        }
        for key, _label in NAV_ITEMS:
            self._stack.addWidget(self._pages[key])

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(236)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 18)
        layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        mark = QLabel()
        if not self._icon.isNull():
            mark.setPixmap(self._icon.pixmap(40, 40))
        brand.addWidget(mark)
        title = QLabel("QQ Bots Launcher")
        title.setObjectName("BrandTitle")
        brand.addWidget(title, 1)
        layout.addLayout(brand)

        sub = QLabel("AstrBot 与 SnowLuma 启动器")
        sub.setObjectName("BrandSub")
        layout.addWidget(sub)
        layout.addSpacing(18)

        group = QButtonGroup(self)
        group.setExclusive(True)
        self._nav_group = group
        for index, (key, label) in enumerate(NAV_ITEMS):
            nav = button(label, "NavButton")
            nav.setCheckable(True)
            group.addButton(nav, index)
            nav.clicked.connect(
                lambda _checked=False, page_key=key: self.go_to(page_key)
            )
            self._nav_buttons[key] = nav
            layout.addWidget(nav)

        layout.addStretch(1)
        version = QLabel(f"版本 {APP_VERSION}")
        version.setObjectName("Version")
        layout.addWidget(version)
        return sidebar

    def _build_tray(self) -> None:
        self._tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QSystemTrayIcon(self._icon, self)
        tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        show_action = menu.addAction("显示主窗口")
        show_action.triggered.connect(self.show_window)
        menu.addSeparator()
        quit_action = menu.addAction("退出")
        quit_action.triggered.connect(self.request_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(self._tray_activated)
        tray.show()
        self._tray = tray

    def _wire_system_theme(self) -> None:
        try:
            hints = QApplication.styleHints()
            if hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._system_scheme_changed)
        except Exception:
            pass

    def _system_scheme_changed(self, *_args: Any) -> None:
        if str(self.state.store.get("theme", "system")) == "system":
            self._apply_theme("system")

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        frame = self.frameGeometry()
        frame.moveCenter(screen.availableGeometry().center())
        self.move(frame.topLeft())

    # ------------------------------------------------------------------
    # navigation and theming
    # ------------------------------------------------------------------
    def go_to(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self._current_page = key
        self._stack.setCurrentWidget(page)
        nav = self._nav_buttons.get(key)
        if nav is not None:
            nav.setChecked(True)
        try:
            page.on_show()  # type: ignore[attr-defined]
        except Exception as exc:
            self._report_error("界面切换出错", exc)

    def _apply_theme(self, name: str) -> None:
        if name not in ("system", "light", "dark", "darkred"):
            name = "system"
        app = QApplication.instance()
        if app is None:
            return
        resolved = resolve_theme(name, app)
        apply_palette(app, resolved)
        apply_native_frame(self, resolved)

    def apply_theme(self, name: str) -> None:
        self._apply_theme(name)

    def _tick(self) -> None:
        if not self.isVisible() or not self._current_page:
            return
        page = self._pages.get(self._current_page)
        if page is None:
            return
        try:
            page.tick()  # type: ignore[attr-defined]
        except Exception as exc:
            if self._current_page not in self._tick_errors:
                self._tick_errors.add(self._current_page)
                self._report_error("界面刷新出错", exc)

    # ------------------------------------------------------------------
    # background tasks
    # ------------------------------------------------------------------
    def run_task(
        self,
        fn: Callable[[Callable[[str, int | None], None]], Any],
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
        on_progress: Callable[[str, Any], None] | None = None,
    ) -> None:
        worker = Worker(fn)
        self._workers.add(worker)
        signals = worker.signals
        if on_success is not None:
            signals.succeeded.connect(
                lambda result, callback=on_success: self._invoke(callback, result)
            )
        if on_error is not None:
            signals.failed.connect(
                lambda exc, callback=on_error: self._invoke(callback, exc)
            )
        if on_progress is not None:
            signals.progress.connect(
                lambda text, percent, callback=on_progress: self._invoke_progress(
                    callback, text, percent
                )
            )
        signals.finished.connect(lambda w=worker: self._task_finished(w))
        QThreadPool.globalInstance().start(worker)

    def _task_finished(self, worker: Worker) -> None:
        self._workers.discard(worker)

    def _invoke(self, callback: Callable[[Any], None], value: Any) -> None:
        try:
            callback(value)
        except Exception as exc:
            self._report_error("操作结果处理出错", exc)

    def _invoke_progress(
        self, callback: Callable[[str, Any], None], text: str, percent: Any
    ) -> None:
        try:
            callback(text, percent)
        except Exception as exc:
            self._report_error("进度更新出错", exc)

    def _report_error(self, title: str, exc: BaseException) -> None:
        message = self.state.redactor.redact(str(exc).strip()) or "操作没有完成。"
        try:
            self.state.log(f"{title}：{message}")
        except Exception:
            pass
        show_error(self, title, message)

    def _auto_start_services(self) -> None:
        if self._force_quit or self._shut_down:
            return
        page = self._pages.get("services")

        def work(progress):
            if not self.state.setup_ready_light():
                return None
            return self.state.all_services("start", progress=progress)

        def done(result):
            if result is None:
                return
            errors = list(result.get("errors") or []) if isinstance(result, dict) else []
            if page is not None:
                if errors:
                    page.notify("自动启动时有服务没起来：" + "；".join(errors), "warning")  # type: ignore[attr-defined]
                else:
                    page.notify("服务已按设置自动启动。", "success")  # type: ignore[attr-defined]

        def failed(exc):
            if page is not None:
                page.notify(  # type: ignore[attr-defined]
                    "自动启动没有完成：" + self.state.redactor.redact(str(exc)),
                    "warning",
                )

        self.run_task(work, on_success=done, on_error=failed)

    # ------------------------------------------------------------------
    # tray and window lifecycle
    # ------------------------------------------------------------------
    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _hide_to_tray(self) -> None:
        self.hide()
        if self._tray is not None and not self._tray_hint_shown:
            self._tray_hint_shown = True
            try:
                if QSystemTrayIcon.supportsMessages():
                    self._tray.showMessage(
                        APP_NAME,
                        "程序还在后台运行。双击托盘图标可以重新打开。",
                        QSystemTrayIcon.MessageIcon.Information,
                        2600,
                    )
            except Exception:
                pass

    def _can_close(self) -> bool:
        if not self._workers:
            return True
        show_message(
            self,
            "还有任务正在进行",
            "等它完成，或者在对应页面取消后再退出。",
            "info",
        )
        return False

    def _shut_down_once(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        if hasattr(self, "_timer") and self._timer is not None:
            self._timer.stop()
        if self._tray is not None:
            self._tray.hide()
            self._tray = None
        try:
            self.state.shutdown()
        except Exception:
            pass

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._force_quit:
            event.accept()
            self._shut_down_once()
            return

        if self._tray is not None and bool(self.state.store.get("close_to_tray", True)):
            event.ignore()
            self._hide_to_tray()
            return

        if not self._can_close():
            event.ignore()
            return

        event.accept()
        self._shut_down_once()
        app = QApplication.instance()
        if app is not None:
            QTimer.singleShot(0, app.quit)

    def request_quit(self) -> None:
        if self._shut_down:
            return
        if not self._can_close():
            return
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()
