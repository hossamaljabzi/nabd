"""Monotonic-clock Pomodoro timer engine implementing the full Nabd contract."""
from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from nabd.core.models import (
    AppSettings,
    Phase,
    SessionOutcome,
    SessionRecord,
    TimerCheckpoint,
    TimerStatus,
    validate_duration,
)
from nabd.core.storage import NabdStorage


@dataclass
class TimerSnapshot:
    phase: Phase
    status: TimerStatus
    target_seconds: int
    remaining_seconds: float
    elapsed_seconds: float
    session_number: int
    completed_in_cycle: int
    cycle_size: int
    daily_completed: int
    goal: str
    session_id: str
    count_direction: str = "down"

    @property
    def display_seconds(self) -> int:
        if self.count_direction == "up":
            elapsed = max(0.0, float(self.target_seconds) - self.remaining_seconds)
            return min(self.target_seconds, int(math.floor(elapsed)))
        return max(0, int(math.ceil(self.remaining_seconds)))

    @property
    def formatted_time(self) -> str:
        sec = self.display_seconds
        mins = sec // 60
        rem = sec % 60
        return f"{mins:02d}:{rem:02d}"

    @property
    def progress_ratio(self) -> float:
        if self.target_seconds <= 0:
            return 0.0
        done = max(0.0, self.target_seconds - self.remaining_seconds)
        return max(0.0, min(1.0, done / self.target_seconds))

    @property
    def has_progress(self) -> bool:
        return self.elapsed_seconds >= 1.0 or (self.target_seconds - self.remaining_seconds) >= 1.0


class TimerEngine:
    """Single source of truth for timer state across main window, floating counter, and tray."""

    # If a single tick is delayed by more than 20s beyond deadline, treat as sleep/hang
    # so the app never fires chained phantom completions.
    MAX_TRUSTED_OVERSHOOT_SEC = 20.0

    def __init__(
        self,
        settings: AppSettings,
        storage: NabdStorage,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.settings = settings
        self.storage = storage
        self._clock = clock
        self._wall_clock = wall_clock

        self._phase: Phase = Phase.FOCUS
        self._status: TimerStatus = TimerStatus.READY
        self._target_seconds: int = settings.focus_minutes * 60
        self._remaining_seconds: float = float(self._target_seconds)
        self._elapsed_seconds: float = 0.0
        self._deadline: Optional[float] = None
        self._last_tick_mono: Optional[float] = None
        self._last_checkpoint_mono: float = 0.0

        self._session_id: str = self._new_id()
        self._started_at: Optional[str] = None
        self._finalized_ids: set[str] = set()

        self._completed_in_cycle: int = 0
        self._session_number: int = 1
        stats = self.storage.get_daily_and_weekly_stats(self._wall_clock())
        self._daily_completed: int = int(stats["today_completed"])
        self._goal: str = settings.last_goal

        # Event hooks (UI / audio / tray subscribe here)
        self.on_state_changed: list[Callable[[TimerSnapshot], None]] = []
        self.on_phase_completed: list[Callable[[Phase, Phase, bool, bool], None]] = []
        # args: (finished_phase, next_phase, auto_started_next, hit_daily_limit)
        self.on_sleep_paused: list[Callable[[], None]] = []

    @staticmethod
    def _new_id() -> str:
        return uuid.uuid4().hex

    def _duration_for(self, phase: Phase) -> int:
        if phase == Phase.FOCUS:
            return self.settings.focus_minutes * 60
        if phase == Phase.SHORT_BREAK:
            return self.settings.short_break_minutes * 60
        return self.settings.long_break_minutes * 60

    def snapshot(self) -> TimerSnapshot:
        return TimerSnapshot(
            phase=self._phase,
            status=self._status,
            target_seconds=self._target_seconds,
            remaining_seconds=self._remaining_seconds,
            elapsed_seconds=self._elapsed_seconds,
            session_number=self._session_number,
            completed_in_cycle=self._completed_in_cycle,
            cycle_size=self.settings.long_break_interval,
            daily_completed=self._daily_completed,
            goal=self._goal,
            session_id=self._session_id,
            count_direction=self.settings.count_direction,
        )

    def _emit_state(self) -> None:
        snap = self.snapshot()
        for cb in list(self.on_state_changed):
            try:
                cb(snap)
            except Exception:
                pass

    def _save_checkpoint(self, force: bool = False) -> None:
        now_mono = self._clock()
        if not force and (now_mono - self._last_checkpoint_mono) < 5.0:
            return
        self._last_checkpoint_mono = now_mono
        if self._status == TimerStatus.READY and not self.snapshot().has_progress:
            self.storage.clear_checkpoint()
            return
        cp = TimerCheckpoint(
            session_id=self._session_id,
            phase=self._phase.value,
            target_seconds=self._target_seconds,
            remaining_seconds=round(self._remaining_seconds, 2),
            elapsed_seconds=round(self._elapsed_seconds, 2),
            status=TimerStatus.PAUSED.value,
            completed_focus_in_cycle=self._completed_in_cycle,
            daily_completed_count=self._daily_completed,
            goal=self._goal,
            started_at=self._started_at or self._wall_clock().isoformat(),
            saved_at=self._wall_clock().isoformat(),
        )
        self.storage.save_checkpoint(cp)

    def restore_checkpoint(self, cp: TimerCheckpoint) -> None:
        """Restore a saved checkpoint in PAUSED state (never auto-running)."""
        try:
            self._phase = Phase(cp.phase)
        except ValueError:
            self._phase = Phase.FOCUS
        self._session_id = cp.session_id or self._new_id()
        self._target_seconds = max(60, int(cp.target_seconds))
        self._remaining_seconds = max(1.0, min(float(self._target_seconds), float(cp.remaining_seconds)))
        self._elapsed_seconds = max(0.0, float(cp.elapsed_seconds))
        self._status = TimerStatus.PAUSED
        self._deadline = None
        self._last_tick_mono = None
        self._completed_in_cycle = max(0, int(cp.completed_focus_in_cycle))
        self._goal = cp.goal or self._goal
        self._started_at = cp.started_at
        self._emit_state()

    def set_goal(self, goal: str) -> None:
        self._goal = goal.strip()
        self.settings.last_goal = self._goal
        self._emit_state()

    # --- Controls ---
    def start(self) -> None:
        if self._status == TimerStatus.RUNNING:
            return
        now_mono = self._clock()
        if self._started_at is None:
            self._started_at = self._wall_clock().isoformat()
        self._deadline = now_mono + self._remaining_seconds
        self._last_tick_mono = now_mono
        self._status = TimerStatus.RUNNING
        self._save_checkpoint(force=True)
        self._emit_state()

    def pause(self, from_sleep: bool = False) -> None:
        if self._status != TimerStatus.RUNNING:
            return
        now_mono = self._clock()
        if self._deadline is not None:
            if not from_sleep:
                new_rem = max(0.0, self._deadline - now_mono)
                delta = max(0.0, self._remaining_seconds - new_rem)
                self._elapsed_seconds += delta
                self._remaining_seconds = new_rem
        self._deadline = None
        self._last_tick_mono = None
        self._status = TimerStatus.PAUSED
        self._save_checkpoint(force=True)
        self._emit_state()
        if from_sleep:
            for cb in list(self.on_sleep_paused):
                try:
                    cb()
                except Exception:
                    pass

    def toggle(self) -> None:
        if self._status == TimerStatus.RUNNING:
            self.pause()
        else:
            self.start()

    def handle_system_sleep(self) -> None:
        """Called when OS reports suspend; pauses without counting sleep as focus."""
        if self.settings.pause_on_sleep and self._status == TimerStatus.RUNNING:
            self.pause(from_sleep=True)

    def reset(self) -> None:
        """Reset current phase to full duration in READY state."""
        was_running = self._status == TimerStatus.RUNNING
        if was_running:
            self._update_elapsed_from_clock()
        if self._elapsed_seconds >= 5.0:
            self._finalize_record(SessionOutcome.STOPPED)
        self._target_seconds = self._duration_for(self._phase)
        self._remaining_seconds = float(self._target_seconds)
        self._elapsed_seconds = 0.0
        self._deadline = None
        self._last_tick_mono = None
        self._status = TimerStatus.READY
        self._session_id = self._new_id()
        self._started_at = None
        self.storage.clear_checkpoint()
        self._emit_state()

    def skip(self) -> None:
        """Skip current phase; never counts as completed focus."""
        was_running = self._status == TimerStatus.RUNNING
        if was_running:
            self._update_elapsed_from_clock()
        if self._started_at is not None or self._elapsed_seconds >= 1.0:
            self._finalize_record(SessionOutcome.SKIPPED)
        next_phase = self._next_phase_after(self._phase, completed=False)
        self._enter_phase(next_phase, auto_start=was_running)

    def apply_duration_to_current(self) -> None:
        """Explicitly apply updated setting duration to current phase without auto-completing."""
        new_target = self._duration_for(self._phase)
        if self._status == TimerStatus.READY:
            self._target_seconds = new_target
            self._remaining_seconds = float(new_target)
            self._elapsed_seconds = 0.0
        else:
            if self._status == TimerStatus.RUNNING:
                self._update_elapsed_from_clock()
            self._target_seconds = new_target
            # Keep at least 1 second remaining so changing duration never grants instant completion
            self._remaining_seconds = max(1.0, float(new_target) - self._elapsed_seconds)
            if self._status == TimerStatus.RUNNING:
                self._deadline = self._clock() + self._remaining_seconds
        self._save_checkpoint(force=True)
        self._emit_state()

    def update_duration_setting(self, phase: Phase, minutes: int, apply_now: bool = False) -> tuple[bool, str]:
        ok, err = validate_duration(phase, minutes)
        if not ok:
            return False, err
        if phase == Phase.FOCUS:
            self.settings.focus_minutes = minutes
        elif phase == Phase.SHORT_BREAK:
            self.settings.short_break_minutes = minutes
        elif phase == Phase.LONG_BREAK:
            self.settings.long_break_minutes = minutes
        if apply_now and self._phase == phase:
            self.apply_duration_to_current()
        elif self._phase == phase and self._status == TimerStatus.READY:
            self._target_seconds = self._duration_for(self._phase)
            self._remaining_seconds = float(self._target_seconds)
            self._emit_state()
        else:
            self._emit_state()
        return True, ""

    def _update_elapsed_from_clock(self) -> None:
        if self._deadline is None:
            return
        now_mono = self._clock()
        new_rem = max(0.0, self._deadline - now_mono)
        delta = max(0.0, self._remaining_seconds - new_rem)
        self._elapsed_seconds += delta
        self._remaining_seconds = new_rem

    def tick(self) -> None:
        """Periodic check driven by QTimer (e.g., 200ms); uses monotonic clock exclusively."""
        if self._status != TimerStatus.RUNNING or self._deadline is None:
            return
        now_mono = self._clock()

        # Detect unreliable gap (e.g. OS sleep without WM_POWERBROADCAST or process freeze)
        if self._last_tick_mono is not None:
            gap = now_mono - self._last_tick_mono
            if gap > self.MAX_TRUSTED_OVERSHOOT_SEC and self.settings.pause_on_sleep:
                self.pause(from_sleep=True)
                return
        self._last_tick_mono = now_mono

        overshoot = now_mono - self._deadline
        if overshoot >= 0.0:
            if overshoot > self.MAX_TRUSTED_OVERSHOOT_SEC and self.settings.pause_on_sleep:
                self.pause(from_sleep=True)
                return
            self._elapsed_seconds += self._remaining_seconds
            self._remaining_seconds = 0.0
            self._complete_current_phase()
            return

        new_rem = self._deadline - now_mono
        delta = max(0.0, self._remaining_seconds - new_rem)
        self._elapsed_seconds += delta
        self._remaining_seconds = new_rem
        self._save_checkpoint(force=False)
        self._emit_state()

    def _finalize_record(self, outcome: SessionOutcome) -> bool:
        """Persist phase record exactly once per session_id."""
        if self._session_id in self._finalized_ids:
            return False
        self._finalized_ids.add(self._session_id)
        now_wall = self._wall_clock()
        tz_offset = int((now_wall.utcoffset().total_seconds() if now_wall.utcoffset() else 0) // 60)
        actual = int(round(self._elapsed_seconds))
        if outcome == SessionOutcome.COMPLETED:
            actual = max(actual, self._target_seconds)
        record = SessionRecord(
            session_id=self._session_id,
            phase=self._phase.value,
            started_at=self._started_at or now_wall.isoformat(),
            ended_at=now_wall.isoformat(),
            target_seconds=self._target_seconds,
            actual_seconds=actual,
            outcome=outcome.value,
            goal=self._goal if self._phase == Phase.FOCUS else "",
            tz_offset_minutes=tz_offset,
        )
        return self.storage.record_session(record)

    def _next_phase_after(self, finished: Phase, completed: bool) -> Phase:
        if finished == Phase.FOCUS:
            if (
                completed
                and self.settings.long_break_enabled
                and self._completed_in_cycle >= self.settings.long_break_interval
            ):
                return Phase.LONG_BREAK
            return Phase.SHORT_BREAK
        return Phase.FOCUS

    def _complete_current_phase(self) -> None:
        finished = self._phase
        inserted = self._finalize_record(SessionOutcome.COMPLETED)
        if not inserted:
            # Already finalized (defensive idempotency)
            return

        hit_daily_limit = False
        if finished == Phase.FOCUS:
            self._completed_in_cycle += 1
            self._daily_completed += 1
            next_phase = self._next_phase_after(finished, completed=True)
            if next_phase == Phase.LONG_BREAK:
                self._completed_in_cycle = 0
            auto_next = self.settings.auto_start_break
        else:
            # Finished a break
            if (
                self.settings.daily_limit_enabled
                and self._daily_completed >= self.settings.daily_limit_sessions
            ):
                hit_daily_limit = True
                next_phase = Phase.FOCUS
                auto_next = False
            else:
                self._session_number += 1
                next_phase = Phase.FOCUS
                auto_next = self.settings.auto_start_focus

        self._enter_phase(next_phase, auto_start=auto_next)

        # Notify observers AFTER state is committed so audio/notification failures never corrupt timer
        for cb in list(self.on_phase_completed):
            try:
                cb(finished, next_phase, auto_next, hit_daily_limit)
            except Exception:
                pass

    def _enter_phase(self, next_phase: Phase, auto_start: bool) -> None:
        self._phase = next_phase
        self._target_seconds = self._duration_for(next_phase)
        self._remaining_seconds = float(self._target_seconds)
        self._elapsed_seconds = 0.0
        self._session_id = self._new_id()
        if auto_start:
            now_mono = self._clock()
            self._started_at = self._wall_clock().isoformat()
            self._deadline = now_mono + self._remaining_seconds
            self._last_tick_mono = now_mono
            self._status = TimerStatus.RUNNING
            self._save_checkpoint(force=True)
        else:
            self._started_at = None
            self._deadline = None
            self._last_tick_mono = None
            self._status = TimerStatus.READY
            self.storage.clear_checkpoint()
        self._emit_state()

    def shutdown_save(self) -> None:
        """Save clean state before true app exit."""
        if self._status == TimerStatus.RUNNING:
            self.pause(from_sleep=False)
        elif self._status == TimerStatus.PAUSED:
            self._save_checkpoint(force=True)
        else:
            self.storage.clear_checkpoint()
