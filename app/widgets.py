"""Reusable painted widgets: color swatches, similar-color rows, stack-path cards."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import theme
from .colors import PencilColor, rgb_to_hex
from .mixing import StackSuggestion


def contrast_text_color(rgb) -> QColor:
    r, g, b = (max(0, min(255, int(c))) / 255.0 for c in rgb)
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return QColor("#141414") if lum > 0.179 else QColor("#ffffff")


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class ColorSwatch(QWidget):
    clicked = Signal()

    def __init__(self, rgb=(128, 128, 128), text: str = "", parent=None, font_pt: int = 9, clickable: bool = False, outline: str | None = None):
        super().__init__(parent)
        self._rgb = tuple(int(c) for c in rgb)
        self._text = text
        self._font_pt = font_pt
        self._clickable = clickable
        self._outline = outline
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not clickable)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_color(self, rgb, text: str | None = None) -> None:
        self._rgb = tuple(int(c) for c in rgb)
        if text is not None:
            self._text = text
        self.update()

    def set_text(self, text: str) -> None:
        self._text = text
        self.update()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(fm.height() * 6, fm.height() * 3)

    def minimumSizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(fm.height() * 2, fm.height() * 2)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(4.0, self.fontMetrics().height() * 0.32)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        p.fillPath(path, QColor(*self._rgb))
        if self._outline:
            pen = QPen(QColor(self._outline))
            pen.setWidthF(max(1.5, self.fontMetrics().height() * 0.11))
            p.setPen(pen)
            p.drawPath(path)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 36), 1))
            p.drawPath(path)
        if self._text:
            font = theme.ui_font(self._font_pt, bold=True)
            p.setFont(font)
            p.setPen(contrast_text_color(self._rgb))
            fm = QFontMetrics(font)
            pad = fm.height() * 0.5
            text = fm.elidedText(self._text, Qt.TextElideMode.ElideMiddle, max(10, int(rect.width() - pad * 2)))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    def mouseReleaseEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class SimilarRow(QFrame):
    def __init__(self, card: PencilColor, delta_e: float, parent=None, on_click=None):
        super().__init__(parent)
        self.card = card
        self.delta_e = delta_e
        self._on_click = on_click
        self._selected = False
        self.setObjectName("row")
        self.setProperty("selected", "false")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        fm = self.fontMetrics()
        side = int(fm.height() * 2.7)
        m = self.layout_margin()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(m, m, m, m)
        layout.setSpacing(int(fm.height() * 0.65))

        self.swatch = ColorSwatch(card.rgb, "", font_pt=9)
        self.swatch.setFixedSize(side, side)
        layout.addWidget(self.swatch)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(int(fm.height() * 0.12))
        top_line = QHBoxLayout()
        top_line.setContentsMargins(0, 0, 0, 0)
        top_line.setSpacing(int(fm.height() * 0.4))
        code = QLabel(card.code)
        code.setFont(theme.mono_font(10, bold=True))
        name = QLabel(card.name)
        name.setFont(theme.ui_font(10))
        name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        name.setMinimumWidth(fm.height() * 4)
        top_line.addWidget(code)
        top_line.addWidget(name, 1)
        bottom_line = QLabel(card.hex)
        bottom_line.setFont(theme.mono_font(9))
        bottom_line.setStyleSheet(f"color: {theme.MUTED};")
        text_col.addLayout(top_line)
        text_col.addWidget(bottom_line)
        layout.addLayout(text_col, 1)

        badge = QLabel(f"ΔE {delta_e:.1f}")
        badge.setFont(theme.mono_font(9, bold=True))
        badge.setStyleSheet(f"color: {theme.ACCENT};")
        badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(badge)

        for lbl in (code, name, bottom_line, badge, self.swatch):
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def layout_margin(self) -> int:
        return max(4, int(self.fontMetrics().height() * 0.35))

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.setProperty("selected", "true" if selected else "false")
        repolish(self)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._on_click:
                self._on_click(self.card)
        super().mouseReleaseEvent(event)


class PathRow(QFrame):
    def __init__(self, suggestion: StackSuggestion, target_rgb, parent=None, on_click=None):
        super().__init__(parent)
        self.suggestion = suggestion
        self._on_click = on_click
        self.setObjectName("pathCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击复制色号路径")
        fm = self.fontMetrics()
        pad = int(fm.height() * 0.55)

        root = QVBoxLayout(self)
        root.setContentsMargins(pad, pad, pad, pad)
        root.setSpacing(int(fm.height() * 0.38))

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(int(fm.height() * 0.18))
        square = int(fm.height() * 2.05)
        trail = suggestion.intermediate_hex
        for i, hexv in enumerate(trail):
            rgb = tuple(int(hexv[j:j + 2], 16) for j in (1, 3, 5))
            is_last = i == len(trail) - 1
            sw = ColorSwatch(rgb, "", font_pt=8, outline=theme.ACCENT if is_last else None)
            sw.setFixedSize(square, square)
            sw.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            top.addWidget(sw)
            if not is_last:
                arrow = QLabel("›")
                arrow.setFont(theme.ui_font(12))
                arrow.setStyleSheet(f"color: {theme.MUTED};")
                arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                top.addWidget(arrow)
        top.addStretch(1)
        badge = QLabel(f"ΔE {suggestion.delta_e:.1f}")
        badge.setFont(theme.mono_font(9, bold=True))
        badge.setStyleSheet(f"color: {theme.ACCENT};")
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        top.addWidget(badge)
        root.addLayout(top)

        steps_text = "  →  ".join(f"{s.card.code} {s.card.name}·{s.pressure_name}" for s in suggestion.steps)
        path_lbl = QLabel(steps_text)
        path_lbl.setFont(theme.ui_font(9))
        path_lbl.setWordWrap(True)
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        path_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(path_lbl)

        target_hex = rgb_to_hex(target_rgb)
        info = QLabel(f"叠色结果 {suggestion.result_hex}  ·  目标 {target_hex}  ·  点击复制路径")
        info.setFont(theme.ui_font(8))
        info.setStyleSheet(f"color: {theme.MUTED};")
        info.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(info)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._on_click:
                self._on_click(self.suggestion)
        super().mouseReleaseEvent(event)
