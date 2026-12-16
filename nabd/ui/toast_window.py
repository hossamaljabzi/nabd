"""Always-on-top Nabd desktop toast notification (works reliably on Windows 10/11 even when main window is closed to tray or Focus Assist blocks tray balloons)."""
from __future__ import annotations

import ctypes
import os
from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nabd.services import asset_path
from nabd.services.desktop import set_window_no_activate
from nabd.ui.theme import ThemePalette


class NabdToastWindow(QWidget):
    """Frameless, non-focus-stealing, always-on-top toast banner styled with Nabd's exact palette."""

    def __init__(
        self,
        palette: ThemePalette,
        language: str = "ar",
        on_clicked: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(None)
        self._palette = palette
        self._language = language
        self._on_clicked = on_clicked
        self._is_break = False

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setFixedWidth(360)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        self._accent_bar = QWidget(self)
        self._accent_bar.setFixedSize(5, 44)
        root.addWidget(self._accent_bar)

        self._logo = QLabel(self)
        logo_file = asset_path("logo.png")
        if logo_file.is_file():
            pix = QPixmap(str(logo_file)).scaled(
                30, 30, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self._logo.setPixmap(pix)
        self._logo.setFixedSize(32, 32)
        root.addWidget(self._logo)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        self._title_lbl = QLabel("", self)
        self._title_lbl.setWordWrap(True)
        self._body_lbl = QLabel("", self)
        self._body_lbl.setWordWrap(True)
        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._body_lbl)
        root.addLayout(text_col, 1)

        self._close_btn = QPushButton("✕", self)
        self._close_btn.setFixedSize(26, 26)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self.hide)
        root.addWidget(self._close_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if language == "ar" else Qt.LayoutDirection.LeftToRight
        )
        self._apply_styles()

    def set_theme(self, palette: ThemePalette, language: str) -> None:
        self._palette = palette
        self._language = language
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if language == "ar" else Qt.LayoutDirection.LeftToRight
        )
        self._apply_styles()
        self.update()

    def _apply_styles(self) -> None:
        accent = self._palette.green if self._is_break else self._palette.accent
        self._accent_bar.setStyleSheet(f"background-color: {accent}; border-radius: 2px;")
        self._title_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: 14px; "
            f"font-weight: 700; color: {self._palette.ink}; background: transparent;"
        )
        self._body_lbl.setStyleSheet(
            f"font-family: 'Segoe UI', Tahoma, sans-serif; font-size: 12px; "
            f"color: {self._palette.sub}; background: transparent;"
        )
        self._close_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: transparent;
                color: {self._palette.sub};
                border: none;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background: {self._palette.soft};
                color: {self._palette.ink};
            }}
            """
        )

    def show_toast(self, title: str, message: str, is_break: bool = False, duration_ms: int = 7000) -> None:
        self._is_break = is_break
        self._title_lbl.setText(title)
        self._body_lbl.setText(message)
        self._apply_styles()
        self.adjustSize()
        self.setFixedWidth(360)

        x, y = 20, 20
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = avail.right() - self.width() - 20
            y = avail.bottom() - self.height() - 20
            self.move(x, y)

        self.show()
        set_window_no_activate(self)
        if os.name == "nt":
            try:
                hwnd = int(self.winId())
                HWND_TOPMOST = -1
                SWP_NOACTIVATE = 0x0010
                SWP_SHOWWINDOW = 0x0040
                ctypes.windll.user32.SetWindowPos(
                    hwnd,
                    HWND_TOPMOST,
                    int(x),
                    int(y),
                    int(self.width()),
                    int(self.height()),
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
            except Exception:
                pass
        self.raise_()
        self._hide_timer.start(duration_ms)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide()
            if self._on_clicked:
                self._on_clicked()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor(self._palette.surface)
        bg.setAlpha(248)
        border = QColor(self._palette.green if self._is_break else self._palette.accent)
        border.setAlpha(150)
        p.setBrush(bg)
        p.setPen(QPen(border, 1.4))
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 16, 16)
        p.end()
