"""Colour palettes and the application stylesheet.

The interface intentionally has a small, calm palette: the light and dark
palettes stay close to the original launcher's layout, while the optional dark
red palette borrows the red and near-black from the application icon.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "BG": "#F4F5F7",
    "SIDEBAR": "#FFFFFF",
    "CARD": "#FFFFFF",
    "CARD_ALT": "#F6F7F9",
    "BORDER": "#E3E5EA",
    "CARD_BORDER": "#E3E5EA",
    "TEXT": "#1F2329",
    "TEXT_SECONDARY": "#4B5563",
    "MUTED": "#7C8492",
    "INPUT": "#FFFFFF",
    "INPUT_BORDER": "#D5D9E0",
    "ACCENT": "#C63E49",
    "ACCENT_HOVER": "#AE313B",
    "ACCENT_PRESSED": "#91262F",
    "ACCENT_SOFT": "#FBEAEC",
    "ON_ACCENT": "#FFFFFF",
    "SUCCESS": "#19734B",
    "SUCCESS_SOFT": "#E8F5EE",
    "WARNING": "#9A5708",
    "WARNING_SOFT": "#FFF3E2",
    "DANGER": "#B3261E",
    "DANGER_SOFT": "#FDECEA",
    "INFO": "#2563A8",
    "INFO_SOFT": "#EAF2FB",
    "NEUTRAL": "#5F6673",
    "NEUTRAL_SOFT": "#EFF1F4",
    "SCROLL": "#C8CCD4",
    "SELECTION": "#F3D5D8",
    "TOOLTIP_BG": "#262A31",
    "TOOLTIP_TEXT": "#FFFFFF",
    "CAPTION": "#F4F5F7",
    "CAPTION_TEXT": "#1F2329",
    "DARK": False,
}

DARK = {
    "BG": "#17181D",
    "SIDEBAR": "#1D1F26",
    "CARD": "#22242C",
    "CARD_ALT": "#2A2D36",
    "BORDER": "#353845",
    "CARD_BORDER": "#323540",
    "TEXT": "#EDEFF3",
    "TEXT_SECONDARY": "#C5C9D3",
    "MUTED": "#939AAB",
    "INPUT": "#1B1D24",
    "INPUT_BORDER": "#3B3F4D",
    "ACCENT": "#E05D68",
    "ACCENT_HOVER": "#EC737D",
    "ACCENT_PRESSED": "#C84B56",
    "ACCENT_SOFT": "#3A2227",
    "ON_ACCENT": "#1A0B0D",
    "SUCCESS": "#63C28F",
    "SUCCESS_SOFT": "#1F3329",
    "WARNING": "#E2A756",
    "WARNING_SOFT": "#3A2F1E",
    "DANGER": "#F07B73",
    "DANGER_SOFT": "#3C2021",
    "INFO": "#7FB2EC",
    "INFO_SOFT": "#1F2E40",
    "NEUTRAL": "#B6BCC8",
    "NEUTRAL_SOFT": "#2C2F38",
    "SCROLL": "#4A4F5E",
    "SELECTION": "#5A3037",
    "TOOLTIP_BG": "#F0F1F3",
    "TOOLTIP_TEXT": "#1A1D24",
    "CAPTION": "#17181D",
    "CAPTION_TEXT": "#EDEFF3",
    "DARK": True,
}

DARKRED = {
    "BG": "#140B0D",
    "SIDEBAR": "#1B0E11",
    "CARD": "#211316",
    "CARD_ALT": "#2A181C",
    "BORDER": "#3B2025",
    "CARD_BORDER": "#3B2025",
    "TEXT": "#F3E6E6",
    "TEXT_SECONDARY": "#D3B9BC",
    "MUTED": "#B08E93",
    "INPUT": "#1A0F12",
    "INPUT_BORDER": "#4A2A30",
    "ACCENT": "#D94B4B",
    "ACCENT_HOVER": "#E76767",
    "ACCENT_PRESSED": "#BE3A3A",
    "ACCENT_SOFT": "#3A1B20",
    "ON_ACCENT": "#1B0B0D",
    "SUCCESS": "#7CC79A",
    "SUCCESS_SOFT": "#1F3027",
    "WARNING": "#E2A854",
    "WARNING_SOFT": "#3A2C1D",
    "DANGER": "#F07D7D",
    "DANGER_SOFT": "#3E1F22",
    "INFO": "#82A9D9",
    "INFO_SOFT": "#1E2A38",
    "NEUTRAL": "#C6A9AD",
    "NEUTRAL_SOFT": "#321D21",
    "SCROLL": "#5A3037",
    "SELECTION": "#632B33",
    "TOOLTIP_BG": "#F6ECEC",
    "TOOLTIP_TEXT": "#2A1216",
    "CAPTION": "#140B0D",
    "CAPTION_TEXT": "#F3E6E6",
    "DARK": True,
}

PALETTES = {"light": LIGHT, "dark": DARK, "darkred": DARKRED}
THEME_LABELS = (
    ("跟随系统", "system"),
    ("浅色", "light"),
    ("深色", "dark"),
    ("暗红", "darkred"),
)


def resolve_theme(name: str, app: QApplication | None = None) -> str:
    """Return the concrete palette name for a stored theme preference."""
    if name in PALETTES:
        return name
    dark = False
    try:
        if app is not None:
            dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        dark = False
    return "dark" if dark else "light"


def _asset_path(name: str) -> str:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        for candidate in (base / "resources" / name, base / name):
            if candidate.exists():
                return candidate.as_posix()
        return (base / "resources" / name).as_posix()
    return (Path(__file__).resolve().parents[2] / "resources" / name).as_posix()


_STYLE = Template(
    """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    font-size: 13px;
    outline: none;
}
QMainWindow, QDialog, QWidget#Page, QWidget#Content {
    background: $BG;
    color: $TEXT;
}
QWidget {
    color: $TEXT;
}
QToolTip {
    background: $TOOLTIP_BG;
    color: $TOOLTIP_TEXT;
    border: 1px solid $BORDER;
    padding: 5px 7px;
}
QFrame#Sidebar {
    background: $SIDEBAR;
    border-right: 1px solid $BORDER;
}
QLabel#BrandTitle { font-size: 16px; font-weight: 700; }
QLabel#BrandSub { color: $MUTED; font-size: 11px; }
QLabel#Version { color: $MUTED; font-size: 11px; }
QLabel#PageTitle { font-size: 24px; font-weight: 700; }
QLabel#PageSubtitle { color: $MUTED; font-size: 13px; }
QLabel#CardTitle { font-size: 16px; font-weight: 700; }
QLabel#SectionTitle { font-size: 16px; font-weight: 700; }
QLabel#Body { color: $TEXT_SECONDARY; line-height: 1.35; }
QLabel#Hint { color: $MUTED; font-size: 12px; }
QLabel#FieldLabel { color: $TEXT; font-size: 13px; }
QLabel#Notice {
    border-radius: 7px;
    padding: 9px 12px;
    color: $TEXT_SECONDARY;
    background: $NEUTRAL_SOFT;
    border: 1px solid $BORDER;
}
QLabel#Notice[tone="success"] { color: $SUCCESS; background: $SUCCESS_SOFT; border-color: $SUCCESS; }
QLabel#Notice[tone="warning"] { color: $WARNING; background: $WARNING_SOFT; border-color: $WARNING; }
QLabel#Notice[tone="danger"] { color: $DANGER; background: $DANGER_SOFT; border-color: $DANGER; }
QLabel#Notice[tone="info"] { color: $INFO; background: $INFO_SOFT; border-color: $INFO; }
QLabel#Badge {
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 600;
    color: $NEUTRAL;
    background: $NEUTRAL_SOFT;
}
QLabel#Badge[tone="success"] { color: $SUCCESS; background: $SUCCESS_SOFT; }
QLabel#Badge[tone="warning"] { color: $WARNING; background: $WARNING_SOFT; }
QLabel#Badge[tone="danger"] { color: $DANGER; background: $DANGER_SOFT; }
QLabel#Badge[tone="info"] { color: $INFO; background: $INFO_SOFT; }
QLabel#PathValue { color: $TEXT_SECONDARY; font-size: 12px; }
QLabel#StepNum {
    color: $ACCENT;
    background: $ACCENT_SOFT;
    border-radius: 11px;
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
    font-weight: 700;
    font-size: 12px;
    qproperty-alignment: AlignCenter;
}
QLabel#Callout {
    color: $TEXT_SECONDARY;
    background: $CARD_ALT;
    border: 1px solid $BORDER;
    border-radius: 7px;
    padding: 10px 12px;
}
QLabel#QrBox {
    background: #FFFFFF;
    border: 1px solid $BORDER;
    border-radius: 10px;
    color: #555555;
    font-size: 12px;
    qproperty-alignment: AlignCenter;
}
QFrame#Card {
    background: $CARD;
    border: 1px solid $CARD_BORDER;
    border-radius: 12px;
}
QFrame#Divider { background: $BORDER; max-height: 1px; min-height: 1px; border: none; }
QPushButton {
    padding: 7px 14px;
    border-radius: 6px;
    border: 1px solid transparent;
    font-size: 13px;
}
QPushButton#PrimaryButton {
    background: $ACCENT;
    color: $ON_ACCENT;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover { background: $ACCENT_HOVER; }
QPushButton#PrimaryButton:pressed { background: $ACCENT_PRESSED; }
QPushButton#PrimaryButton:disabled { background: $NEUTRAL_SOFT; color: $MUTED; }
QPushButton#SecondaryButton {
    background: $CARD;
    color: $TEXT;
    border: 1px solid $INPUT_BORDER;
}
QPushButton#SecondaryButton:hover { background: $ACCENT_SOFT; border-color: $ACCENT; }
QPushButton#SecondaryButton:pressed { background: $ACCENT_SOFT; }
QPushButton#SecondaryButton:disabled { background: $CARD_ALT; color: $MUTED; border-color: $BORDER; }
QPushButton#QuietButton {
    background: transparent;
    color: $TEXT_SECONDARY;
    border: 1px solid transparent;
}
QPushButton#QuietButton:hover { background: $CARD_ALT; color: $TEXT; }
QPushButton#LinkButton {
    background: transparent;
    color: $ACCENT;
    border: none;
    padding: 4px 3px;
    text-align: left;
    font-size: 12px;
}
QPushButton#LinkButton:hover { color: $ACCENT_HOVER; text-decoration: underline; }
QPushButton#NavButton {
    text-align: left;
    padding: 10px 14px;
    border-radius: 7px;
    background: transparent;
    border: none;
    color: $TEXT_SECONDARY;
    font-size: 13px;
}
QPushButton#NavButton:hover { background: $CARD_ALT; color: $TEXT; }
QPushButton#NavButton:checked {
    background: $ACCENT_SOFT;
    color: $ACCENT;
    font-weight: 700;
}
QPushButton#FaqButton {
    text-align: left;
    padding: 6px 2px;
    border: none;
    background: transparent;
    color: $TEXT;
    font-weight: 600;
}
QPushButton#FaqButton:hover { color: $ACCENT; }
QLineEdit, QComboBox, QPlainTextEdit {
    background: $INPUT;
    color: $TEXT;
    border: 1px solid $INPUT_BORDER;
    border-radius: 6px;
    padding: 7px 9px;
    selection-background-color: $ACCENT;
    selection-color: $ON_ACCENT;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $ACCENT; }
QLineEdit:read-only { color: $TEXT_SECONDARY; background: $CARD_ALT; }
QLineEdit:disabled, QComboBox:disabled { color: $MUTED; background: $CARD_ALT; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url("$CHEVRON"); width: 10px; height: 10px; }
QComboBox QAbstractItemView {
    background: $CARD;
    color: $TEXT;
    border: 1px solid $BORDER;
    selection-background-color: $ACCENT_SOFT;
    selection-color: $TEXT;
    outline: none;
}
QCheckBox { spacing: 8px; color: $TEXT; }
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid $INPUT_BORDER;
    border-radius: 4px;
    background: $INPUT;
}
QCheckBox::indicator:hover { border-color: $ACCENT; }
QCheckBox::indicator:checked { background: $ACCENT; border-color: $ACCENT; image: url("$CHECK"); }
QCheckBox::indicator:disabled { background: $CARD_ALT; border-color: $BORDER; }
QProgressBar {
    border: none;
    border-radius: 4px;
    background: $CARD_ALT;
    max-height: 8px;
    min-height: 8px;
}
QProgressBar::chunk { background: $ACCENT; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $SCROLL; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $SCROLL; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QMenu {
    background: $CARD;
    color: $TEXT;
    border: 1px solid $BORDER;
    padding: 4px;
}
QMenu::item { padding: 6px 18px; border-radius: 4px; }
QMenu::item:selected { background: $ACCENT_SOFT; color: $ACCENT; }
QPlainTextEdit#LogText {
    font-family: "Cascadia Mono", "Consolas", "Courier New", monospace;
    font-size: 12px;
    background: $CARD_ALT;
    border: 1px solid $BORDER;
}
QLabel#StatusLine { color: $MUTED; font-size: 12px; }
QLabel#QrMeta { color: $MUTED; font-size: 12px; }
"""
)


def build_stylesheet(theme: str) -> str:
    palette = PALETTES.get(theme, LIGHT)
    values = {key: value for key, value in palette.items() if key != "DARK"}
    values["CHECK"] = _asset_path("check.svg")
    values["CHEVRON"] = _asset_path("chevron.svg")
    return _STYLE.substitute(values)


def apply_palette(app: QApplication, theme: str) -> None:
    palette = PALETTES.get(theme, LIGHT)
    qp = QPalette()
    qp.setColor(QPalette.ColorRole.Window, QColor(palette["BG"]))
    qp.setColor(QPalette.ColorRole.WindowText, QColor(palette["TEXT"]))
    qp.setColor(QPalette.ColorRole.Base, QColor(palette["INPUT"]))
    qp.setColor(QPalette.ColorRole.AlternateBase, QColor(palette["CARD_ALT"]))
    qp.setColor(QPalette.ColorRole.Text, QColor(palette["TEXT"]))
    qp.setColor(QPalette.ColorRole.Button, QColor(palette["CARD"]))
    qp.setColor(QPalette.ColorRole.ButtonText, QColor(palette["TEXT"]))
    qp.setColor(QPalette.ColorRole.Highlight, QColor(palette["ACCENT"]))
    qp.setColor(QPalette.ColorRole.HighlightedText, QColor(palette["ON_ACCENT"]))
    qp.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette["TOOLTIP_BG"]))
    qp.setColor(QPalette.ColorRole.ToolTipText, QColor(palette["TOOLTIP_TEXT"]))
    qp.setColor(QPalette.ColorRole.PlaceholderText, QColor(palette["MUTED"]))
    qp.setColor(QPalette.ColorRole.Link, QColor(palette["INFO"]))
    app.setPalette(qp)
    app.setStyleSheet(build_stylesheet(theme))


def apply_native_frame(window, theme: str) -> None:
    """Ask Windows 11 to tint the native title bar (ignored on older systems)."""
    if sys.platform != "win32":
        return
    palette = PALETTES.get(theme, LIGHT)
    try:
        hwnd = int(window.winId())
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1 if palette["DARK"] else 0)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), ctypes.c_uint(20), ctypes.byref(value), ctypes.sizeof(value)
        )

        def color_ref(value_hex: str) -> int:
            value_hex = value_hex.lstrip("#")
            r, g, b = (int(value_hex[i : i + 2], 16) for i in (0, 2, 4))
            return r | (g << 8) | (b << 16)

        for attribute, token in ((34, "BORDER"), (35, "CAPTION"), (36, "CAPTION_TEXT")):
            color = ctypes.c_uint(color_ref(palette[token]))
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_uint(attribute), ctypes.byref(color), ctypes.sizeof(color)
            )
    except Exception:
        pass
