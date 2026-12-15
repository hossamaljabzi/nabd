"""Independent always-on-top floating counter window (Bar, Circle, Compact) with true background transparency."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from nabd.core.i18n import tr
from nabd.core.models import AppSettings, FloatingShape, Phase, TimerStatus
from nabd.core.timer_engine import TimerSnapshot
from nabd.services.desktop import (
    clamp_to_visible_screens,
    screen_layout_key,
    set_window_click_through,
    set_window_no_activate,
    snap_to_screen_edges,
)
from nabd.ui.theme import ThemePalette


class FloatingCounterWindow(QWidget):
    """Independent floating timer above work windows; shares single TimerEngine state."""

    def __init__(
        self,
        settings: AppSettings,
        palette: ThemePalette,
        on_toggle: Callable[[], None],
        on_skip: Callable[[], None],
        on_show_main: Callable[[], None],
        on_hide_self: Callable[[], None],
        on_toggle_lock: Callable[[], None],
        on_position_saved: Callable[[str, int, int], None],
        on_scale_changed: Optional[Callable[[int], None]] = None,
    ) -> None:
        super().__init__(None)
        self.settings = settings
        self._palette = palette
        self._on_toggle = on_toggle
        self._on_skip = on_skip
        self._on_show_main = on_show_main
        self._on_hide_self = on_hide_self
        self._on_toggle_lock = on_toggle_lock
        self._on_position_saved = on_position_saved
        self._on_scale_changed = on_scale_changed

        self._snap: Optional[TimerSnapshot] = None
        self._hovered = False
        self._drag_offset: Optional[QPoint] = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._apply_window_flags()

        # Widgets for Bar & Compact layouts
        self._root_layout = QHBoxLayout(self)
        self._root_layout.setContentsMargins(16, 12, 16, 12)
        self._root_layout.setSpacing(14)

        self._indicator = QWidget(self)
        self._indicator.setFixedSize(7, 33)
        self._root_layout.addWidget(self._indicator)

        self._text_box = QWidget(self)
        t_lay = QVBoxLayout(self._text_box)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(1)
        self._time_lbl = QLabel("25:00", self._text_box)
        self._time_lbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._phase_lbl = QLabel("", self._text_box)
        self._phase_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t_lay.addWidget(self._time_lbl)
        t_lay.addWidget(self._phase_lbl)
        self._root_layout.addWidget(self._text_box)

        self._btn_toggle = QPushButton("", self)
        self._btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle.clicked.connect(self._on_toggle)
        self._root_layout.addWidget(self._btn_toggle)

        self.apply_settings()
        self.restore_position()

    def _apply_window_flags(self) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if self.settings.floating_always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        was_visible = self.isVisible()
        self.setWindowFlags(flags)
        set_window_no_activate(self)
        set_window_click_through(self, self.settings.floating_click_through)
        if was_visible:
            self.show()

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh_widget_styles()
        self.update()

    def _scale(self) -> float:
        return max(0.65, min(1.60, self.settings.floating_scale / 100.0))

    def apply_settings(self) -> None:
        shape = self.settings.floating_shape
        sc = self._scale()
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if self.settings.language == "ar" else Qt.LayoutDirection.LeftToRight
        )
        if shape == FloatingShape.CIRCLE.value:
            side = int(round(160 * sc))
            self.setFixedSize(side, side)
            self._indicator.setVisible(False)
            self._text_box.setVisible(False)
            self._btn_toggle.setVisible(True)
            side_pad = int(round(side * 0.27))
            top_pad = int(round(side * 0.67))
            bot_pad = int(round(side * 0.11))
            self._root_layout.setContentsMargins(side_pad, top_pad, side_pad, bot_pad)
            self._btn_toggle.setFixedHeight(max(22, int(round(28 * sc))))
        elif shape == FloatingShape.COMPACT.value:
            w, h = int(round(186 * sc)), int(round(66 * sc))
            self.setFixedSize(w, h)
            self._indicator.setVisible(True)
            self._indicator.setFixedSize(max(4, int(round(6 * sc))), max(18, int(round(26 * sc))))
            self._text_box.setVisible(True)
            self._phase_lbl.setVisible(False)
            self._btn_toggle.setVisible(True)
            self._btn_toggle.setFixedHeight(max(24, int(round(32 * sc))))
            pad_x, pad_y = int(round(12 * sc)), int(round(10 * sc))
            self._root_layout.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
            self._root_layout.setSpacing(max(6, int(round(10 * sc))))
        else:  # BAR (matches nabd-desktop-concept.html)
            w, h = int(round(268 * sc)), int(round(86 * sc))
            self.setFixedSize(w, h)
            self._indicator.setVisible(True)
            self._indicator.setFixedSize(max(5, int(round(7 * sc))), max(22, int(round(33 * sc))))
            self._text_box.setVisible(True)
            self._phase_lbl.setVisible(True)
            self._btn_toggle.setVisible(True)
            self._btn_toggle.setFixedHeight(max(26, int(round(36 * sc))))
            pad_x, pad_y = int(round(16 * sc)), int(round(12 * sc))
            self._root_layout.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
            self._root_layout.setSpacing(max(8, int(round(14 * sc))))

        self._apply_window_flags()
        self._refresh_widget_styles()
        self.ensure_on_screen()
        self.update()

    def _refresh_widget_styles(self) -> None:
        sc = self._scale()
        is_break = self._snap is not None and self._snap.phase != Phase.FOCUS
        accent = self._palette.green if is_break else self._palette.accent
        self._indicator.setStyleSheet(f"background-color: {accent}; border-radius: 3px;")

        base_px = 26 if self.settings.floating_shape == FloatingShape.COMPACT.value else 30
        time_px = max(16, int(round(base_px * sc)))
        phase_px = max(9, int(round(11 * sc)))
        btn_px = max(10, int(round(12 * sc)))
        self._time_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: {time_px}px; "
            f"font-weight: 500; color: {self._palette.ink}; background: transparent;"
        )
        self._phase_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: {phase_px}px; "
            f"color: {self._palette.sub}; background: transparent;"
        )
        self._btn_toggle.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {self._palette.soft};
                color: {self._palette.ink};
                border: none;
                border-radius: 9px;
                padding: 3px 9px;
                font-family: 'Segoe UI', Tahoma, sans-serif;
                font-size: {btn_px}px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {accent};
                color: {self._palette.green_on if is_break else self._palette.on_accent};
            }}
            """
        )

    def update_state(self, snap: TimerSnapshot) -> None:
        self._snap = snap
        lang = self.settings.language
        self._time_lbl.setText(snap.formatted_time)
        phase_key = (
            "phase_focus"
            if snap.phase == Phase.FOCUS
            else ("phase_long_break" if snap.phase == Phase.LONG_BREAK else "phase_short_break")
        )
        self._phase_lbl.setText(tr(lang, phase_key))
        self._btn_toggle.setText(
            tr(lang, "float_pause") if snap.status == TimerStatus.RUNNING else tr(lang, "float_start")
        )
        self._refresh_widget_styles()
        self.update()

    def restore_position(self) -> None:
        key = screen_layout_key()
        saved = self.settings.floating_positions.get(key)
        if saved and len(saved) == 2:
            pos = QPoint(int(saved[0]), int(saved[1]))
            pos = clamp_to_visible_screens(pos, self.width(), self.height())
            self.move(pos)
            return
        # Default position: bottom-left (safe away from Windows tray/notifications)
        self.recenter_default()

    def recenter_default(self) -> None:
        pos = clamp_to_visible_screens(QPoint(28, 28), self.width(), self.height())
        self.move(pos)
        self._on_position_saved(screen_layout_key(), pos.x(), pos.y())

    def ensure_on_screen(self) -> None:
        clamped = clamp_to_visible_screens(self.pos(), self.width(), self.height())
        if clamped != self.pos():
            self.move(clamped)

    def _effective_bg_alpha(self) -> int:
        if not self.settings.floating_transparent:
            return 255
        if self._hovered and self.settings.floating_hover_opaque:
            return 255
        return max(51, min(255, int(round(self.settings.floating_opacity * 2.55))))

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        bg = QColor(self._palette.surface)
        bg.setAlpha(self._effective_bg_alpha())
        border = QColor(self._palette.line)
        border.setAlpha(max(130, self._effective_bg_alpha()))

        is_break = self._snap is not None and self._snap.phase != Phase.FOCUS
        accent = QColor(self._palette.green if is_break else self._palette.accent)

        if self.settings.floating_shape == FloatingShape.CIRCLE.value:
            sc = self._scale()
            w, h = self.width(), self.height()
            rect = QRectF(4, 4, w - 8, h - 8)
            p.setBrush(bg)
            p.setPen(QPen(border, 1.2))
            p.drawEllipse(rect)

            # Progress ring around circle
            inset = max(7.0, 10.0 * sc)
            ring_rect = QRectF(inset, inset, w - inset * 2, h - inset * 2)
            ring_w = max(2.5, 3.5 * sc)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self._palette.soft), ring_w))
            p.drawEllipse(ring_rect)

            if self._snap and self._snap.progress_ratio > 0.001:
                prog_pen = QPen(accent, ring_w)
                prog_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(prog_pen)
                p.drawArc(ring_rect, 90 * 16, -int(round(360 * 16 * self._snap.progress_ratio)))

            # Crisp scaled digits & phase label
            time_pt = max(13, int(round(22 * sc)))
            p.setFont(QFont("Segoe UI", time_pt, QFont.Weight.DemiBold))
            p.setPen(QColor(self._palette.ink))
            time_str = self._snap.formatted_time if self._snap else "25:00"
            p.drawText(QRectF(w * 0.1, h * 0.24, w * 0.8, h * 0.25), Qt.AlignmentFlag.AlignCenter, time_str)

            phase_pt = max(7, int(round(8 * sc)))
            p.setFont(QFont("Segoe UI", phase_pt))
            p.setPen(QColor(self._palette.sub))
            p.drawText(QRectF(w * 0.1, h * 0.48, w * 0.8, h * 0.14), Qt.AlignmentFlag.AlignCenter, self._phase_lbl.text())
        else:
            rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
            p.setBrush(bg)
            p.setPen(QPen(border, 1.2))
            p.drawRoundedRect(rect, 16, 16)
        p.end()

    # --- Mouse drag, hover, double-click, context menu ---
    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and not self.settings.floating_locked:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and not self.settings.floating_locked:
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(target)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None:
            self._drag_offset = None
            pos = self.pos()
            if self.settings.floating_snap_edges:
                pos = snap_to_screen_edges(pos, self.width(), self.height())
            pos = clamp_to_visible_screens(pos, self.width(), self.height())
            self.move(pos)
            self._on_position_saved(screen_layout_key(), pos.x(), pos.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, _event) -> None:  # type: ignore[override]
        self._on_show_main()

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        """Allow quick resizing of the floating counter/circle with Ctrl + Mouse Wheel."""
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = 10 if event.angleDelta().y() > 0 else -10
            new_scale = max(65, min(160, self.settings.floating_scale + delta))
            if new_scale != self.settings.floating_scale:
                self.settings.floating_scale = new_scale
                self.apply_settings()
                if self._on_scale_changed:
                    self._on_scale_changed(new_scale)
            event.accept()
            return
        super().wheelEvent(event)

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        lang = self.settings.language
        menu = QMenu(self)
        act_toggle = QAction(self._btn_toggle.text(), menu)
        act_toggle.triggered.connect(self._on_toggle)
        menu.addAction(act_toggle)

        act_skip = QAction(tr(lang, "btn_skip"), menu)
        act_skip.triggered.connect(self._on_skip)
        menu.addAction(act_skip)

        menu.addSeparator()

        act_bigger = QAction(tr(lang, "ctx_size_up"), menu)
        act_bigger.triggered.connect(lambda: self._step_scale(15))
        menu.addAction(act_bigger)

        act_smaller = QAction(tr(lang, "ctx_size_down"), menu)
        act_smaller.triggered.connect(lambda: self._step_scale(-15))
        menu.addAction(act_smaller)

        menu.addSeparator()

        act_main = QAction(tr(lang, "tray_show_main"), menu)
        act_main.triggered.connect(self._on_show_main)
        menu.addAction(act_main)

        act_lock = QAction(
            tr(lang, "ctx_unlock") if self.settings.floating_locked else tr(lang, "ctx_lock"),
            menu,
        )
        act_lock.triggered.connect(self._on_toggle_lock)
        menu.addAction(act_lock)

        act_hide = QAction(tr(lang, "ctx_hide"), menu)
        act_hide.triggered.connect(self._on_hide_self)
        menu.addAction(act_hide)

        menu.exec(event.globalPos())

    def _step_scale(self, delta: int) -> None:
        new_scale = max(65, min(160, self.settings.floating_scale + delta))
        if new_scale != self.settings.floating_scale:
            self.settings.floating_scale = new_scale
            self.apply_settings()
            if self._on_scale_changed:
                self._on_scale_changed(new_scale)
