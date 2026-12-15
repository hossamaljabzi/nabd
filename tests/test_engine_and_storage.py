"""Automated tests for Nabd TimerEngine contract and SQLite NabdStorage."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from nabd.core.models import AppSettings, Phase, SessionOutcome, SessionRecord, TimerStatus, validate_duration
from nabd.core.storage import NabdStorage
from nabd.core.timer_engine import TimerEngine


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_duration_validation() -> None:
    assert validate_duration(Phase.FOCUS, 25)[0]
    assert validate_duration(Phase.FOCUS, 1)[0]
    assert validate_duration(Phase.FOCUS, 180)[0]
    assert not validate_duration(Phase.FOCUS, 0)[0]
    assert not validate_duration(Phase.FOCUS, 181)[0]

    assert validate_duration(Phase.SHORT_BREAK, 5)[0]
    assert not validate_duration(Phase.SHORT_BREAK, 0)[0]
    assert not validate_duration(Phase.SHORT_BREAK, 61)[0]

    assert validate_duration(Phase.LONG_BREAK, 15)[0]
    assert not validate_duration(Phase.LONG_BREAK, 0)[0]
    assert not validate_duration(Phase.LONG_BREAK, 121)[0]


def test_full_25_5_cycle_and_single_record_completion(tmp_path: Path) -> None:
    storage = NabdStorage(tmp_path)
    settings = AppSettings(focus_minutes=25, short_break_minutes=5, auto_start_break=True, auto_start_focus=True)
    clock = FakeClock()
    engine = TimerEngine(settings, storage, clock=clock)

    events: list[tuple[Phase, Phase, bool, bool]] = []
    engine.on_phase_completed.append(lambda f, n, a, d: events.append((f, n, a, d)))

    # Starts ready at 25:00
    snap = engine.snapshot()
    assert snap.phase == Phase.FOCUS
    assert snap.status == TimerStatus.READY
    assert snap.formatted_time == "25:00"

    # Start and advance 10 minutes in normal ticks -> pause -> advance clock 100s -> resume
    engine.start()
    for _ in range(60):
        clock.advance(10.0)
        engine.tick()
    assert engine.snapshot().formatted_time == "15:00"

    engine.pause()
    clock.advance(100.0)
    engine.tick()
    assert engine.snapshot().formatted_time == "15:00"
    assert engine.snapshot().status == TimerStatus.PAUSED

    # Resume and finish remaining 15 minutes
    engine.start()
    for _ in range(90):
        clock.advance(10.0)
        engine.tick()

    assert len(events) == 1
    assert events[0] == (Phase.FOCUS, Phase.SHORT_BREAK, True, False)
    assert engine.snapshot().phase == Phase.SHORT_BREAK
    assert engine.snapshot().status == TimerStatus.RUNNING
    assert engine.snapshot().formatted_time == "05:00"

    # Exactly 1 completed focus session recorded
    rows = storage.list_sessions()
    assert len(rows) == 1
    assert rows[0].phase == Phase.FOCUS.value
    assert rows[0].outcome == SessionOutcome.COMPLETED.value

    # Finish 5-minute break -> auto-starts next focus
    for _ in range(30):
        clock.advance(10.0)
        engine.tick()

    assert len(events) == 2
    assert events[1] == (Phase.SHORT_BREAK, Phase.FOCUS, True, False)
    assert engine.snapshot().phase == Phase.FOCUS
    assert engine.snapshot().status == TimerStatus.RUNNING
    assert engine.snapshot().session_number == 2


def test_skip_does_not_count_as_completed_focus(tmp_path: Path) -> None:
    storage = NabdStorage(tmp_path)
    settings = AppSettings(focus_minutes=25, short_break_minutes=5, long_break_enabled=True, long_break_interval=2)
    clock = FakeClock()
    engine = TimerEngine(settings, storage, clock=clock)

    engine.start()
    clock.advance(60.0)
    engine.tick()
    engine.skip()

    assert engine.snapshot().phase == Phase.SHORT_BREAK
    assert engine.snapshot().daily_completed == 0
    assert engine.snapshot().completed_in_cycle == 0
    rows = storage.list_sessions()
    assert len(rows) == 1
    assert rows[0].outcome == SessionOutcome.SKIPPED.value


def test_sleep_gap_pauses_instead_of_phantom_completion(tmp_path: Path) -> None:
    storage = NabdStorage(tmp_path)
    settings = AppSettings(focus_minutes=25, pause_on_sleep=True)
    clock = FakeClock()
    engine = TimerEngine(settings, storage, clock=clock)

    sleep_notified = []
    engine.on_sleep_paused.append(lambda: sleep_notified.append(True))

    engine.start()
    clock.advance(10.0)
    engine.tick()

    # Simulate computer sleeping for 40 minutes (2400s gap between ticks)
    clock.advance(2400.0)
    engine.tick()

    assert engine.snapshot().status == TimerStatus.PAUSED
    assert engine.snapshot().phase == Phase.FOCUS
    assert len(sleep_notified) == 1
    assert len(storage.list_sessions()) == 0


def test_midnight_splitting_stats_and_csv_export(tmp_path: Path) -> None:
    storage = NabdStorage(tmp_path)
    tz = timezone(timedelta(hours=3))
    # 20-minute focus session crossing midnight: 23:50 -> 00:10
    start = datetime(2026, 12, 14, 23, 50, 0, tzinfo=tz)
    end = datetime(2026, 12, 15, 0, 10, 0, tzinfo=tz)
    rec = SessionRecord(
        session_id="mid-1",
        phase=Phase.FOCUS.value,
        started_at=start.isoformat(),
        ended_at=end.isoformat(),
        target_seconds=1200,
        actual_seconds=1200,
        outcome=SessionOutcome.COMPLETED.value,
        goal="Midnight work",
        tz_offset_minutes=180,
    )
    assert storage.record_session(rec) is True
    # Idempotency: second insert returns False
    assert storage.record_session(rec) is False

    stats = storage.get_daily_and_weekly_stats(now=datetime(2026, 12, 15, 10, 0, tzinfo=tz))
    # 10 min on Dec 15, 10 min on Dec 14; completed attributed to end day (Dec 15)
    assert stats["today_minutes"] == 10
    assert stats["today_completed"] == 1
    assert stats["week_minutes"] == 20

    csv_file = tmp_path / "export.csv"
    count = storage.export_csv(csv_file)
    assert count == 1
    assert "Midnight work" in csv_file.read_text(encoding="utf-8-sig")


def test_count_up_direction_and_auto_sounds_on_focus_and_break_end(tmp_path: Path) -> None:
    storage = NabdStorage(tmp_path)
    settings = AppSettings(
        focus_minutes=1,
        short_break_minutes=1,
        count_direction="up",
        floating_scale=135,
        auto_start_break=True,
        auto_start_focus=True,
    )
    storage.save_settings(settings)
    reloaded = storage.load_settings()
    assert reloaded.count_direction == "up"
    assert reloaded.floating_scale == 135

    clock = FakeClock()
    engine = TimerEngine(reloaded, storage, clock=clock)
    played_cues: list[str] = []

    def on_done(finished: Phase, _next: Phase, _auto: bool, _limit: bool) -> None:
        played_cues.append("focus_done" if finished == Phase.FOCUS else "break_done")

    engine.on_phase_completed.append(on_done)

    # In count-up mode, starts at 00:00
    assert engine.snapshot().formatted_time == "00:00"
    engine.start()
    for _ in range(3):
        clock.advance(10.0)
        engine.tick()
    assert engine.snapshot().formatted_time == "00:30"

    # Finish focus -> plays focus_done automatically and starts break
    for _ in range(3):
        clock.advance(10.0)
        engine.tick()
    assert played_cues == ["focus_done"]
    assert engine.snapshot().phase == Phase.SHORT_BREAK
    assert engine.snapshot().formatted_time == "00:00"

    # Finish break -> plays break_done automatically and starts next focus
    for _ in range(6):
        clock.advance(10.0)
        engine.tick()
    assert played_cues == ["focus_done", "break_done"]
    assert engine.snapshot().phase == Phase.FOCUS

