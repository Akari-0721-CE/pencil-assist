"""Colors, fonts and global stylesheet. Sizes follow Qt logical pixels / point sizes,
so everything scales with the OS DPI instead of being pinned to a resolution."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

BG = "#17191d"
PANEL = "#22252b"
PANEL_ALT = "#2a2e35"
ROW_HOVER = "#31363e"
BORDER = "#3a4049"
TEXT = "#e9ebee"
MUTED = "#9aa3ad"
ACCENT = "#e9b44c"
ACCENT_HOVER = "#f4c465"
ACCENT_DIM = "#3d3425"
DANGER = "#e06c6c"

_UI_CANDIDATES = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Noto Sans CJK SC", "PingFang SC", "Arial"]
_MONO_CANDIDATES = ["Cascadia Mono", "Consolas", "JetBrains Mono", "Courier New"]

families: set[str] = set()


def _pick_family(candidates: list[str]) -> str:
    for name in candidates:
        if name in families:
            return name
    return candidates[-1]


def init_fonts() -> None:
    families.clear()
    families.update(QFontDatabase.families())


def ui_font(point_size: int = 10, bold: bool = False) -> QFont:
    if not families:
        init_fonts()
    f = QFont(_pick_family(_UI_CANDIDATES))
    f.setPointSize(point_size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def mono_font(point_size: int = 10, bold: bool = False) -> QFont:
    if not families:
        init_fonts()
    f = QFont(_pick_family(_MONO_CANDIDATES))
    f.setPointSize(point_size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def qcolor(rgb, alpha: int = 255) -> QColor:
    r, g, b = (int(c) for c in rgb)
    return QColor(r, g, b, alpha)


STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    background-color: {BG};
    color: {TEXT};
}}
QFrame#panel {{
    background-color: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QLabel {{
    background: transparent;
    border: none;
}}
QLabel#title {{
    color: {TEXT};
}}
QLabel#subtitle, QLabel#muted, QLabel#hint {{
    color: {MUTED};
}}
QLabel#sectionTitle {{
    color: {TEXT};
    font-weight: 600;
}}
QPushButton {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 14px;
}}
QPushButton:hover {{
    background-color: {ROW_HOVER};
}}
QPushButton:pressed {{
    background-color: {BORDER};
}}
QPushButton:disabled {{
    color: {MUTED};
    background-color: {PANEL};
}}
QPushButton#primary {{
    background-color: {ACCENT};
    color: #1c1a14;
    border: 1px solid {ACCENT};
    font-weight: 600;
}}
QPushButton#primary:hover {{
    background-color: {ACCENT_HOVER};
}}
QPushButton#toggle:checked {{
    background-color: {ACCENT_DIM};
    border-color: {ACCENT};
    color: {ACCENT_HOVER};
}}
QLineEdit {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {ACCENT};
    selection-color: #1c1a14;
}}
QLineEdit:focus {{
    border-color: {ACCENT};
}}
QSpinBox {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 5px 8px;
    min-width: 3em;
}}
QSpinBox:focus {{
    border-color: {ACCENT};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 1.4em;
    border: none;
    background: transparent;
}}
QSlider::groove:horizontal {{
    height: 6px;
    background: {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
    background: {ACCENT_HOVER};
    border: 1px solid #1c1a14;
}}
QSlider::handle:horizontal:hover {{
    background: #ffe09a;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: #4d5560;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER};
    border-radius: 4px;
    min-width: 30px;
}}
QFrame#row {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
}}
QFrame#row:hover {{
    background-color: {ROW_HOVER};
}}
QFrame#row[selected="true"] {{
    background-color: {ACCENT_DIM};
    border: 1px solid {ACCENT};
}}
QFrame#pathCard {{
    background-color: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#pathCard:hover {{
    border-color: {ACCENT};
}}
QToolTip {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 6px;
}}
QMenu {{
    background-color: {PANEL_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {ROW_HOVER};
}}
"""


def apply_theme(app: QApplication) -> None:
    init_fonts()
    app.setFont(ui_font(10))
    app.setStyleSheet(STYLESHEET)
