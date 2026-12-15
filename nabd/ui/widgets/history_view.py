"""Daily/weekly progress summary, 7-day trend bar chart, local smart suggestions, and session log."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nabd.core.i18n import tr
from nabd.core.models import AppSettings, Phase
from nabd.core.storage import NabdStorage
from nabd.ui.theme import ThemePalette


class WeeklyChartWidget(QWidget):
    """Minimal calm 7-day bar chart of actual focus minutes."""

    def __init__(self, palette: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._series: list[dict[str, object]] = []
        self.setMinimumHeight(130)

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_series(self, series: list[dict[str, object]]) -> None:
        self._series = series
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if not self._series:
            p.end()
            return

        pad_x = 16
        pad_top = 24
        pad_bottom = 26
        plot_h = max(20, h - pad_top - pad_bottom)
        n = len(self._series)
        slot_w = (w - pad_x * 2) / max(1, n)
        bar_w = min(34.0, slot_w * 0.48)
        max_val = max(25, max(int(item["minutes"]) for item in self._series))

        accent = QColor(self._palette.accent)
        soft = QColor(self._palette.soft)
        sub = QColor(self._palette.sub)

        font_val = QFont("Segoe UI", 9)
        font_day = QFont("Segoe UI", 9)

        for i, item in enumerate(self._series):
            mins = int(item["minutes"])
            date_str = str(item["date"])
            day_label = date_str[5:]  # MM-DD
            cx = pad_x + slot_w * i + slot_w / 2.0
            bx = cx - bar_w / 2.0

            # Track bar
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(soft)
            p.drawRoundedRect(QRectF(bx, pad_top, bar_w, plot_h), 6, 6)

            # Value bar
            if mins > 0:
                bh = max(8.0, (mins / max_val) * plot_h)
                by = pad_top + plot_h - bh
                p.setBrush(accent)
                p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 6, 6)

                p.setFont(font_val)
                p.setPen(QColor(self._palette.ink))
                p.drawText(
                    QRectF(cx - slot_w / 2, by - 18, slot_w, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    str(mins),
                )

            # Date label
            p.setFont(font_day)
            p.setPen(sub)
            p.drawText(
                QRectF(cx - slot_w / 2, h - pad_bottom + 4, slot_w, 18),
                Qt.AlignmentFlag.AlignCenter,
                day_label,
            )
        p.end()


class HistoryView(QWidget):
    """Progress without pressure: daily summary, weekly chart, local suggestion, and log table."""

    apply_suggested_duration = Signal(int)

    def __init__(
        self,
        settings: AppSettings,
        storage: NabdStorage,
        palette: ThemePalette,
        on_history_cleared: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.storage = storage
        self._palette = palette
        self._on_history_cleared = on_history_cleared
        self._active_suggestion: Optional[dict[str, int]] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        # Smart local suggestion banner (hidden unless triggered)
        self._suggest_card = QFrame(self)
        self._suggest_card.setObjectName("npCard")
        s_lay = QHBoxLayout(self._suggest_card)
        s_lay.setContentsMargins(16, 12, 16, 12)
        s_lay.setSpacing(12)
        self._suggest_lbl = QLabel(self._suggest_card)
        self._suggest_lbl.setWordWrap(True)
        s_lay.addWidget(self._suggest_lbl, 1)
        self._btn_accept_sug = QPushButton(self._suggest_card)
        self._btn_accept_sug.setObjectName("npSmall")
        self._btn_accept_sug.clicked.connect(self._accept_suggestion)
        s_lay.addWidget(self._btn_accept_sug)
        self._btn_dismiss_sug = QPushButton(self._suggest_card)
        self._btn_dismiss_sug.setObjectName("npSecondary")
        self._btn_dismiss_sug.clicked.connect(self._dismiss_suggestion)
        s_lay.addWidget(self._btn_dismiss_sug)
        self._suggest_card.setVisible(False)
        root.addWidget(self._suggest_card)

        # Top 3 KPI cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._card_today_min, self._lbl_today_min_val, self._lbl_today_min_title = self._make_kpi_card()
        self._card_today_ses, self._lbl_today_ses_val, self._lbl_today_ses_title = self._make_kpi_card()
        self._card_week_min, self._lbl_week_min_val, self._lbl_week_min_title = self._make_kpi_card()
        kpi_row.addWidget(self._card_today_min)
        kpi_row.addWidget(self._card_today_ses)
        kpi_row.addWidget(self._card_week_min)
        root.addLayout(kpi_row)

        # Weekly chart card
        chart_card = QFrame(self)
        chart_card.setObjectName("npCard")
        c_lay = QVBoxLayout(chart_card)
        c_lay.setContentsMargins(16, 14, 16, 12)
        self._lbl_chart_title = QLabel(chart_card)
        self._lbl_chart_title.setObjectName("npCaption")
        c_lay.addWidget(self._lbl_chart_title)
        self._chart = WeeklyChartWidget(palette, chart_card)
        c_lay.addWidget(self._chart)
        root.addWidget(chart_card)

        # Recent sessions header + export/clear buttons
        hdr = QHBoxLayout()
        self._lbl_recent = QLabel(self)
        self._lbl_recent.setObjectName("npSectionTitle")
        hdr.addWidget(self._lbl_recent)
        hdr.addStretch()
        self._btn_export = QPushButton(self)
        self._btn_export.setObjectName("npSecondary")
        self._btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_export.clicked.connect(self._export_csv)
        hdr.addWidget(self._btn_export)
        self._btn_clear = QPushButton(self)
        self._btn_clear.setObjectName("npSecondary")
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_clear.clicked.connect(self._clear_history)
        hdr.addWidget(self._btn_clear)
        root.addLayout(hdr)

        # Sessions table
        self._table = QTableWidget(0, 5, self)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self._table, 1)

        self._empty_lbl = QLabel(self)
        self._empty_lbl.setObjectName("npCaption")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._empty_lbl)

        self.retranslate()
        self.refresh()

    def _make_kpi_card(self) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame(self)
        card.setObjectName("npCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(4)
        val = QLabel("0", card)
        val.setStyleSheet("font-size: 26px; font-weight: 700;")
        title = QLabel("", card)
        title.setObjectName("npCaption")
        lay.addWidget(val)
        lay.addWidget(title)
        return card, val, title

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._chart.set_palette(palette)
        accent_style = f"font-size: 26px; font-weight: 700; color: {palette.accent};"
        self._lbl_today_min_val.setStyleSheet(accent_style)
        self._lbl_today_ses_val.setStyleSheet(
            f"font-size: 26px; font-weight: 700; color: {palette.green};"
        )
        self._lbl_week_min_val.setStyleSheet(accent_style)

    def retranslate(self) -> None:
        lang = self.settings.language
        self._lbl_today_min_title.setText(tr(lang, "hist_today_minutes"))
        self._lbl_today_ses_title.setText(tr(lang, "hist_today_sessions"))
        self._lbl_week_min_title.setText(tr(lang, "hist_week_minutes"))
        self._lbl_chart_title.setText(tr(lang, "hist_week_chart"))
        self._lbl_recent.setText(tr(lang, "hist_recent"))
        self._btn_export.setText(tr(lang, "hist_export_csv"))
        self._btn_clear.setText(tr(lang, "hist_clear"))
        self._empty_lbl.setText(tr(lang, "hist_empty"))
        self._btn_accept_sug.setText(tr(lang, "suggestion_accept"))
        self._btn_dismiss_sug.setText(tr(lang, "suggestion_dismiss"))
        self._table.setHorizontalHeaderLabels(
            [
                tr(lang, "hist_col_time"),
                tr(lang, "hist_col_phase"),
                tr(lang, "hist_col_actual"),
                tr(lang, "hist_col_outcome"),
                tr(lang, "hist_col_goal"),
            ]
        )

    def refresh(self) -> None:
        lang = self.settings.language
        stats = self.storage.get_daily_and_weekly_stats()
        self._lbl_today_min_val.setText(str(stats["today_minutes"]))
        self._lbl_today_ses_val.setText(str(stats["today_completed"]))
        self._lbl_week_min_val.setText(str(stats["week_minutes"]))
        self._chart.set_series(stats["week_series"])  # type: ignore[arg-type]

        # Local smart suggestion check
        if self.settings.smart_suggestions_enabled:
            sug = self.storage.compute_local_suggestion(self.settings.focus_minutes)
            sug_key = f"shorter_{sug['suggested']}" if sug else ""
            if sug and sug_key not in self.settings.dismissed_suggestions:
                self._active_suggestion = sug
                self._suggest_lbl.setText(
                    tr(lang, "suggestion_shorter", avg_min=sug["avg_min"], suggested=sug["suggested"])
                )
                self._suggest_card.setVisible(True)
            else:
                self._suggest_card.setVisible(False)
        else:
            self._suggest_card.setVisible(False)

        rows = self.storage.list_sessions(limit=80)
        self._table.setRowCount(len(rows))
        self._empty_lbl.setVisible(len(rows) == 0)
        self._table.setVisible(len(rows) > 0)

        for idx, rec in enumerate(rows):
            try:
                dt = datetime.fromisoformat(rec.ended_at).astimezone()
                when = dt.strftime("%Y-%m-%d %H:%M")
            except Exception:
                when = rec.ended_at[:16]
            phase_key = (
                "phase_focus"
                if rec.phase == Phase.FOCUS.value
                else ("phase_long_break" if rec.phase == Phase.LONG_BREAK.value else "phase_short_break")
            )
            mins = rec.actual_seconds // 60
            secs = rec.actual_seconds % 60
            dur_str = f"{mins:02d}:{secs:02d}"
            out_key = f"outcome_{rec.outcome}"

            vals = [when, tr(lang, phase_key), dur_str, tr(lang, out_key), rec.goal]
            for col, text in enumerate(vals):
                item = QTableWidgetItem(text)
                self._table.setItem(idx, col, item)

    def _accept_suggestion(self) -> None:
        if self._active_suggestion:
            val = self._active_suggestion["suggested"]
            self._suggest_card.setVisible(False)
            self.apply_suggested_duration.emit(val)

    def _dismiss_suggestion(self) -> None:
        if self._active_suggestion:
            key = f"shorter_{self._active_suggestion['suggested']}"
            if key not in self.settings.dismissed_suggestions:
                self.settings.dismissed_suggestions.append(key)
                self.storage.save_settings(self.settings)
        self._suggest_card.setVisible(False)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr(self.settings.language, "hist_export_csv"),
            str(Path.home() / "nabd-sessions.csv"),
            "CSV Files (*.csv)",
        )
        if path:
            self.storage.export_csv(Path(path))

    def _clear_history(self) -> None:
        lang = self.settings.language
        ans = QMessageBox.question(
            self,
            tr(lang, "confirm_clear_title"),
            tr(lang, "confirm_clear_body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.storage.clear_sessions()
            self.refresh()
            if self._on_history_cleared:
                self._on_history_cleared()
