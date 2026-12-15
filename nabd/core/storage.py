"""Local settings JSON, SQLite session log, checkpoint recovery, stats, and CSV export."""
from __future__ import annotations

import csv
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from nabd.core.models import AppSettings, Phase, SessionOutcome, SessionRecord, TimerCheckpoint

SCHEMA_VERSION = 1


def default_data_dir() -> Path:
    """Return OS-appropriate user data directory for Nabd."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "Nabd"
    return Path.home() / ".local" / "share" / "Nabd"


class NabdStorage:
    """Atomic settings storage and SQLite session log with schema versioning."""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.data_dir / "settings.json"
        self.checkpoint_path = self.data_dir / "checkpoint.json"
        self.db_path = self.data_dir / "nabd.db"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    phase TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    target_seconds INTEGER NOT NULL,
                    actual_seconds INTEGER NOT NULL,
                    outcome TEXT NOT NULL,
                    goal TEXT NOT NULL DEFAULT '',
                    tz_offset_minutes INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_ended_at ON sessions(ended_at);"
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.commit()

    # --- Settings ---
    def load_settings(self) -> AppSettings:
        if not self.settings_path.exists():
            return AppSettings()
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return AppSettings.from_dict(data)
        except Exception:
            pass
        return AppSettings()

    def save_settings(self, settings: AppSettings) -> None:
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.settings_path)

    # --- Crash / Sleep Checkpoint ---
    def save_checkpoint(self, checkpoint: TimerCheckpoint) -> None:
        tmp = self.checkpoint_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(checkpoint.__dict__, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.checkpoint_path)

    def load_checkpoint(self) -> Optional[TimerCheckpoint]:
        if not self.checkpoint_path.exists():
            return None
        try:
            data = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "session_id" in data:
                return TimerCheckpoint(**data)
        except Exception:
            return None
        return None

    def clear_checkpoint(self) -> None:
        try:
            if self.checkpoint_path.exists():
                self.checkpoint_path.unlink()
        except OSError:
            pass

    # --- Sessions (Idempotent insert by session_id) ---
    def record_session(self, record: SessionRecord) -> bool:
        """Insert a session once; returns True if inserted, False if duplicate."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO sessions(
                    session_id, phase, started_at, ended_at,
                    target_seconds, actual_seconds, outcome, goal, tz_offset_minutes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.phase,
                    record.started_at,
                    record.ended_at,
                    record.target_seconds,
                    record.actual_seconds,
                    record.outcome,
                    record.goal,
                    record.tz_offset_minutes,
                ),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_sessions(self, limit: int = 100) -> list[SessionRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, phase, started_at, ended_at,
                       target_seconds, actual_seconds, outcome, goal, tz_offset_minutes
                FROM sessions
                ORDER BY ended_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [SessionRecord(**dict(r)) for r in rows]

    def clear_sessions(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions;")
            conn.commit()

    def export_csv(self, destination: Path) -> int:
        rows = self.list_sessions(limit=100_000)
        with destination.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "session_id",
                    "phase",
                    "started_at",
                    "ended_at",
                    "target_seconds",
                    "actual_seconds",
                    "outcome",
                    "goal",
                ]
            )
            for r in rows:
                writer.writerow(
                    [
                        r.session_id,
                        r.phase,
                        r.started_at,
                        r.ended_at,
                        r.target_seconds,
                        r.actual_seconds,
                        r.outcome,
                        r.goal,
                    ]
                )
        return len(rows)

    # --- Statistics (midnight splitting for duration, end-day attribution for completed count) ---
    def get_daily_and_weekly_stats(self, now: Optional[datetime] = None) -> dict[str, object]:
        now_local = now or datetime.now().astimezone()
        today = now_local.date()
        week_days = [today - timedelta(days=i) for i in range(6, -1, -1)]
        minutes_by_day: dict[str, float] = {d.isoformat(): 0.0 for d in week_days}
        today_completed = 0
        today_incomplete_minutes = 0.0

        since = (today - timedelta(days=8)).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT phase, started_at, ended_at, actual_seconds, outcome
                FROM sessions
                WHERE ended_at >= ?
                """,
                (since,),
            ).fetchall()

        for row in rows:
            if row["phase"] != Phase.FOCUS.value:
                continue
            actual = max(0, int(row["actual_seconds"]))
            if actual <= 0:
                continue
            try:
                end_dt = datetime.fromisoformat(row["ended_at"]).astimezone(now_local.tzinfo)
                start_dt = datetime.fromisoformat(row["started_at"]).astimezone(now_local.tzinfo)
            except Exception:
                continue

            if row["outcome"] == SessionOutcome.COMPLETED.value and end_dt.date() == today:
                today_completed += 1

            # Split actual_seconds across midnight if session crosses a day boundary
            if start_dt.date() == end_dt.date():
                key = end_dt.date().isoformat()
                if key in minutes_by_day:
                    minutes_by_day[key] += actual / 60.0
                if end_dt.date() == today and row["outcome"] != SessionOutcome.COMPLETED.value:
                    today_incomplete_minutes += actual / 60.0
            else:
                midnight = datetime.combine(
                    end_dt.date(), datetime.min.time(), tzinfo=end_dt.tzinfo
                )
                span_total = max(1.0, (end_dt - start_dt).total_seconds())
                before_ratio = max(0.0, min(1.0, (midnight - start_dt).total_seconds() / span_total))
                sec_day1 = actual * before_ratio
                sec_day2 = actual - sec_day1
                k1 = start_dt.date().isoformat()
                k2 = end_dt.date().isoformat()
                if k1 in minutes_by_day:
                    minutes_by_day[k1] += sec_day1 / 60.0
                if k2 in minutes_by_day:
                    minutes_by_day[k2] += sec_day2 / 60.0
                if end_dt.date() == today and row["outcome"] != SessionOutcome.COMPLETED.value:
                    today_incomplete_minutes += sec_day2 / 60.0

        today_key = today.isoformat()
        week_series = [
            {"date": d.isoformat(), "minutes": round(minutes_by_day[d.isoformat()])}
            for d in week_days
        ]
        return {
            "today_minutes": round(minutes_by_day[today_key]),
            "today_incomplete_minutes": round(today_incomplete_minutes),
            "today_completed": today_completed,
            "week_minutes": round(sum(minutes_by_day.values())),
            "week_series": week_series,
        }

    # --- Local Smart Suggestion (100% offline, explainable) ---
    def compute_local_suggestion(self, current_focus_minutes: int) -> Optional[dict[str, int]]:
        """Suggest a shorter focus duration if recent focus sessions frequently stop early."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT actual_seconds, target_seconds, outcome
                FROM sessions
                WHERE phase = ?
                ORDER BY ended_at DESC
                LIMIT 10
                """,
                (Phase.FOCUS.value,),
            ).fetchall()
        if len(rows) < 4:
            return None
        early = [
            r for r in rows
            if r["outcome"] in (SessionOutcome.SKIPPED.value, SessionOutcome.STOPPED.value)
            and 300 <= int(r["actual_seconds"]) < int(r["target_seconds"]) - 180
        ]
        if len(early) >= 3:
            avg_min = round(sum(int(r["actual_seconds"]) for r in early) / len(early) / 60)
            suggested = max(10, min(current_focus_minutes - 5, int(round(avg_min / 5.0) * 5)))
            if 10 <= suggested < current_focus_minutes:
                return {"avg_min": avg_min, "suggested": suggested}
        return None
