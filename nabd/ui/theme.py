"""Exact color tokens, typography, and QSS derived from nabd-desktop-concept.html."""
from __future__ import annotations

from dataclasses import dataclass

from nabd.services.desktop import detect_windows_dark_mode


@dataclass(frozen=True)
class ThemePalette:
    is_dark: bool
    bg: str          # --n-bg
    surface: str     # --n-surface
    ink: str         # --n-ink
    sub: str         # --n-sub
    line: str        # --n-line
    accent: str      # --n-accent
    on_accent: str   # --n-on
    soft: str        # --n-soft
    green: str       # --n-green
    green_on: str    # text on green
    green_soft: str  # soft green tint


ACCENT_PRESETS: dict[str, dict[str, tuple[str, str, str]]] = {
    # preset -> { "dark": (accent, on_accent, soft), "light": (accent, on_accent, soft) }
    "violet": {
        "dark": ("#b797ff", "#201431", "#302442"),
        "light": ("#7545d5", "#ffffff", "#eee6fc"),
    },
    "indigo": {
        "dark": ("#9bb4ff", "#131c36", "#232a45"),
        "light": ("#4c63d2", "#ffffff", "#e8ecfc"),
    },
    "teal": {
        "dark": ("#7bd9c6", "#0e2924", "#1d3531"),
        "light": ("#1f7a6c", "#ffffff", "#e2f4f0"),
    },
    "rose": {
        "dark": ("#f2a3c2", "#2e121e", "#3d2330"),
        "light": ("#b84574", "#ffffff", "#fae6ef"),
    },
}


def resolve_palette(theme_mode: str, accent_preset: str = "violet") -> ThemePalette:
    """Resolve system/dark/light to the exact concept palette."""
    if theme_mode == "dark":
        dark = True
    elif theme_mode == "light":
        dark = False
    else:
        dark = detect_windows_dark_mode()

    preset = ACCENT_PRESETS.get(accent_preset, ACCENT_PRESETS["violet"])
    acc, on_acc, soft = preset["dark" if dark else "light"]

    if dark:
        return ThemePalette(
            is_dark=True,
            bg="#14131b",
            surface="#1c1b26",
            ink="#f2edf9",
            sub="#b1a8c3",
            line="#353141",
            accent=acc,
            on_accent=on_acc,
            soft=soft,
            green="#8fd1b2",
            green_on="#132920",
            green_soft="#1f332b",
        )
    return ThemePalette(
        is_dark=False,
        bg="#f6f4fa",
        surface="#ffffff",
        ink="#282337",
        sub="#625a71",
        line="#e6e0ed",
        accent=acc,
        on_accent=on_acc,
        soft=soft,
        green="#296c59",
        green_on="#ffffff",
        green_soft="#e4f2ed",
    )


def build_qss(p: ThemePalette) -> str:
    """Generate clean, high-contrast QSS matching nabd-desktop-concept.html."""
    return f"""
    QWidget {{
        font-family: "Segoe UI", "Tahoma", sans-serif;
        font-size: 14px;
        color: {p.ink};
    }}
    QMainWindow, QDialog {{
        background-color: {p.bg};
    }}
    QFrame#npWindow {{
        background-color: {p.bg};
    }}
    QFrame#npTopbar {{
        background-color: {p.bg};
        border-bottom: 1px solid {p.line};
    }}
    QLabel#npBrand {{
        font-size: 23px;
        font-weight: 700;
        color: {p.ink};
    }}
    QLabel#npTopNote {{
        font-size: 12px;
        color: {p.sub};
    }}
    QPushButton[navTab="true"] {{
        background-color: transparent;
        color: {p.sub};
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 6px 14px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton[navTab="true"]:hover {{
        background-color: {p.soft};
        color: {p.ink};
    }}
    QPushButton[navTab="true"][active="true"] {{
        background-color: {p.soft};
        color: {p.accent};
        border: 1px solid {p.line};
    }}
    QFrame#npSettingsPanel {{
        background-color: {p.surface};
        border-left: 1px solid {p.line};
        border-right: 1px solid {p.line};
    }}
    QFrame#npCard {{
        background-color: {p.surface};
        border: 1px solid {p.line};
        border-radius: 16px;
    }}
    QFrame#npDesktopBar {{
        background-color: {p.bg};
        border-top: 1px solid {p.line};
    }}
    QLabel#npEyebrow {{
        color: {p.accent};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#npEyebrow[isBreak="true"] {{
        color: {p.green};
    }}
    QLabel#npTitle {{
        font-size: 23px;
        font-weight: 600;
        color: {p.ink};
    }}
    QLabel#npSectionTitle {{
        font-size: 16px;
        font-weight: 600;
        color: {p.ink};
    }}
    QLabel#npCaption {{
        font-size: 12px;
        color: {p.sub};
    }}
    QLabel#npValue {{
        font-size: 13px;
        font-weight: 600;
        color: {p.accent};
    }}
    QLabel#npBanner {{
        background-color: {p.soft};
        color: {p.ink};
        border: 1px solid {p.line};
        border-radius: 12px;
        padding: 8px 14px;
        font-size: 13px;
    }}
    QLineEdit#npGoalInput {{
        background-color: transparent;
        color: {p.sub};
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 4px 10px;
        font-size: 13px;
    }}
    QLineEdit#npGoalInput:hover {{
        background-color: {p.surface};
        border: 1px solid {p.line};
        color: {p.ink};
    }}
    QLineEdit#npGoalInput:focus {{
        background-color: {p.surface};
        border: 1px solid {p.accent};
        color: {p.ink};
    }}
    QPushButton#npPrimary {{
        background-color: {p.accent};
        color: {p.on_accent};
        border: 1px solid {p.accent};
        border-radius: 12px;
        padding: 9px 22px;
        min-height: 24px;
        min-width: 130px;
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton#npPrimary[isBreak="true"] {{
        background-color: {p.green};
        color: {p.green_on};
        border-color: {p.green};
    }}
    QPushButton#npPrimary:hover {{
        opacity: 0.92;
    }}
    QPushButton#npSecondary {{
        background-color: {p.surface};
        color: {p.ink};
        border: 1px solid {p.line};
        border-radius: 12px;
        padding: 9px 18px;
        min-height: 24px;
        font-size: 14px;
    }}
    QPushButton#npSecondary:hover {{
        background-color: {p.soft};
    }}
    QPushButton#npSmall {{
        background-color: {p.soft};
        color: {p.ink};
        border: 0px;
        border-radius: 9px;
        padding: 6px 12px;
        min-height: 24px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton#npSmall:hover {{
        background-color: {p.accent};
        color: {p.on_accent};
    }}
    QComboBox, QSpinBox {{
        background-color: {p.bg};
        color: {p.ink};
        border: 1px solid {p.line};
        border-radius: 10px;
        padding: 7px 11px;
        min-height: 20px;
        font-size: 13px;
    }}
    QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {p.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.surface};
        color: {p.ink};
        border: 1px solid {p.line};
        selection-background-color: {p.soft};
        selection-color: {p.ink};
        outline: 0;
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        background: {p.line};
        border-radius: 3px;
    }}
    QSlider::sub-page:horizontal {{
        background: {p.accent};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        background: {p.accent};
        border: 2px solid {p.surface};
        width: 16px;
        height: 16px;
        margin: -5px 0;
        border-radius: 8px;
    }}
    QSlider::handle:horizontal:disabled {{
        background: {p.sub};
    }}
    QSlider::sub-page:horizontal:disabled {{
        background: {p.sub};
    }}
    QFrame#npDivider {{
        background-color: {p.line};
        max-height: 1px;
        min-height: 1px;
    }}
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.line};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QTableWidget {{
        background-color: {p.surface};
        color: {p.ink};
        border: 1px solid {p.line};
        border-radius: 12px;
        gridline-color: {p.line};
        font-size: 13px;
    }}
    QHeaderView::section {{
        background-color: {p.bg};
        color: {p.sub};
        border: none;
        border-bottom: 1px solid {p.line};
        padding: 8px;
        font-weight: 600;
        font-size: 12px;
    }}
    """
