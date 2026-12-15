"""Windows desktop integration: dark mode, sleep/wake filter, click-through, global hotkey, screen clamping."""
from __future__ import annotations

import ctypes
import os
from typing import Callable, Optional

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

# Win32 constants
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
VK_N = 0x4E
HOTKEY_ID_CLICK_THROUGH = 0x4E42

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000


def detect_windows_dark_mode() -> bool:
    """Return True if Windows AppsUseLightTheme is 0 (Dark Mode)."""
    if os.name != "nt":
        return True
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except Exception:
        return True


def set_windows_titlebar_dark(widget: QWidget, dark: bool) -> None:
    """Apply native Windows 10/11 dark titlebar frame to a top-level window."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        val = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win10 2004+ / Win11), fallback 19
        res = dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        if res != 0:
            dwm.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def set_window_click_through(widget: QWidget, enabled: bool) -> bool:
    """Toggle Win32 WS_EX_TRANSPARENT on a floating window."""
    if os.name != "nt":
        return False
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enabled:
            ex_style |= WS_EX_TRANSPARENT | WS_EX_LAYERED
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        return True
    except Exception:
        return False


def set_window_no_activate(widget: QWidget) -> None:
    """Ensure the floating window never steals keyboard focus when clicked/shown."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_NOACTIVATE)
    except Exception:
        pass


def screen_layout_key() -> str:
    """Stable identifier for the current multi-monitor arrangement."""
    screens = QGuiApplication.screens()
    parts = []
    for s in screens:
        g = s.geometry()
        parts.append(f"{g.x()},{g.y()},{g.width()}x{g.height()}")
    return "|".join(parts) or "default"


def clamp_to_visible_screens(pos: QPoint, width: int, height: int) -> QPoint:
    """Keep a floating window guaranteed reachable inside a visible screen's available geometry."""
    screens = QGuiApplication.screens()
    if not screens:
        return pos
    target_rect = QRect(pos.x(), pos.y(), width, height)
    best_screen = None
    best_area = -1
    for s in screens:
        avail = s.availableGeometry()
        inter = avail.intersected(target_rect)
        area = max(0, inter.width()) * max(0, inter.height())
        if area > best_area:
            best_area = area
            best_screen = s
    if best_screen is None or best_area == 0:
        best_screen = QGuiApplication.primaryScreen() or screens[0]
    avail = best_screen.availableGeometry()
    margin = 12
    x = max(avail.left() + margin, min(pos.x(), avail.right() - width - margin))
    y = max(avail.top() + margin, min(pos.y(), avail.bottom() - height - margin))
    return QPoint(x, y)


def snap_to_screen_edges(pos: QPoint, width: int, height: int, threshold: int = 22) -> QPoint:
    """Snap window coordinates softly to the nearest screen edge."""
    screens = QGuiApplication.screens()
    if not screens:
        return pos
    center = QPoint(pos.x() + width // 2, pos.y() + height // 2)
    screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen() or screens[0]
    avail = screen.availableGeometry()
    margin = 16
    x, y = pos.x(), pos.y()
    if abs(x - (avail.left() + margin)) <= threshold:
        x = avail.left() + margin
    elif abs((x + width) - (avail.right() - margin)) <= threshold:
        x = avail.right() - width - margin
    if abs(y - (avail.top() + margin)) <= threshold:
        y = avail.top() + margin
    elif abs((y + height) - (avail.bottom() - margin)) <= threshold:
        y = avail.bottom() - height - margin
    return QPoint(x, y)


class WindowsEventFilter(QAbstractNativeEventFilter):
    """Captures Windows sleep (WM_POWERBROADCAST) and global hotkey (WM_HOTKEY)."""

    def __init__(
        self,
        on_sleep: Optional[Callable[[], None]] = None,
        on_hotkey: Optional[Callable[[int], None]] = None,
    ) -> None:
        super().__init__()
        self._on_sleep = on_sleep
        self._on_hotkey = on_hotkey
        self._hotkey_registered = False

    def register_click_through_hotkey(self) -> bool:
        """Register Ctrl+Alt+N globally to reliably toggle/disable click-through."""
        if os.name != "nt":
            return False
        try:
            ok = bool(
                ctypes.windll.user32.RegisterHotKey(
                    None, HOTKEY_ID_CLICK_THROUGH, MOD_CONTROL | MOD_ALT, VK_N
                )
            )
            self._hotkey_registered = ok
            return ok
        except Exception:
            return False

    def unregister_hotkeys(self) -> None:
        if os.name == "nt" and self._hotkey_registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID_CLICK_THROUGH)
            except Exception:
                pass
            self._hotkey_registered = False

    def nativeEventFilter(self, eventType, message):  # type: ignore[override]
        if os.name != "nt" or eventType not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        try:
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_POWERBROADCAST and msg.wParam == PBT_APMSUSPEND:
                if self._on_sleep:
                    self._on_sleep()
            elif msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID_CLICK_THROUGH:
                if self._on_hotkey:
                    self._on_hotkey(int(msg.wParam))
        except Exception:
            pass
        return False, 0
