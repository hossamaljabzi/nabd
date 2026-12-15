"""Core domain models for Nabd Pomodoro desktop application."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Phase(str, Enum):
    FOCUS = "focus"
    SHORT_BREAK = "short_break"
    LONG_BREAK = "long_break"


class TimerStatus(str, Enum):
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"


class SessionOutcome(str, Enum):
    COMPLETED = "completed"
    SKIPPED = "skipped"
    STOPPED = "stopped"
    INTERRUPTED = "interrupted"


class MotionLevel(str, Enum):
    OFF = "off"
    CALM = "calm"
    LIVELY = "lively"


class FloatingShape(str, Enum):
    BAR = "bar"          # 260x90
    CIRCLE = "circle"    # 160x160
    COMPACT = "compact"  # 180x64


MIN_FOCUS_MIN = 1
MAX_FOCUS_MIN = 180
MIN_SHORT_BREAK_MIN = 1
MAX_SHORT_BREAK_MIN = 60
MIN_LONG_BREAK_MIN = 1
MAX_LONG_BREAK_MIN = 120


def validate_duration(phase: Phase, minutes: int) -> tuple[bool, str]:
    """Validate duration minutes against the product contract."""
    if not isinstance(minutes, int) or isinstance(minutes, bool):
        return False, "invalid_type"
    if phase == Phase.FOCUS:
        if MIN_FOCUS_MIN <= minutes <= MAX_FOCUS_MIN:
            return True, ""
        return False, f"focus_range:{MIN_FOCUS_MIN}-{MAX_FOCUS_MIN}"
    if phase == Phase.SHORT_BREAK:
        if MIN_SHORT_BREAK_MIN <= minutes <= MAX_SHORT_BREAK_MIN:
            return True, ""
        return False, f"short_break_range:{MIN_SHORT_BREAK_MIN}-{MAX_SHORT_BREAK_MIN}"
    if phase == Phase.LONG_BREAK:
        if MIN_LONG_BREAK_MIN <= minutes <= MAX_LONG_BREAK_MIN:
            return True, ""
        return False, f"long_break_range:{MIN_LONG_BREAK_MIN}-{MAX_LONG_BREAK_MIN}"
    return False, "unknown_phase"


@dataclass
class SessionRecord:
    session_id: str
    phase: str
    started_at: str        # ISO-8601 with timezone offset
    ended_at: str          # ISO-8601 with timezone offset
    target_seconds: int
    actual_seconds: int
    outcome: str           # completed | skipped | stopped | interrupted
    goal: str = ""
    tz_offset_minutes: int = 0


@dataclass
class TimerCheckpoint:
    session_id: str
    phase: str
    target_seconds: int
    remaining_seconds: float
    elapsed_seconds: float
    status: str            # always restored as paused
    completed_focus_in_cycle: int
    daily_completed_count: int
    goal: str
    started_at: str
    saved_at: str          # ISO-8601 UTC/local wall clock for recovery display


@dataclass
class AppSettings:
    # Appearance
    theme: str = "system"              # system | dark | light
    language: str = "ar"               # ar | en
    accent_preset: str = "violet"      # violet | indigo | teal | rose
    motion_level: str = "calm"         # off | calm | lively
    motion_enabled: bool = True        # quick toggle matching concept UI
    celebration_enabled: bool = True
    companion_enabled: bool = False
    window_radius: int = 24

    # Durations & Cycle
    focus_minutes: int = 25
    short_break_minutes: int = 5
    long_break_minutes: int = 15
    long_break_enabled: bool = False
    long_break_interval: int = 4
    count_direction: str = "down"      # down | up
    auto_start_break: bool = True
    auto_start_focus: bool = True
    daily_limit_enabled: bool = False
    daily_limit_sessions: int = 8

    # Floating Counter
    floating_visible: bool = True
    floating_always_on_top: bool = True
    floating_shape: str = "bar"        # bar | circle | compact
    floating_scale: int = 100          # 65..160 (%)
    floating_transparent: bool = False
    floating_opacity: int = 86         # 20..100
    floating_hover_opaque: bool = True
    floating_locked: bool = False
    floating_snap_edges: bool = True
    floating_click_through: bool = False
    floating_positions: dict[str, list[int]] = field(default_factory=dict)

    # Audio & Notifications
    sound_pack: str = "calm"           # calm | warm | digital
    focus_sound_custom: str = ""
    break_sound_custom: str = ""
    sound_volume: int = 80             # 0..100
    sound_muted: bool = False
    notifications_enabled: bool = True

    # Desktop Behavior & Local Smart Features
    close_to_tray: bool = True
    close_to_tray_notified: bool = False
    pause_on_sleep: bool = True
    smart_suggestions_enabled: bool = True
    dismissed_suggestions: list[str] = field(default_factory=list)
    last_goal: str = "إنهاء مسودة التقرير"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        settings = cls(**filtered)
        # Clamp numeric fields safely
        settings.focus_minutes = max(MIN_FOCUS_MIN, min(MAX_FOCUS_MIN, int(settings.focus_minutes)))
        settings.short_break_minutes = max(MIN_SHORT_BREAK_MIN, min(MAX_SHORT_BREAK_MIN, int(settings.short_break_minutes)))
        settings.long_break_minutes = max(MIN_LONG_BREAK_MIN, min(MAX_LONG_BREAK_MIN, int(settings.long_break_minutes)))
        settings.long_break_interval = max(2, min(12, int(settings.long_break_interval)))
        settings.floating_opacity = max(20, min(100, int(settings.floating_opacity)))
        settings.floating_scale = max(65, min(160, int(settings.floating_scale)))
        settings.sound_volume = max(0, min(100, int(settings.sound_volume)))
        settings.daily_limit_sessions = max(1, min(30, int(settings.daily_limit_sessions)))
        if settings.count_direction not in ("down", "up"):
            settings.count_direction = "down"
        if settings.theme not in ("system", "dark", "light"):
            settings.theme = "system"
        if settings.language not in ("ar", "en"):
            settings.language = "ar"
        if settings.floating_shape not in ("bar", "circle", "compact"):
            settings.floating_shape = "bar"
        if settings.sound_pack not in ("calm", "warm", "digital"):
            settings.sound_pack = "calm"
        if settings.motion_level not in ("off", "calm", "lively"):
            settings.motion_level = "calm"
        return settings
