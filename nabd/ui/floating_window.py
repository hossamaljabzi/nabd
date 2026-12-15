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

    def apply_settings(self) -> None:
        shape = self.settings.floating_shape
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if self.settings.language == "ar" else Qt.LayoutDirection.LeftToRight
        )
        if shape == FloatingShape.CIRCLE.value:
            self.setFixedSize(160, 160)
            self._indicator.setVisible(False)
            self._text_box.setVisible(False)
            self._btn_toggle.setVisible(True)
            self._root_layout.setContentsMargins(46, 108, 46, 18)
            self._btn_toggle.setFixedHeight(28)
        elif shape == FloatingShape.COMPACT.value:
            self.setFixedSize(186, 66)
            self._indicator.setVisible(True)
            self._indicator.setFixedSize(6, 26)
            self._text_box.setVisible(True)
            self._phase_lbl.setVisible(False)
            self._btn_toggle.setVisible(True)
            self._btn_toggle.setFixedHeight(32)
            self._root_layout.setContentsMargins(12, 10, 12, 10)
            self._root_layout.setSpacing(10)
        else:  # BAR (matches nabd-desktop-concept.html)
            self.setFixedSize(268, 86)
            self._indicator.setVisible(True)
            self._indicator.setFixedSize(7, 33)
            self._text_box.setVisible(True)
            self._phase_lbl.setVisible(True)
            self._btn_toggle.setVisible(True)
            self._btn_toggle.setFixedHeight(36)
            self._root_layout.setContentsMargins(16, 12, 16, 12)
            self._root_layout.setSpacing(14)

        self._apply_window_flags()
        self._refresh_widget_styles()
        self.ensure_on_screen()
        self.update()

    def _refresh_widget_styles(self) -> None:
        is_break = self._snap is not None and self._snap.phase != Phase.FOCUS
        accent = self._palette.green if is_break else self._palette.accent
        self._indicator.setStyleSheet(f"background-color: {accent}; border-radius: 3px;")

        time_px = 26 if self.settings.floating_shape == FloatingShape.COMPACT.value else 30
        self._time_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: {time_px}px; "
            f"font-weight: 500; color: {self._palette.ink}; background: transparent;"
        )
        self._phase_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: 11px; "
            f"color: {self._palette.sub}; background: transparent;"
        )
        self._btn_toggle.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {self._palette.soft};
                color: {self._palette.ink};
                border: none;
                border-radius: 9px;
                padding: 4px 11px;
                font-family: 'Segoe UI', Tahoma, sans-serif;
                font-size: 12px;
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
            rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
            p.setBrush(bg)
            p.setPen(QPen(border, 1.2))
            p.drawEllipse(rect)

            # Progress ring around circle
            ring_rect = QRectF(10, 10, self.width() - 20, self.height() - 20)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self._palette.soft), 3.5))
            p.drawEllipse(ring_rect)

            if self._snap and self._snap.progress_ratio > 0.001:
                prog_pen = QPen(accent, 3.5)
                prog_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(prog_pen)
                p.drawArc(ring_rect, 90 * 16, -int(round(360 * 16 * self._snap.progress_ratio)))

            # Crisp digits & phase label
            p.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
            p.setPen(QColor(self._palette.ink))
            time_str = self._snap.formatted_time if self._snap else "25:00"
            p.drawText(QRectF(16, 40, self.width() - 32, 38), Qt.AlignmentFlag.AlignCenter, time_str)

            p.setFont(QFont("Segoe UI", 8))
            p.setPen(QColor(self._palette.sub))
            p.drawText(QRectF(18, 78, self.width() - 36, 20), Qt.AlignmentFlag.AlignCenter, self._phase_lbl.text())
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
