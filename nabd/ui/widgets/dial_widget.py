"""256x256 Nabd Dial widget: glowing orb, progress ring, orbital light core, and celebration pulse."""
from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from nabd.ui.theme import ThemePalette


class NabdDialWidget(QWidget):
    """Exact visual match of .np-dial + orbital light core ('نواة ضوء') that grows with completions."""

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._progress = 0.0          # 0.0 -> 1.0 elapsed
        self._time_text = "25:00"
        self._status_text = "على إيقاعك"
        self._is_break = False
        self._completed_today = 0
        self._motion_level = "calm"   # off | calm | lively
        self._motion_enabled = True

        # Breathing orb phase (0..2pi)
        self._breath_phase = 0.0
        self._breath_timer = QTimer(self)
        self._breath_timer.setInterval(45)
        self._breath_timer.timeout.connect(self._on_breath_tick)

        # Celebration expansion (0.0 -> 1.0)
        self._celebration = 0.0
        self._celebrate_anim = QPropertyAnimation(self, b"celebration", self)
        self._celebrate_anim.setDuration(750)
        self._celebrate_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.setFixedSize(256, 256)
        self._update_animation_state()

    def _get_celebration(self) -> float:
        return self._celebration

    def _set_celebration(self, val: float) -> None:
        self._celebration = val
        self.update()

    celebration = Property(float, _get_celebration, _set_celebration)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_motion(self, enabled: bool, level: str) -> None:
        self._motion_enabled = enabled
        self._motion_level = level
        self._update_animation_state()
        self.update()

    def _update_animation_state(self) -> None:
        should_animate = self.isVisible() and self._motion_enabled and self._motion_level != "off"
        if should_animate and not self._breath_timer.isActive():
            self._breath_timer.start()
        elif not should_animate and self._breath_timer.isActive():
            self._breath_timer.stop()
            self._breath_phase = 0.0

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._update_animation_state()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        # Stop animation on hidden surfaces (per spec)
        self._breath_timer.stop()

    def _on_breath_tick(self) -> None:
        speed = 0.08 if self._motion_level == "lively" else 0.055
        self._breath_phase = (self._breath_phase + speed) % (2.0 * math.pi)
        self.update()

    def trigger_celebration(self, enabled: bool = True) -> None:
        if not enabled or not self._motion_enabled or self._motion_level == "off":
            return
        self._celebrate_anim.stop()
        self._celebrate_anim.setStartValue(0.01)
        self._celebrate_anim.setEndValue(1.0)
        self._celebrate_anim.finished.connect(self._reset_celebration)
        self._celebrate_anim.start()

    def _reset_celebration(self) -> None:
        self._celebration = 0.0
        self.update()

    def update_state(
        self,
        time_text: str,
        status_text: str,
        progress: float,
        is_break: bool,
        completed_today: int,
    ) -> None:
        self._time_text = time_text
        self._status_text = status_text
        self._progress = max(0.0, min(1.0, progress))
        self._is_break = is_break
        self._completed_today = max(0, completed_today)
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0

        accent = QColor(self._palette.green if self._is_break else self._palette.accent)
        surface = QColor(self._palette.surface)
        soft = QColor(self._palette.soft)

        # 1. Celebration light wave (only during completion pulse)
        if 0.0 < self._celebration < 1.0:
            wave_r = 95.0 + self._celebration * 30.0
            wave_color = QColor(accent)
            wave_color.setAlpha(int((1.0 - self._celebration) * 90))
            p.setPen(QPen(wave_color, 3.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), wave_r, wave_r)

        # 2. Inner Orb (.np-orb, inset 29px -> radius ~99px)
        orb_inset = 29.0
        orb_rect = QRectF(orb_inset, orb_inset, w - orb_inset * 2, h - orb_inset * 2)
        breath = (math.sin(self._breath_phase) + 1.0) * 0.5  # 0..1

        # Radial gradient centered at 35%, 30% matching concept CSS
        grad_center = QPointF(
            orb_rect.left() + orb_rect.width() * 0.35,
            orb_rect.top() + orb_rect.height() * 0.30,
        )
        grad = QRadialGradient(grad_center, orb_rect.width() * 0.65)
        mix_ratio = 0.25 + (0.08 * breath if self._motion_enabled and self._motion_level != "off" else 0.0)
        c_top = QColor(
            int(accent.red() * mix_ratio + surface.red() * (1 - mix_ratio)),
            int(accent.green() * mix_ratio + surface.green() * (1 - mix_ratio)),
            int(accent.blue() * mix_ratio + surface.blue() * (1 - mix_ratio)),
        )
        grad.setColorAt(0.0, c_top)
        grad.setColorAt(0.68, surface)
        grad.setColorAt(1.0, surface)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(orb_rect)

        # Subtle inner glow rim
        rim = QColor(accent)
        rim.setAlpha(int(26 + 20 * breath))
        p.setPen(QPen(rim, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(orb_rect.adjusted(1, 1, -1, -1))

        # 3. "نواة ضوء" (Light Core): orbital dots growing with completed sessions today (up to 12)
        orb_dots = min(12, self._completed_today)
        if orb_dots > 0:
            orbit_r = 107.0
            for i in range(orb_dots):
                angle = -math.pi / 2.0 + (2.0 * math.pi * i / max(4, orb_dots))
                dx = cx + orbit_r * math.cos(angle)
                dy = cy + orbit_r * math.sin(angle)
                dot_c = QColor(accent)
                dot_c.setAlpha(185)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot_c)
                p.drawEllipse(QPointF(dx, dy), 3.0, 3.0)

        # 4. Track & Progress Ring (r = 117 in 256x256 -> inset 11px, stroke 4px)
        ring_rect = QRectF(11.0, 11.0, w - 22.0, h - 22.0)
        track_pen = QPen(soft, 4.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(ring_rect)

        if self._progress > 0.001:
            prog_pen = QPen(accent, 4.0)
            prog_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(prog_pen)
            start_angle = 90 * 16
            span_angle = -int(round(360 * 16 * self._progress))
            p.drawArc(ring_rect, start_angle, span_angle)

        # 5. Center Time (55px / ~41pt tabular-nums LTR) + Status (12px)
        time_font = QFont("Segoe UI", 40)
        time_font.setWeight(QFont.Weight.Normal)
        time_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1.5)
        p.setFont(time_font)
        p.setPen(QColor(self._palette.ink))
        time_rect = QRectF(20, cy - 42, w - 40, 62)
        p.drawText(time_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, self._time_text)

        status_font = QFont("Segoe UI", 9)
        p.setFont(status_font)
        p.setPen(QColor(self._palette.sub))
        status_rect = QRectF(28, cy + 22, w - 56, 22)
        p.drawText(status_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, self._status_text)

        p.end()
