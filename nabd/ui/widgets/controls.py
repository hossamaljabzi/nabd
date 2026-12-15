"""Custom styled controls: animated toggle switch and diagonal-hatch floating preview stage."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nabd.ui.theme import ThemePalette


class ToggleSwitch(QCheckBox):
    """Smooth pill toggle switch matching the calm Nabd aesthetic."""

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)
        self.toggled.connect(self._animate)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = value
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # type: ignore[override]
        super().setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self.update()

    def hitButton(self, pos) -> bool:  # type: ignore[override]
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0

        track_color = QColor(self._palette.accent if self.isChecked() else self._palette.line)
        if not self.isEnabled():
            track_color.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_color)
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)

        knob_d = h - 6
        x = 3 + (w - knob_d - 6) * self._offset
        knob_color = QColor(self._palette.on_accent if self.isChecked() else self._palette.surface)
        p.setBrush(knob_color)
        p.drawEllipse(QRectF(x, 3, knob_d, knob_d))
        p.end()


class FloatingPreviewStage(QWidget):
    """Renders the exact diagonal-hatched desktop preview stage and floating pill from the concept."""

    toggle_clicked = Signal()

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._visible_float = True
        self._transparent = False
        self._opacity = 86
        self._is_break = False
        self.setMinimumHeight(104)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._pill = _PreviewPill(palette, self)
        self._pill.btn_toggle.clicked.connect(self.toggle_clicked.emit)
        outer.addWidget(self._pill)

        self._hidden_label = QLabel(self)
        self._hidden_label.setObjectName("npCaption")
        self._hidden_label.setVisible(False)
        outer.addWidget(self._hidden_label)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._pill.set_palette(palette)
        self.update()

    def update_preview(
        self,
        time_text: str,
        phase_text: str,
        btn_text: str,
        hidden_text: str,
        visible: bool,
        transparent: bool,
        opacity: int,
        is_break: bool,
    ) -> None:
        self._visible_float = visible
        self._transparent = transparent
        self._opacity = opacity
        self._is_break = is_break
        self._pill.setVisible(visible)
        self._hidden_label.setVisible(not visible)
        self._hidden_label.setText(hidden_text)
        self._pill.update_content(time_text, phase_text, btn_text, transparent, opacity, is_break)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        p.setClipPath(path)

        p.fillRect(rect, QColor(self._palette.bg))
        pen = QPen(QColor(self._palette.soft), 1.0)
        p.setPen(pen)
        step = 13
        w, h = int(self.width()), int(self.height())
        for x in range(-h, w + h, step):
            p.drawLine(x, 0, x + h, h)
        p.end()


class _PreviewPill(QWidget):
    """The floating counter preview card inside the preview stage."""

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._transparent = False
        self._opacity = 86
        self._is_break = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(16)

        self._indicator = QWidget(self)
        self._indicator.setFixedSize(7, 33)
        layout.addWidget(self._indicator)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)

        self._time_lbl = QLabel("25:00", self)
        self._time_lbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._time_lbl.setStyleSheet("font-size: 28px; font-weight: 500; background: transparent;")
        text_col.addWidget(self._time_lbl)

        self._phase_lbl = QLabel("جلسة تركيز", self)
        self._phase_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._phase_lbl.setStyleSheet("font-size: 11px; background: transparent;")
        text_col.addWidget(self._phase_lbl)
        layout.addLayout(text_col)

        self.btn_toggle = QPushButton("ابدأ", self)
        self.btn_toggle.setObjectName("npSmall")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.btn_toggle)
        self._refresh_styles()

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(250, 74)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh_styles()
        self.update()

    def _refresh_styles(self) -> None:
        accent = self._palette.green if self._is_break else self._palette.accent
        self._indicator.setStyleSheet(f"background-color: {accent}; border-radius: 3px;")
        self._time_lbl.setStyleSheet(
            f"font-size: 28px; font-weight: 500; color: {self._palette.ink}; background: transparent;"
        )
        self._phase_lbl.setStyleSheet(
            f"font-size: 11px; color: {self._palette.sub}; background: transparent;"
        )

    def update_content(
        self,
        time_text: str,
        phase_text: str,
        btn_text: str,
        transparent: bool,
        opacity: int,
        is_break: bool,
    ) -> None:
        self._transparent = transparent
        self._opacity = opacity
        self._is_break = is_break
        self._time_lbl.setText(time_text)
        self._phase_lbl.setText(phase_text)
        self.btn_toggle.setText(btn_text)
        self._refresh_styles()
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor(self._palette.surface)
        alpha = int(round((self._opacity if self._transparent else 100) * 2.55))
        bg.setAlpha(max(51, min(255, alpha)))
        p.setBrush(bg)
        p.setPen(QPen(QColor(self._palette.line), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 16, 16)
        p.end()
