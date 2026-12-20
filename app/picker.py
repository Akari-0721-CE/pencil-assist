"""Full-screen eyedropper: one overlay per screen, captured before showing.

Everything is laid out in Qt logical pixels (point-sized fonts, mm-independent
layout) and samples the captured image by ratio, so 125%/150% scaling and
mixed-DPI multi-monitor setups work without hard-coded resolutions.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from . import theme
from .colors import rgb_to_hex


class PickerOverlay(QWidget):
    picked = Signal(object)
    cancelled = Signal()

    GRID = 15

    def __init__(self, screen, pixmap: QPixmap):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self._screen = screen
        self._pixmap = pixmap
        self._image: QImage = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
        self._image.setDevicePixelRatio(1.0)
        self._cursor_local = QPointF(0.0, 0.0)
        self._px = 0
        self._py = 0
        self._hover_rgb = (128, 128, 128)
        self._last_panel = QRect()
        self._last_hint = QRect()
        self.setGeometry(screen.geometry())
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._metrics_cache = self._compute_metrics()

    # ---------- geometry helpers ----------
    def _compute_metrics(self) -> dict:
        fm = QFontMetrics(theme.ui_font(9))
        base = max(14, fm.height())
        cell = max(10, int(round(base * 0.82)))
        n = self.GRID
        loupe = cell * n
        pad = max(4, int(base * 0.3))
        info_h = int(base * 2.1)
        panel_w = loupe + pad * 2
        panel_h = loupe + info_h + pad * 3
        hint_font = theme.ui_font(9)
        hfm = QFontMetrics(hint_font)
        hint_text = "左键取色   右键 / Esc 取消"
        hint_w = hfm.horizontalAdvance(hint_text) + int(base * 1.2)
        hint_h = int(base * 1.55)
        return {
            "base": base,
            "cell": cell,
            "n": n,
            "half": n // 2,
            "loupe": loupe,
            "pad": pad,
            "info_h": info_h,
            "panel_w": panel_w,
            "panel_h": panel_h,
            "hint_text": hint_text,
            "hint_w": hint_w,
            "hint_h": hint_h,
        }

    def _panel_rect_for(self, cur: QPointF) -> QRect:
        m = self._metrics_cache
        offset = int(m["base"] * 1.15)
        x = cur.x() + offset
        y = cur.y() + offset
        if x + m["panel_w"] > self.width():
            x = cur.x() - offset - m["panel_w"]
        if y + m["panel_h"] > self.height():
            y = cur.y() - offset - m["panel_h"]
        x = max(m["pad"], min(self.width() - m["panel_w"] - m["pad"], int(x)))
        y = max(m["pad"], min(self.height() - m["panel_h"] - m["pad"], int(y)))
        return QRect(x, y, m["panel_w"], m["panel_h"])

    def _hint_rect(self) -> QRect:
        m = self._metrics_cache
        hx = max(m["pad"], (self.width() - m["hint_w"]) // 2)
        hy = max(m["pad"], self.height() - m["hint_h"] - int(m["base"] * 2.2))
        return QRect(hx, hy, m["hint_w"], m["hint_h"])

    def _to_image_pixel(self, local: QPointF) -> tuple[int, int]:
        iw, ih = self._image.width(), self._image.height()
        if iw <= 0 or ih <= 0:
            return 0, 0
        x = int(local.x() / max(1, self.width()) * iw)
        y = int(local.y() / max(1, self.height()) * ih)
        return max(0, min(iw - 1, x)), max(0, min(ih - 1, y))

    def _image_rgb(self, x: int, y: int) -> tuple[int, int, int]:
        x = max(0, min(self._image.width() - 1, x))
        y = max(0, min(self._image.height() - 1, y))
        c = self._image.pixel(x, y)
        return (c >> 16) & 255, (c >> 8) & 255, c & 255

    def _update_hover(self, local: QPointF) -> None:
        self._cursor_local = local
        self._px, self._py = self._to_image_pixel(local)
        self._hover_rgb = self._image_rgb(self._px, self._py)
        new_panel = self._panel_rect_for(local)
        dirty = new_panel.united(self._last_panel).adjusted(-3, -3, 3, 3)
        self._last_panel = new_panel
        self.update(dirty)

    def prefill_cursor(self, global_pos: QPoint) -> None:
        local = self.mapFromGlobal(global_pos)
        self._cursor_local = QPointF(local)
        self._px, self._py = self._to_image_pixel(self._cursor_local)
        self._hover_rgb = self._image_rgb(self._px, self._py)
        self._last_panel = self._panel_rect_for(self._cursor_local)
        self._last_hint = self._hint_rect()
        self.update()

    # ---------- events ----------
    def enterEvent(self, event) -> None:
        self.activateWindow()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        try:
            self.grabKeyboard()
        except Exception:
            pass
        super().enterEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._update_hover(event.position())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._update_hover(event.position())
            self.picked.emit(QColor(*self._hover_rgb))
        elif event.button() == Qt.MouseButton.RightButton:
            self.cancelled.emit()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    # ---------- painting ----------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        # 1) background: draw only the dirty region, mapped 1:1 to captured pixels
        dirty = event.rect()
        iw, ih = self._image.width(), self._image.height()
        if iw > 0 and ih > 0:
            sx = dirty.x() / max(1, self.width()) * iw
            sy = dirty.y() / max(1, self.height()) * ih
            sw = dirty.width() / max(1, self.width()) * iw
            sh = dirty.height() / max(1, self.height()) * ih
            p.drawImage(QRectF(dirty), self._image, QRectF(sx, sy, sw, sh))

        m = self._metrics_cache
        cell, n, half, pad, loupe, info_h = m["cell"], m["n"], m["half"], m["pad"], m["loupe"], m["info_h"]
        base = m["base"]
        pr = self._last_panel if not self._last_panel.isNull() else self._panel_rect_for(self._cursor_local)

        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.setBrush(QColor(20, 22, 26, 242))
        p.drawRoundedRect(QRectF(pr), base * 0.55, base * 0.55)

        gx0 = pr.x() + pad
        gy0 = pr.y() + pad
        for gy in range(n):
            sy = self._py + gy - half
            for gx in range(n):
                sx = self._px + gx - half
                r, g, b = self._image_rgb(sx, sy)
                p.fillRect(gx0 + gx * cell, gy0 + gy * cell, cell, cell, QColor(r, g, b))

        cx = gx0 + half * cell
        cy = gy0 + half * cell
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 235), 2))
        p.drawRect(cx, cy, cell, cell)
        p.setPen(QPen(QColor(0, 0, 0, 220), 1))
        p.drawRect(cx + 1, cy + 1, cell - 2, cell - 2)

        info_top = gy0 + loupe + pad
        chip = int(info_h * 0.82)
        chip_x = gx0
        chip_y = info_top + (info_h - chip) // 2
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.setBrush(QColor(*self._hover_rgb))
        p.drawRoundedRect(QRectF(chip_x, chip_y, chip, chip), base * 0.3, base * 0.3)

        text_x = chip_x + chip + pad + 2
        text_w = max(10, pr.right() - pad - text_x)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.mono_font(10, bold=True))
        p.drawText(
            QRectF(text_x, info_top, text_w, info_h / 2.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            rgb_to_hex(self._hover_rgb),
        )
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.ui_font(8))
        p.drawText(
            QRectF(text_x, info_top + info_h / 2.0, text_w, info_h / 2.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "RGB  {}  {}  {}".format(*self._hover_rgb),
        )

        hr = self._last_hint if not self._last_hint.isNull() else self._hint_rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 22, 26, 225))
        p.drawRoundedRect(QRectF(hr), hr.height() / 2.0, hr.height() / 2.0)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.ui_font(9))
        p.drawText(QRectF(hr), Qt.AlignmentFlag.AlignCenter, m["hint_text"])
        p.end()


class PickerController(QObject):
    picked = Signal(tuple)
    started = Signal()
    finished = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overlays: list[PickerOverlay] = []
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self) -> bool:
        if self._active:
            return False
        grabs = []
        for screen in QGuiApplication.screens():
            pm = screen.grabWindow(0)
            if pm.isNull():
                continue
            grabs.append((screen, pm))
        if not grabs:
            self.finished.emit(False)
            return False
        self._active = True
        cursor_pos = QCursor.pos()
        for screen, pm in grabs:
            overlay = PickerOverlay(screen, pm)
            overlay.picked.connect(self._handle_picked)
            overlay.cancelled.connect(self._handle_cancelled)
            self._overlays.append(overlay)
        focus = self._overlays[0]
        for overlay in self._overlays:
            overlay.show()
            overlay.raise_()
            overlay.prefill_cursor(cursor_pos)
            if overlay.geometry().contains(cursor_pos):
                focus = overlay
        focus.activateWindow()
        focus.setFocus(Qt.FocusReason.MouseFocusReason)
        try:
            focus.grabKeyboard()
        except Exception:
            pass
        self.started.emit()
        return True

    def cancel(self) -> None:
        if not self._active:
            return
        self._cleanup()
        self.finished.emit(False)

    def _handle_picked(self, color: QColor) -> None:
        if not self._active:
            return
        rgb = (color.red(), color.green(), color.blue())
        self._cleanup()
        self.picked.emit(rgb)
        self.finished.emit(True)

    def _handle_cancelled(self) -> None:
        if not self._active:
            return
        self._cleanup()
        self.finished.emit(False)

    def _cleanup(self) -> None:
        self._active = False
        overlays = self._overlays
        self._overlays = []
        for overlay in overlays:
            try:
                overlay.releaseKeyboard()
            except Exception:
                pass
            overlay.hide()
            overlay.close()
            overlay.deleteLater()
