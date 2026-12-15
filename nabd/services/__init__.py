"""Desktop, audio, and system tray services."""
from __future__ import annotations

import sys
from pathlib import Path


def asset_path(*parts: str) -> Path:
    """Resolve asset paths in both development and PyInstaller frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS) / "nabd" / "assets"
    else:
        base = Path(__file__).resolve().parent.parent / "assets"
    return base.joinpath(*parts)
