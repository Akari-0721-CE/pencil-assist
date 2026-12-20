"""Always-on-top swatch compare window: drag it next to a photo or a real drawing."""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QMenu, QSizeGrip, QWidget

from . import theme
from .colors import rgb_to_hex
from .widgets import contrast_text_color

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_LAYERED = 0x00080000


class CompareWindow(QWidget):
    click_through_toggled = Signal(bool)
    hide_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setWindowTitle("色块比对")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self._target_rgb = (128, 128, 128)
        self._target_label = ""
        self._ref_rgb: tuple[int, int, int] | None = None
        self._ref_label = ""
        self._drag_offset: QPoint | None = None
        self._click_through = False

        fm = self.fontMetrics()
        self.setMinimumSize(fm.height() * 14, fm.height() * 6)
        self._grip = QSizeGrip(self)
        self._grip.setToolTip("拖动调整大小")
        self._grip.setStyleSheet("QSizeGrip { background: transparent; width: 18px; height: 18px; }")
        self._grip.raise_()

    # ---------- data ----------
    def set_target(self, rgb, label: str) -> None:
        self._target_rgb = tuple(int(c) for c in rgb)
        self._target_label = label
        self.update()

    def set_reference(self, rgb, label: str) -> None:
        self._ref_rgb = tuple(int(c) for c in rgb) if rgb is not None else None
        self._ref_label = label
        self.update()

    @property
    def click_through(self) -> bool:
        return self._click_through

    # ---------- placement ----------
    def place_default(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        fm = self.fontMetrics()
        w = max(int(avail.width() * 0.30), fm.height() * 16)
        h = max(int(avail.height() * 0.18), fm.height() * 7)
        w = min(w, int(avail.width() * 0.5))
        h = min(h, int(avail.height() * 0.4))
        margin = fm.height() * 2
        self.resize(w, h)
        self.move(avail.x() + avail.width() - w - margin, avail.y() + avail.height() - h - margin)

    def restore_geometry(self, geometry: bytes) -> bool:
        if geometry and self.restoreGeometry(geometry):
            for screen in QGuiApplication.screens():
                if screen.availableGeometry().intersects(self.geometry()):
                    return True
            self.place_default()
            return False
        self.place_default()
        return False

    # ---------- click-through via Win32 ----------
    def set_click_through(self, enabled: bool) -> None:
        if enabled == self._click_through:
            return
        self._click_through = enabled
        if sys.platform == "win32":
            hwnd = int(self.winId())
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            get = user32.GetWindowLongPtrW
            put = user32.SetWindowLongPtrW
            get.argtypes = [ctypes.c_void_p, ctypes.c_int]
            get.restype = ctypes.c_ssize_t
            put.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            put.restype = ctypes.c_ssize_t
            style = get(hwnd, _GWL_EXSTYLE)
            if enabled:
                style = style | _WS_EX_TRANSPARENT | _WS_EX_LAYERED
            else:
                style = (style & ~_WS_EX_TRANSPARENT) | _WS_EX_LAYERED
            put(hwnd, _GWL_EXSTYLE, style)
        else:
            was_visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, enabled)
            if was_visible:
                self.show()
        self.update()
        self.click_through_toggled.emit(enabled)

    # ---------- events ----------
    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()
        self.hide_requested.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._grip.move(self.width() - self._grip.width(), self.height() - self._grip.height())

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._show_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self.unsetCursor()
        super().mouseReleaseEvent(event)

    def _show_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_through = menu.addAction("鼠标穿透（锁定色块，点击穿透到下层）")
        act_through.setCheckable(True)
        act_through.setChecked(self._click_through)
        act_hide = menu.addAction("隐藏比对窗")
        chosen = menu.exec(global_pos)
        if chosen is act_through:
            self.set_click_through(not self._click_through)
        elif chosen is act_hide:
            self.hide_requested.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        fm = QFontMetrics(theme.ui_font(9))
        base = fm.height()

        panes = [(self._target_rgb, self._target_label, "目标")]
        if self._ref_rgb is not None:
            panes.append((self._ref_rgb, self._ref_label, "对比"))
        pw = rect.width() / len(panes)

        for i, (rgb, label, tag) in enumerate(panes):
            pane = QRectF(i * pw, 0, pw, rect.height())
            p.fillRect(pane, QColor(*rgb))

            lines = [ln for ln in (label.strip(), rgb_to_hex(rgb)) if ln]
            text_color = contrast_text_color(rgb)
            strip_h = min(pane.height() * 0.55, base * (1.35 * len(lines) + 1.1))
            if strip_h >= base * 1.1:
                strip = QRectF(pane.x() + base * 0.35, pane.bottom() - strip_h - base * 0.3, pane.width() - base * 0.7, strip_h)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 120) if text_color.name() == "#ffffff" else QColor(255, 255, 255, 165))
                p.drawRoundedRect(strip, base * 0.3, base * 0.3)

                p.setPen(text_color)
                line_h = (strip.height() - base * 0.3) / max(1, len(lines))
                for j, line in enumerate(lines):
                    if j == 0:
                        p.setFont(theme.ui_font(9, bold=True))
                    else:
                        p.setFont(theme.mono_font(8))
                    t = QFontMetrics(p.font()).elidedText(line, Qt.TextElideMode.ElideMiddle, int(strip.width() - base * 0.5))
                    p.drawText(QRectF(strip.x() + base * 0.25, strip.y() + base * 0.15 + j * line_h, strip.width() - base * 0.5, line_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t)

            tag_font = theme.ui_font(8, bold=True)
            p.setFont(tag_font)
            tfm = QFontMetrics(tag_font)
            tag_w = tfm.horizontalAdvance(tag) + base * 0.7
            tag_h = base * 1.35
            tag_rect = QRectF(pane.x() + base * 0.35, pane.y() + base * 0.35, tag_w, tag_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 22, 26, 170))
            p.drawRoundedRect(tag_rect, tag_h / 2.0, tag_h / 2.0)
            p.setPen(QColor(theme.TEXT))
            p.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag)

        if len(panes) > 1:
            p.setPen(QPen(QColor(theme.BG), max(2.0, base * 0.18)))
            p.drawLine(int(pw), 0, int(pw), self.height())

        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

        if self._click_through:
            badge = "穿透中 · 右键菜单不可用，到主窗口关闭"
            p.setFont(theme.ui_font(8))
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(QRectF(rect).adjusted(base * 0.6, base * 0.4, -base * 0.6, -base * 0.4), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, badge)
        p.end()
