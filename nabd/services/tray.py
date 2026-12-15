"""System tray icon and OS notifications service."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from nabd.core.i18n import tr
from nabd.core.models import AppSettings, Phase, TimerStatus
from nabd.core.timer_engine import TimerSnapshot


class TrayService(QObject):
    """Manages QSystemTrayIcon, live tooltip, quick menu, and system notifications."""

    def __init__(
        self,
        icon: QIcon,
        settings: AppSettings,
        on_toggle_timer: Callable[[], None],
        on_skip: Callable[[], None],
        on_show_main: Callable[[], None],
        on_toggle_floating: Callable[[], None],
        on_disable_click_through: Callable[[], None],
        on_quit: Callable[[], None],
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self._icon = icon
        self._available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray: Optional[QSystemTrayIcon] = None

        if not self._available:
            return

        self._tray = QSystemTrayIcon(icon, self)
        self._menu = QMenu()

        self._act_toggle = QAction(self._menu)
        self._act_toggle.triggered.connect(on_toggle_timer)
        self._menu.addAction(self._act_toggle)

        self._act_skip = QAction(self._menu)
        self._act_skip.triggered.connect(on_skip)
        self._menu.addAction(self._act_skip)

        self._menu.addSeparator()

        self._act_show_main = QAction(self._menu)
        self._act_show_main.triggered.connect(on_show_main)
        self._menu.addAction(self._act_show_main)

        self._act_toggle_float = QAction(self._menu)
        self._act_toggle_float.triggered.connect(on_toggle_floating)
        self._menu.addAction(self._act_toggle_float)

        self._act_disable_ct = QAction(self._menu)
        self._act_disable_ct.triggered.connect(on_disable_click_through)
        self._act_disable_ct.setVisible(settings.floating_click_through)
        self._menu.addAction(self._act_disable_ct)

        self._menu.addSeparator()

        self._act_quit = QAction(self._menu)
        self._act_quit.triggered.connect(on_quit)
        self._menu.addAction(self._act_quit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(
            lambda reason: on_show_main()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        self._tray.show()
        self.retranslate()

    @property
    def is_available(self) -> bool:
        return self._available and self._tray is not None

    @property
    def notifications_supported(self) -> bool:
        return self.is_available and QSystemTrayIcon.supportsMessages()

    def retranslate(self) -> None:
        if not self.is_available:
            return
        lang = self.settings.language
        self._act_toggle.setText(tr(lang, "btn_start_focus"))
        self._act_skip.setText(tr(lang, "btn_skip"))
        self._act_show_main.setText(tr(lang, "tray_show_main"))
        self._act_toggle_float.setText(tr(lang, "tray_toggle_float"))
        self._act_disable_ct.setText(tr(lang, "tray_disable_click_through"))
        self._act_quit.setText(tr(lang, "tray_quit"))

    def update_state(self, snap: TimerSnapshot) -> None:
        if not self.is_available or self._tray is None:
            return
        lang = self.settings.language
        phase_key = (
            "phase_focus"
            if snap.phase == Phase.FOCUS
            else ("phase_long_break" if snap.phase == Phase.LONG_BREAK else "phase_short_break")
        )
        self._tray.setToolTip(f"{tr(lang, 'app_name')} · {tr(lang, phase_key)} · {snap.formatted_time}")
        if snap.status == TimerStatus.RUNNING:
            self._act_toggle.setText(tr(lang, "btn_pause"))
        elif snap.status == TimerStatus.PAUSED:
            self._act_toggle.setText(tr(lang, "btn_resume"))
        else:
            self._act_toggle.setText(
                tr(lang, "btn_start_focus") if snap.phase == Phase.FOCUS else tr(lang, "btn_start_break")
            )
        self._act_disable_ct.setVisible(self.settings.floating_click_through)

    def notify(self, title: str, message: str, force: bool = False) -> bool:
        if not self.is_available or self._tray is None:
            return False
        if not self.settings.notifications_enabled and not force:
            return False
        try:
            self._tray.showMessage(title, message, self._icon, 4500)
            return True
        except Exception:
            return False

    def hide(self) -> None:
        if self._tray is not None:
            self._tray.hide()
