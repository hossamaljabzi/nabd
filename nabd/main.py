"""Nabd application bootstrap: single-instance guard, timer bridge, floating counter, tray, and crash recovery."""
from __future__ import annotations

import sys
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from nabd.core.i18n import tr
from nabd.core.models import Phase
from nabd.core.storage import NabdStorage
from nabd.core.timer_engine import TimerEngine, TimerSnapshot
from nabd.services import asset_path
from nabd.services.audio import AudioService
from nabd.services.desktop import WindowsEventFilter
from nabd.services.tray import TrayService
from nabd.ui.floating_window import FloatingCounterWindow
from nabd.ui.main_window import MainWindow
from nabd.ui.theme import resolve_palette
from nabd.ui.toast_window import NabdToastWindow


class NabdController:
    """Connects single TimerEngine to MainWindow, FloatingCounterWindow, TrayService, and AudioService."""

    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.storage = NabdStorage()
        self.settings = self.storage.load_settings()
        self.engine = TimerEngine(self.settings, self.storage)
        self.audio = AudioService(self.settings)

        logo_path = asset_path("logo.png")
        self.icon = QIcon(str(logo_path)) if logo_path.is_file() else QIcon()
        self.app.setWindowIcon(self.icon)

        palette = resolve_palette(self.settings.theme, self.settings.accent_preset)

        self.tray = TrayService(
            icon=self.icon,
            settings=self.settings,
            on_toggle_timer=self.engine.toggle,
            on_skip=self.engine.skip,
            on_show_main=self.show_main_window,
            on_toggle_floating=self.toggle_floating_visibility,
            on_disable_click_through=self.disable_click_through,
            on_quit=self.quit_app,
        )

        self.main_window = MainWindow(
            engine=self.engine,
            settings=self.settings,
            storage=self.storage,
            audio=self.audio,
            notifications_available=self.tray.notifications_supported,
            on_close_to_tray_notice=self._notify_minimized_to_tray,
        )

        self.floating_window = FloatingCounterWindow(
            settings=self.settings,
            palette=palette,
            on_toggle=self.engine.toggle,
            on_skip=self.engine.skip,
            on_show_main=self.show_main_window,
            on_hide_self=self.hide_floating_window,
            on_toggle_lock=self.toggle_floating_lock,
            on_position_saved=self._save_floating_pos,
            on_scale_changed=self._on_floating_scale_changed,
        )

        self.toast_window = NabdToastWindow(
            palette=palette,
            language=self.settings.language,
            on_clicked=self.show_main_window,
        )

        # Connect signals
        self.main_window.settings_changed.connect(self._on_settings_changed)
        self.main_window.floating_recenter_requested.connect(self.floating_window.recenter_default)
        self.main_window.test_notification_requested.connect(self._send_test_notification)
        self.main_window.quit_requested.connect(self.quit_app)

        # Subscribe to engine events
        self.engine.on_state_changed.append(self._on_engine_state)
        self.engine.on_phase_completed.append(self._on_phase_completed)
        self.engine.on_sleep_paused.append(self._on_sleep_paused)

        # Screen change safety (reclaim floating window if a monitor is disconnected)
        self.app.screenAdded.connect(lambda _s: self.floating_window.ensure_on_screen())
        self.app.screenRemoved.connect(lambda _s: self.floating_window.ensure_on_screen())

        # Windows native sleep + global click-through hotkey filter
        self.win_filter = WindowsEventFilter(
            on_sleep=self.engine.handle_system_sleep,
            on_hotkey=lambda _hid: self.disable_click_through(),
        )
        self.app.installNativeEventFilter(self.win_filter)
        self.win_filter.register_click_through_hotkey()

        # 200ms UI/deadline check timer (monotonic clock computes exact remaining)
        self.tick_timer = QTimer()
        self.tick_timer.setInterval(200)
        self.tick_timer.timeout.connect(self.engine.tick)
        self.tick_timer.start()

        # Sync initial state
        snap = self.engine.snapshot()
        self._on_engine_state(snap)

    def start(self) -> None:
        self.main_window.show()
        if self.settings.floating_visible:
            self.floating_window.show()
        self._check_recovery_checkpoint()

    def _check_recovery_checkpoint(self) -> None:
        cp = self.storage.load_checkpoint()
        if cp is None:
            return
        if cp.remaining_seconds <= 1 or cp.elapsed_seconds < 10:
            self.storage.clear_checkpoint()
            return
        lang = self.settings.language
        try:
            saved_str = datetime.fromisoformat(cp.saved_at).astimezone().strftime("%H:%M")
        except Exception:
            saved_str = cp.saved_at[:16]
        rem_sec = int(cp.remaining_seconds)
        time_str = f"{rem_sec // 60:02d}:{rem_sec % 60:02d}"
        ans = QMessageBox.question(
            self.main_window,
            tr(lang, "recovery_title"),
            tr(lang, "recovery_body", saved_at=saved_str, time=time_str),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.engine.restore_checkpoint(cp)
        else:
            self.storage.clear_checkpoint()

    def _on_engine_state(self, snap: TimerSnapshot) -> None:
        self.main_window.update_timer_state(snap)
        self.floating_window.update_state(snap)
        self.tray.update_state(snap)

    def _notify_user(self, title: str, body: str, is_break: bool = False, force: bool = False) -> None:
        """Show guaranteed always-on-top Nabd toast banner + secondary OS tray message."""
        if not self.settings.notifications_enabled and not force:
            return
        self.toast_window.show_toast(title, body, is_break=is_break)
        # Send secondary tray notification slightly later so Windows tray chime doesn't clash with Nabd WAV
        QTimer.singleShot(350, lambda: self.tray.notify(title, body, force=force))

    def _on_phase_completed(
        self,
        finished: Phase,
        next_phase: Phase,
        auto_started: bool,
        hit_daily_limit: bool,
    ) -> None:
        lang = self.settings.language
        if finished == Phase.FOCUS:
            self.audio.play("focus_done")
            self.main_window.trigger_celebration()
            body = tr(lang, "notif_focus_done_body" if auto_started else "notif_focus_done_manual")
            self._notify_user(tr(lang, "notif_focus_done_title"), body, is_break=True)
        else:
            self.audio.play("break_done")
            if hit_daily_limit:
                self._notify_user(
                    tr(lang, "notif_daily_limit_title"),
                    tr(lang, "notif_daily_limit_body"),
                    is_break=False,
                )
            else:
                body = tr(lang, "notif_break_done_body" if auto_started else "notif_break_done_manual")
                self._notify_user(tr(lang, "notif_break_done_title"), body, is_break=False)
        self.main_window.refresh_history()

    def _on_sleep_paused(self) -> None:
        self.main_window.show_sleep_banner()

    def _on_settings_changed(self) -> None:
        palette = resolve_palette(self.settings.theme, self.settings.accent_preset)
        self.floating_window.set_palette(palette)
        self.floating_window.apply_settings()
        self.toast_window.set_theme(palette, self.settings.language)
        if self.settings.floating_visible:
            self.floating_window.show()
        else:
            self.floating_window.hide()
        self.tray.retranslate()
        snap = self.engine.snapshot()
        self.floating_window.update_state(snap)
        self.tray.update_state(snap)

    def show_main_window(self) -> None:
        self.main_window.showNormal()
        self.main_window.raise_()
        self.main_window.activateWindow()

    def toggle_floating_visibility(self) -> None:
        self.settings.floating_visible = not self.settings.floating_visible
        self.storage.save_settings(self.settings)
        self.main_window.sync_controls_from_settings()
        self._on_settings_changed()
        self.main_window.update_timer_state(self.engine.snapshot())

    def hide_floating_window(self) -> None:
        self.settings.floating_visible = False
        self.storage.save_settings(self.settings)
        self.main_window.sync_controls_from_settings()
        self._on_settings_changed()
        self.main_window.update_timer_state(self.engine.snapshot())

    def toggle_floating_lock(self) -> None:
        self.settings.floating_locked = not self.settings.floating_locked
        self.storage.save_settings(self.settings)
        self.main_window.sync_controls_from_settings()

    def disable_click_through(self) -> None:
        if not self.settings.floating_click_through:
            return
        self.settings.floating_click_through = False
        self.storage.save_settings(self.settings)
        self.main_window.sync_controls_from_settings()
        self._on_settings_changed()

    def _save_floating_pos(self, layout_key: str, x: int, y: int) -> None:
        self.settings.floating_positions[layout_key] = [x, y]
        self.storage.save_settings(self.settings)

    def _on_floating_scale_changed(self, scale: int) -> None:
        self.settings.floating_scale = scale
        self.storage.save_settings(self.settings)
        self.main_window.sync_controls_from_settings()

    def _notify_minimized_to_tray(self) -> None:
        lang = self.settings.language
        self._notify_user(tr(lang, "tray_hint_title"), tr(lang, "tray_hint_body"), force=True)

    def _send_test_notification(self) -> None:
        lang = self.settings.language
        self.audio.play("focus_done", ignore_mute=True)
        self._notify_user(tr(lang, "app_name"), tr(lang, "notif_test_body"), force=True)

    def quit_app(self) -> None:
        self.tick_timer.stop()
        self.engine.shutdown_save()
        self.storage.save_settings(self.settings)
        self.win_filter.unregister_hotkeys()
        self.toast_window.close()
        self.floating_window.close()
        self.tray.hide()
        self.main_window.prepare_force_quit()
        self.main_window.close()
        self.app.quit()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Nabd")
    app.setOrganizationName("Nabd")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))

    # Prevent duplicate background instances
    storage = NabdStorage()
    lock = QLockFile(str(storage.data_dir / "nabd.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        return 0

    controller: Optional[NabdController] = NabdController(app)
    controller.start()
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
