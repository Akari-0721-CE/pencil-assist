"""Application entry: PySide6 UI, global hotkey, tray and wiring."""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .colors import PencilColor, find_nearest, parse_hex, rgb_to_hex
from .compare_window import CompareWindow
from .mixing import search_stacks
from .picker import PickerController
from .widgets import ColorSwatch, PathRow, SimilarRow, repolish

DEFAULT_RGB = (197, 139, 192)
HOTKEY_ID = 0xA5C1
WM_HOTKEY = 0x0312


def make_icon() -> QIcon:
    icon = QIcon()
    for size in (32, 64, 128):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        margin = size * 0.08
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#e9b44c"))
        grad.setColorAt(1.0, QColor("#c58bc0"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(int(margin), int(margin), int(size - 2 * margin), int(size - 2 * margin), size * 0.24, size * 0.24)
        p.setBrush(QColor("#1c1a14"))
        r = size * 0.23
        p.drawEllipse(int(size * 0.36), int(size * 0.36), int(r), int(r))
        p.setBrush(QColor("#fdf6e3"))
        r2 = size * 0.12
        p.drawEllipse(int(size * 0.22), int(size * 0.22), int(r2), int(r2))
        p.end()
        icon.addPixmap(pm)
    return icon


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self._id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, eventType, message):
        try:
            etype = bytes(eventType)
        except Exception:
            etype = b""
        if etype in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                addr = message if isinstance(message, int) else int(message.__int__())
                msg = ctypes.wintypes.MSG.from_address(addr)
                if msg.message == WM_HOTKEY and int(msg.wParam) == self._id:
                    QTimer.singleShot(0, self._callback)
                    return True, 0
            except Exception:
                pass
        return False, 0


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self._settings = QSettings("PencilAssist", "PencilAssist")
        self._current_rgb: tuple[int, int, int] = DEFAULT_RGB
        self._ref_card: PencilColor | None = None
        self._similar_rows: list[SimilarRow] = []
        self._history: list[tuple[int, int, int]] = []
        self._max_layers = 3
        self._closing = False
        self._hotkey_ok = False
        self._hotkey_text = "Ctrl+Alt+C"
        self._hotkey_filter: _HotkeyFilter | None = None
        self._tray: QSystemTrayIcon | None = None
        self._tray_pick_action = None
        self._compare_ready = False
        self._restore_compare_visible = False

        self.setWindowTitle("彩铅配色助手 · Prismacolor 150")
        self.setWindowIcon(make_icon())

        self._build_ui()

        self._compare = CompareWindow()
        self._compare.click_through_toggled.connect(self._on_compare_click_through)
        self._compare.hide_requested.connect(lambda: self.set_compare_visible(False))

        self._picker = PickerController(self)
        self._picker.picked.connect(self._on_picked)
        self._picker.finished.connect(self._on_pick_finished)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(140)
        self._debounce.timeout.connect(self._refresh_stacks)

        self._init_tray()
        self._restore_settings()
        self._set_current(self._current_rgb, add_history=False)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        fm = self.fontMetrics().height()
        base = max(14, fm)
        self._base = base
        self.setMinimumSize(base * 42, base * 28)

        root = QVBoxLayout(self)
        root.setContentsMargins(base, int(base * 0.85), base, int(base * 0.7))
        root.setSpacing(int(base * 0.7))

        header = QHBoxLayout()
        header.setSpacing(int(base * 0.75))
        title_col = QVBoxLayout()
        title_col.setSpacing(int(base * 0.1))
        title = QLabel("彩铅配色助手")
        title.setObjectName("title")
        title.setFont(theme.ui_font(16, bold=True))
        subtitle = QLabel("Prismacolor Premier 150  ·  吸管取色  ·  最相近色  ·  叠色路径")
        subtitle.setObjectName("subtitle")
        subtitle.setFont(theme.ui_font(9))
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch(1)

        self._pick_btn = QPushButton("吸管取色  Ctrl+Alt+C")
        self._pick_btn.setObjectName("primary")
        self._pick_btn.setFont(theme.ui_font(10, bold=True))
        self._pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pick_btn.setMinimumHeight(int(base * 2.35))
        self._pick_btn.setToolTip("从屏幕任意位置吸取颜色（也可点托盘图标或按全局热键）")
        self._pick_btn.clicked.connect(self.start_pick)
        header.addWidget(self._pick_btn)

        self._compare_btn = QPushButton("比对浮窗")
        self._compare_btn.setObjectName("toggle")
        self._compare_btn.setCheckable(True)
        self._compare_btn.setFont(theme.ui_font(10))
        self._compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compare_btn.setMinimumHeight(int(base * 2.35))
        self._compare_btn.setToolTip("显示/隐藏置顶色块比对浮窗")
        self._compare_btn.toggled.connect(self.set_compare_visible)
        header.addWidget(self._compare_btn)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("content")
        cols = QHBoxLayout(content)
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(int(base * 0.85))
        left_col = QVBoxLayout()
        left_col.setSpacing(int(base * 0.75))
        right_col = QVBoxLayout()
        right_col.setSpacing(int(base * 0.75))
        cols.addLayout(left_col, 11)
        cols.addLayout(right_col, 10)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # ---- current color panel ----
        panel = self._make_panel()
        pv = QVBoxLayout(panel)
        pad = int(base * 0.85)
        pv.setContentsMargins(pad, pad, pad, pad)
        pv.setSpacing(int(base * 0.5))
        head = QHBoxLayout()
        head.addWidget(self._section_label("当前颜色"))
        head.addStretch(1)
        head.addWidget(self._hint_label("点击大色块可复制 HEX"))
        pv.addLayout(head)

        self._big_swatch = ColorSwatch(self._current_rgb, rgb_to_hex(self._current_rgb), font_pt=16, clickable=True)
        self._big_swatch.setMinimumHeight(int(base * 6.0))
        self._big_swatch.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._big_swatch.setToolTip("点击复制 HEX")
        self._big_swatch.clicked.connect(lambda: self._copy(rgb_to_hex(self._current_rgb)))
        pv.addWidget(self._big_swatch, 1)

        info_row = QHBoxLayout()
        info_row.setSpacing(int(base * 0.35))
        self._rgb_label = QLabel("")
        self._rgb_label.setFont(theme.mono_font(10))
        self._rgb_label.setStyleSheet(f"color: {theme.MUTED};")
        self._rgb_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_row.addWidget(self._rgb_label, 1)
        btn_hex = QPushButton("复制 HEX")
        btn_hex.clicked.connect(lambda: self._copy(rgb_to_hex(self._current_rgb)))
        btn_rgb = QPushButton("复制 RGB")
        btn_rgb.clicked.connect(lambda: self._copy("RGB({}, {}, {})".format(*self._current_rgb)))
        info_row.addWidget(btn_hex)
        info_row.addWidget(btn_rgb)
        pv.addLayout(info_row)

        input_row = QHBoxLayout()
        input_row.setSpacing(int(base * 0.35))
        self._hex_input = QLineEdit()
        self._hex_input.setFont(theme.mono_font(10))
        self._hex_input.setPlaceholderText("直接输入 HEX 设定颜色，例如 #C58BC0 或 C58BC0")
        self._hex_input.returnPressed.connect(self._apply_hex_input)
        set_btn = QPushButton("设为当前色")
        set_btn.clicked.connect(self._apply_hex_input)
        input_row.addWidget(self._hex_input, 1)
        input_row.addWidget(set_btn)
        pv.addLayout(input_row)

        hist_row = QHBoxLayout()
        hist_row.setSpacing(int(base * 0.3))
        hist_caption = self._hint_label("最近：")
        hist_row.addWidget(hist_caption)
        self._history_layout = QHBoxLayout()
        self._history_layout.setSpacing(int(base * 0.3))
        hist_row.addLayout(self._history_layout)
        hist_row.addStretch(1)
        pv.addLayout(hist_row)
        left_col.addWidget(panel)

        # ---- similar colors panel ----
        panel2 = self._make_panel()
        sv = QVBoxLayout(panel2)
        sv.setContentsMargins(pad, pad, pad, pad)
        sv.setSpacing(int(base * 0.35))
        shead = QHBoxLayout()
        shead.addWidget(self._section_label("最相近的色卡"))
        shead.addStretch(1)
        shead.addWidget(self._hint_label("CIEDE2000 色差 · 点击设为对比色"))
        sv.addLayout(shead)
        self._similar_layout = QVBoxLayout()
        self._similar_layout.setSpacing(int(base * 0.12))
        sv.addLayout(self._similar_layout)
        left_col.addWidget(panel2)
        left_col.addStretch(1)

        # ---- compare panel ----
        panel3 = self._make_panel()
        cv = QVBoxLayout(panel3)
        cv.setContentsMargins(pad, pad, pad, pad)
        cv.setSpacing(int(base * 0.45))
        chead = QHBoxLayout()
        chead.addWidget(self._section_label("色块比对"))
        chead.addStretch(1)
        chead.addWidget(self._hint_label("浮窗可贴在照片或实物旁比对"))
        cv.addLayout(chead)

        cmp_row = QHBoxLayout()
        cmp_row.setSpacing(int(base * 0.45))
        self._cmp_target = ColorSwatch(self._current_rgb, rgb_to_hex(self._current_rgb), font_pt=12)
        self._cmp_ref = ColorSwatch((128, 128, 128), "—", font_pt=12)
        for sw in (self._cmp_target, self._cmp_ref):
            sw.setMinimumHeight(int(base * 3.4))
            sw.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            cmp_row.addWidget(sw, 1)
        cv.addLayout(cmp_row)

        cap_row = QHBoxLayout()
        cap_row.setSpacing(int(base * 0.45))
        self._cmp_target_caption = QLabel("当前色")
        self._cmp_ref_caption = QLabel("对照色")
        for lbl in (self._cmp_target_caption, self._cmp_ref_caption):
            lbl.setFont(theme.ui_font(9))
            lbl.setStyleSheet(f"color: {theme.MUTED};")
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            cap_row.addWidget(lbl, 1)
        cv.addLayout(cap_row)

        cmp_btns = QHBoxLayout()
        cmp_btns.setSpacing(int(base * 0.35))
        self._show_compare_btn = QPushButton("显示比对浮窗")
        self._show_compare_btn.setObjectName("toggle")
        self._show_compare_btn.setCheckable(True)
        self._show_compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._show_compare_btn.toggled.connect(self.set_compare_visible)
        self._through_btn = QPushButton("鼠标穿透")
        self._through_btn.setObjectName("toggle")
        self._through_btn.setCheckable(True)
        self._through_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._through_btn.setToolTip("开启后色块不再挡鼠标，可在主窗口或托盘菜单关闭穿透")
        self._through_btn.toggled.connect(self._on_through_button_toggled)
        cmp_btns.addWidget(self._show_compare_btn)
        cmp_btns.addWidget(self._through_btn)
        cmp_btns.addStretch(1)
        cv.addLayout(cmp_btns)
        right_col.addWidget(panel3)

        # ---- stack paths panel ----
        panel4 = self._make_panel()
        mv = QVBoxLayout(panel4)
        mv.setContentsMargins(pad, pad, pad, pad)
        mv.setSpacing(int(base * 0.4))
        mhead = QHBoxLayout()
        mhead.addWidget(self._section_label("叠色路径建议"))
        mhead.addStretch(1)
        mhead.addWidget(self._hint_label("蜡质彩铅近似模型 · 从白纸起叠"))
        mv.addLayout(mhead)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(int(base * 0.35))
        ctrl.addWidget(self._hint_label("每步自动选择 轻 / 中 / 重 压力"))
        ctrl.addStretch(1)
        ctrl.addWidget(self._hint_label("最多层数"))
        self._layers_spin = QSpinBox()
        self._layers_spin.setRange(2, 4)
        self._layers_spin.setValue(self._max_layers)
        self._layers_spin.setFont(theme.mono_font(10))
        self._layers_spin.valueChanged.connect(self._on_layers_changed)
        ctrl.addWidget(self._layers_spin)
        mv.addLayout(ctrl)

        self._stack_layout = QVBoxLayout()
        self._stack_layout.setSpacing(int(base * 0.4))
        mv.addLayout(self._stack_layout)
        mv.addWidget(self._hint_label("白 / 浅色负责提亮并降低纯度；棕色或同色系深色垫底可压暗。实际颜色受纸张与笔触影响，建议先在纸片上试叠校准。"))
        right_col.addWidget(panel4)
        right_col.addStretch(1)

        footer = QHBoxLayout()
        footer.setSpacing(int(base * 0.5))
        self._status = QLabel("就绪")
        self._status.setObjectName("hint")
        self._status.setFont(theme.ui_font(9))
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self._status, 1)
        credit = self._hint_label("色卡数据：Prismacolor 官网 sRGB 值")
        credit.setFont(theme.ui_font(8))
        footer.addWidget(credit)
        root.addLayout(footer)

    def _make_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        return panel

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("sectionTitle")
        lbl.setFont(theme.ui_font(11, bold=True))
        return lbl

    def _hint_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("hint")
        lbl.setFont(theme.ui_font(9))
        return lbl

    # ------------------------------------------------------------------ state
    def _set_current(self, rgb, add_history: bool = True) -> None:
        rgb = tuple(max(0, min(255, int(round(float(c))))) for c in rgb)
        self._current_rgb = rgb
        hexv = rgb_to_hex(rgb)
        self._big_swatch.set_color(rgb, hexv)
        self._cmp_target.set_color(rgb, hexv)
        self._rgb_label.setText("RGB  {}  {}  {}".format(*rgb))
        self._compare.set_target(rgb, hexv)
        if add_history:
            self._push_history(rgb)
        nearest = find_nearest(rgb, count=1)[0][0]
        self._ref_card = None
        self._set_reference(nearest)
        self._rebuild_similar()
        self._refresh_stacks()

    def _set_reference(self, card: PencilColor) -> None:
        self._ref_card = card
        self._cmp_ref.set_color(card.rgb, card.hex)
        self._cmp_ref_caption.setText(f"{card.code} · {card.name}")
        self._compare.set_reference(card.rgb, f"{card.code} {card.name}")
        for row in self._similar_rows:
            row.set_selected(row.card.code == card.code)

    def _push_history(self, rgb) -> None:
        self._history = [rgb] + [c for c in self._history if c != rgb]
        self._history = self._history[:10]
        self._rebuild_history()

    @staticmethod
    def _clear_widgets(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _rebuild_history(self) -> None:
        self._clear_widgets(self._history_layout)
        fm = self.fontMetrics().height()
        side = int(fm * 1.95)
        if not self._history:
            lbl = self._hint_label("暂无（取色后会显示在这里）")
            lbl.setFont(theme.ui_font(8))
            self._history_layout.addWidget(lbl)
            return
        for rgb in self._history:
            chip = ColorSwatch(rgb, "", font_pt=8, clickable=True)
            chip.setFixedSize(side, side)
            chip.setToolTip(f"{rgb_to_hex(rgb)} · 点击重新设为当前色")
            chip.clicked.connect(lambda r=rgb: self._set_current(r))
            self._history_layout.addWidget(chip)

    def _rebuild_similar(self) -> None:
        self._clear_widgets(self._similar_layout)
        self._similar_rows = []
        for card, de in find_nearest(self._current_rgb, count=8):
            row = SimilarRow(card, de, on_click=self._on_similar_clicked)
            row.set_selected(self._ref_card is not None and card.code == self._ref_card.code)
            self._similar_layout.addWidget(row)
            self._similar_rows.append(row)

    def _on_similar_clicked(self, card: PencilColor) -> None:
        self._set_reference(card)
        self._status_msg(f"对比色：{card.code} {card.name}  {card.hex}")

    def _refresh_stacks(self) -> None:
        self._clear_widgets(self._stack_layout)
        results = search_stacks(
            self._current_rgb,
            max_layers=self._max_layers,
            min_layers=2,
            top_n=5,
        )
        self._stack_results = results
        exact_card, exact_de = find_nearest(self._current_rgb, count=1)[0]
        if exact_de <= 1.2:
            banner = QLabel(
                f"这个颜色本身就有现成的笔：{exact_card.code} {exact_card.name}（ΔE {exact_de:.2f}），单支即可；下面是叠色替代方案："
            )
            banner.setFont(theme.ui_font(9))
            banner.setWordWrap(True)
            banner.setStyleSheet(f"color: {theme.ACCENT};")
            self._stack_layout.addWidget(banner)
        if not results:
            self._stack_layout.addWidget(self._hint_label("没有找到合适的叠色路径。"))
            return
        for sug in results:
            row = PathRow(sug, self._current_rgb, on_click=self._copy_path)
            self._stack_layout.addWidget(row)

    def _on_layers_changed(self, value: int) -> None:
        self._max_layers = int(value)
        self._debounce.start()

    def _apply_hex_input(self) -> None:
        rgb = parse_hex(self._hex_input.text())
        if rgb is None:
            self._status_msg("HEX 格式不正确，请输入类似 #C58BC0 或 C58BC0 的 6 位色值")
            return
        self._set_current(rgb)
        self._status_msg(f"已设定当前色 {rgb_to_hex(rgb)}")

    def _copy_path(self, suggestion) -> None:
        text = " → ".join(f"{s.card.code} {s.card.name}({s.pressure_name})" for s in suggestion.steps)
        self._copy(text)
        self._status_msg(f"已复制叠色路径（ΔE {suggestion.delta_e:.1f}）：{text}")

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self._status_msg(f"已复制：{text}")

    def _status_msg(self, text: str) -> None:
        self._status.setText(text)

    # ------------------------------------------------------------------ picking
    def start_pick(self) -> None:
        if self._closing or self._picker.active:
            return
        self._pick_restore_compare = self._compare.isVisible()
        if self._pick_restore_compare:
            self.set_compare_visible(False)
        self.hide()
        QTimer.singleShot(150, self._begin_capture)

    def _begin_capture(self) -> None:
        if self._closing:
            return
        self._picker.start()

    def _on_picked(self, rgb) -> None:
        self._set_current(rgb)
        self._status_msg(f"已吸取 {rgb_to_hex(rgb)}  RGB {rgb[0]}, {rgb[1]}, {rgb[2]}")

    def _on_pick_finished(self, ok: bool) -> None:
        if self._closing:
            return
        if not ok:
            self._status_msg("已取消取色")
        self.show()
        self.raise_()
        self.activateWindow()
        if getattr(self, "_pick_restore_compare", False):
            self._pick_restore_compare = False
            self.set_compare_visible(True)

    # ------------------------------------------------------------------ compare window
    def _ensure_compare_ready(self) -> None:
        if self._compare_ready:
            return
        geom = self._settings.value("compare/geometry")
        if geom:
            self._compare.restore_geometry(geom)
        else:
            self._compare.place_default()
        self._compare_ready = True

    def set_compare_visible(self, show: bool) -> None:
        if show:
            self._ensure_compare_ready()
            self._compare.set_target(self._current_rgb, rgb_to_hex(self._current_rgb))
            if self._ref_card is not None:
                self._compare.set_reference(self._ref_card.rgb, f"{self._ref_card.code} {self._ref_card.name}")
            self._compare.show()
            self._compare.raise_()
        else:
            self._compare.hide()
        self._sync_compare_buttons()

    def _sync_compare_buttons(self) -> None:
        visible = self._compare.isVisible()
        through = self._compare.click_through if self._compare_ready else False
        for btn, val in ((self._compare_btn, visible), (self._show_compare_btn, visible), (self._through_btn, through)):
            btn.blockSignals(True)
            btn.setChecked(val)
            btn.blockSignals(False)
        self._show_compare_btn.setText("隐藏比对浮窗" if visible else "显示比对浮窗")

    def _on_through_button_toggled(self, checked: bool) -> None:
        self._ensure_compare_ready()
        if checked and not self._compare.isVisible():
            self._compare.show()
            self._compare.raise_()
        self._compare.set_click_through(checked)
        self._sync_compare_buttons()
        if checked:
            self._status_msg("已开启鼠标穿透：色块不再挡鼠标，取消勾选「鼠标穿透」即可恢复拖动")
        else:
            self._status_msg("已关闭鼠标穿透，可拖动比对窗")

    def _on_compare_click_through(self, enabled: bool) -> None:
        self._sync_compare_buttons()
        self._status_msg("已开启鼠标穿透：色块不再挡鼠标，可在主窗口或托盘菜单关闭" if enabled else "已关闭鼠标穿透")

    # ------------------------------------------------------------------ tray / hotkey
    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(make_icon(), self)
        tray.setToolTip("彩铅配色助手 · Prismacolor 150")
        menu = QMenu()
        self._tray_pick_action = menu.addAction("吸管取色  Ctrl+Alt+C", self.start_pick)
        menu.addAction("显示主窗口", self._show_main)
        menu.addAction("显示/隐藏比对浮窗", self._tray_toggle_compare)
        menu.addSeparator()
        menu.addAction("退出", self.close)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_main()

    def _tray_toggle_compare(self) -> None:
        self.set_compare_visible(not self._compare.isVisible())

    def _show_main(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _register_hotkey(self) -> None:
        self._hotkey_tried = True
        if sys.platform != "win32":
            return
        ok = False
        mod_ctrl, mod_alt, mod_shift, no_repeat = 0x0002, 0x0001, 0x0004, 0x4000
        candidates = [
            ("Ctrl+Alt+C", mod_ctrl | mod_alt, ord("C")),
            ("Ctrl+Alt+Shift+C", mod_ctrl | mod_alt | mod_shift, ord("C")),
            ("Ctrl+Shift+Alt+P", mod_ctrl | mod_alt | mod_shift, ord("P")),
        ]
        try:
            hwnd = int(self.winId())
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.RegisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
            user32.RegisterHotKey.restype = ctypes.c_bool
            for label, mods, vk in candidates:
                if user32.RegisterHotKey(ctypes.c_void_p(hwnd), HOTKEY_ID, mods | no_repeat, vk):
                    ok = True
                    self._hotkey_text = label
                    break
        except Exception:
            ok = False
        self._hotkey_ok = ok
        if ok:
            self._hotkey_filter = _HotkeyFilter(HOTKEY_ID, self.start_pick)
            QApplication.instance().installNativeEventFilter(self._hotkey_filter)
            self._pick_btn.setText(f"吸管取色  {self._hotkey_text}")
            self._pick_btn.setToolTip(f"从屏幕任意位置吸取颜色（全局热键 {self._hotkey_text}，也可点托盘图标）")
            if self._tray_pick_action is not None:
                self._tray_pick_action.setText(f"吸管取色  {self._hotkey_text}")
            if self._hotkey_text != "Ctrl+Alt+C":
                self._status_msg(f"Ctrl+Alt+C 已被占用，吸管热键已改用 {self._hotkey_text}")
        else:
            self._pick_btn.setText("吸管取色")
            self._pick_btn.setToolTip("全局热键注册失败（组合键可能被占用），可点击按钮或托盘图标取色")
            self._status_msg("全局热键注册失败（组合键可能被其他程序占用），可用按钮或托盘取色")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self, "_hotkey_tried", False):
            QTimer.singleShot(0, self._register_hotkey)

    # ------------------------------------------------------------------ settings
    def _default_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        base = max(14, self.fontMetrics().height())
        w = min(max(int(avail.width() * 0.78), base * 44), avail.width())
        h = min(max(int(avail.height() * 0.88), base * 30), avail.height())
        self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)

    def _restore_settings(self) -> None:
        s = self._settings
        geom = s.value("main/geometry")
        restored = False
        if geom and self.restoreGeometry(geom):
            my = self.geometry()
            for screen in QGuiApplication.screens():
                inter = screen.availableGeometry().intersected(my)
                if not inter.isEmpty() and inter.width() >= my.width() * 0.4 and inter.height() >= my.height() * 0.4:
                    restored = True
                    break
        if not restored:
            self._default_geometry()

        try:
            layers_v = int(s.value("mix/layers", 3))
        except (TypeError, ValueError):
            layers_v = 3
        self._layers_spin.setValue(max(2, min(4, layers_v)))

        self._history = []
        raw_hist = s.value("history", [])
        if isinstance(raw_hist, str):
            raw_hist = [raw_hist]
        for item in raw_hist or []:
            rgb = parse_hex(str(item))
            if rgb:
                self._history.append(rgb)
        self._history = self._history[:10]
        self._rebuild_history()

        saved_rgb = parse_hex(str(s.value("current/hex", "")))
        if saved_rgb:
            self._current_rgb = saved_rgb

        if str(s.value("compare/visible", "false")).lower() == "true":
            QTimer.singleShot(0, self._restore_compare)

    def _restore_compare(self) -> None:
        self.set_compare_visible(True)
        if str(self._settings.value("compare/click_through", "false")).lower() == "true":
            self._through_btn.setChecked(True)

    def closeEvent(self, event) -> None:
        self._closing = True
        s = self._settings
        s.setValue("main/geometry", self.saveGeometry())
        s.setValue("mix/layers", self._layers_spin.value())
        s.setValue("history", [rgb_to_hex(c) for c in self._history])
        s.setValue("current/hex", rgb_to_hex(self._current_rgb))
        if self._compare_ready:
            s.setValue("compare/geometry", self._compare.saveGeometry())
            s.setValue("compare/visible", self._compare.isVisible())
            s.setValue("compare/click_through", self._compare.click_through)
        s.sync()

        if self._hotkey_filter is not None:
            try:
                QApplication.instance().removeNativeEventFilter(self._hotkey_filter)
            except Exception:
                pass
            self._hotkey_filter = None
        if self._hotkey_ok and sys.platform == "win32":
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.UnregisterHotKey(ctypes.c_void_p(int(self.winId())), HOTKEY_ID)
            except Exception:
                pass
            self._hotkey_ok = False

        if self._picker.active:
            self._picker.cancel()
        self._compare.close()
        if self._tray is not None:
            self._tray.hide()
        event.accept()
        QApplication.instance().quit()
