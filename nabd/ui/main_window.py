"""Main Nabd desktop window — exact visual match of nabd-desktop-concept.html with full settings & history tabs."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nabd.core.i18n import tr
from nabd.core.models import AppSettings, FloatingShape, Phase, TimerStatus
from nabd.core.storage import NabdStorage
from nabd.core.timer_engine import TimerEngine, TimerSnapshot
from nabd.services import asset_path
from nabd.services.audio import AudioService
from nabd.services.desktop import set_windows_titlebar_dark
from nabd.ui.theme import ThemePalette, build_qss, resolve_palette
from nabd.ui.widgets.controls import FloatingPreviewStage, ToggleSwitch
from nabd.ui.widgets.dial_widget import NabdDialWidget
from nabd.ui.widgets.history_view import HistoryView


class MainWindow(QMainWindow):
    """Primary desktop window sharing single TimerEngine state with FloatingCounterWindow and Tray."""

    settings_changed = Signal()
    floating_recenter_requested = Signal()
    test_notification_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        engine: TimerEngine,
        settings: AppSettings,
        storage: NabdStorage,
        audio: AudioService,
        notifications_available: bool,
        on_close_to_tray_notice: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.engine = engine
        self.settings = settings
        self.storage = storage
        self.audio = audio
        self._notifications_available = notifications_available
        self._on_close_to_tray_notice = on_close_to_tray_notice
        self._force_quit = False
        self._syncing_controls = False

        self._palette: ThemePalette = resolve_palette(settings.theme, settings.accent_preset)

        self.setMinimumSize(780, 620)
        self.resize(1040, 720)
        logo_file = asset_path("logo.png")
        if logo_file.is_file():
            self.setWindowIcon(QIcon(str(logo_file)))

        self._build_ui()
        self._bind_shortcuts()
        self.apply_theme_and_language()
        self.sync_controls_from_settings()
        self.update_timer_state(self.engine.snapshot())

    def _build_ui(self) -> None:
        central = QFrame(self)
        central.setObjectName("npWindow")
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        # --- Topbar ---
        topbar = QFrame(central)
        topbar.setObjectName("npTopbar")
        topbar.setFixedHeight(74)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(24, 12, 24, 12)
        tb_lay.setSpacing(14)

        brand_wrap = QHBoxLayout()
        brand_wrap.setSpacing(10)
        self._logo_lbl = QLabel(topbar)
        logo_file = asset_path("logo.png")
        if logo_file.is_file():
            pix = QPixmap(str(logo_file)).scaled(
                32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self._logo_lbl.setPixmap(pix)
        else:
            self._logo_lbl.setFixedSize(22, 22)
        brand_wrap.addWidget(self._logo_lbl)

        self._brand_lbl = QLabel(topbar)
        self._brand_lbl.setObjectName("npBrand")
        brand_wrap.addWidget(self._brand_lbl)
        tb_lay.addLayout(brand_wrap)

        tb_lay.addSpacing(12)

        # Navigation Tabs
        self._nav_buttons: list[QPushButton] = []
        for idx in range(4):
            btn = QPushButton(topbar)
            btn.setProperty("navTab", True)
            btn.setProperty("active", idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self.switch_tab(i))
            self._nav_buttons.append(btn)
            tb_lay.addWidget(btn)

        tb_lay.addStretch()

        self._top_note_lbl = QLabel(topbar)
        self._top_note_lbl.setObjectName("npTopNote")
        tb_lay.addWidget(self._top_note_lbl)

        main_lay.addWidget(topbar)

        # --- Pages Stack ---
        self._stack = QStackedWidget(central)
        main_lay.addWidget(self._stack, 1)

        self._stack.addWidget(self._build_focus_page())
        self._stack.addWidget(self._build_time_alerts_page())
        self._stack.addWidget(self._build_floating_page())
        self._history_view = HistoryView(
            self.settings,
            self.storage,
            self._palette,
            on_history_cleared=self._on_history_changed,
            parent=self,
        )
        self._history_view.apply_suggested_duration.connect(self._apply_suggested_focus)
        self._stack.addWidget(self._history_view)

    # --- Page 0: Focus (Exact match of nabd-desktop-concept.html) ---
    def _build_focus_page(self) -> QWidget:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget(page)
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)

        # Main Focus Column
        focus_col = QWidget(body)
        f_lay = QVBoxLayout(focus_col)
        f_lay.setContentsMargins(24, 24, 24, 20)
        f_lay.setSpacing(0)
        f_lay.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

        self._sleep_banner = QLabel(focus_col)
        self._sleep_banner.setObjectName("npBanner")
        self._sleep_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sleep_banner.setVisible(False)
        f_lay.addWidget(self._sleep_banner)
        f_lay.addSpacing(8)

        self._phase_eyebrow = QLabel(focus_col)
        self._phase_eyebrow.setObjectName("npEyebrow")
        self._phase_eyebrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f_lay.addWidget(self._phase_eyebrow)
        f_lay.addSpacing(4)

        self._phase_title = QLabel(focus_col)
        self._phase_title.setObjectName("npTitle")
        self._phase_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f_lay.addWidget(self._phase_title)
        f_lay.addSpacing(8)

        # Editable goal row (centered tightly like concept)
        goal_row = QHBoxLayout()
        goal_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        goal_row.setSpacing(6)
        goal_row.addStretch()
        self._goal_prefix_lbl = QLabel(focus_col)
        self._goal_prefix_lbl.setObjectName("npCaption")
        goal_row.addWidget(self._goal_prefix_lbl)

        self._goal_input = QLineEdit(focus_col)
        self._goal_input.setObjectName("npGoalInput")
        self._goal_input.setFixedWidth(210)
        self._goal_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._goal_input.setText(self.settings.last_goal)
        self._goal_input.editingFinished.connect(self._on_goal_edited)
        goal_row.addWidget(self._goal_input)
        goal_row.addStretch()
        f_lay.addLayout(goal_row)
        f_lay.addSpacing(18)

        # Dial
        dial_wrap = QHBoxLayout()
        dial_wrap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._dial = NabdDialWidget(self._palette, focus_col)
        dial_wrap.addWidget(self._dial)
        f_lay.addLayout(dial_wrap)
        f_lay.addSpacing(20)

        # Action Buttons
        act_row = QHBoxLayout()
        act_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        act_row.setSpacing(12)

        self._btn_primary = QPushButton(focus_col)
        self._btn_primary.setObjectName("npPrimary")
        self._btn_primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_primary.clicked.connect(self._on_primary_clicked)
        act_row.addWidget(self._btn_primary)

        self._btn_skip = QPushButton(focus_col)
        self._btn_skip.setObjectName("npSecondary")
        self._btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_skip.clicked.connect(self.engine.skip)
        act_row.addWidget(self._btn_skip)

        self._btn_reset = QPushButton(focus_col)
        self._btn_reset.setObjectName("npSecondary")
        self._btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_reset.clicked.connect(self._on_reset_clicked)
        self._btn_reset.setVisible(False)
        act_row.addWidget(self._btn_reset)
        f_lay.addLayout(act_row)
        f_lay.addSpacing(20)

        # Cycle row (دورة 25 / 5 · ● ○ ○ ○ · الجلسة الأولى)
        cycle_row = QHBoxLayout()
        cycle_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cycle_row.setSpacing(8)
        self._cycle_lbl = QLabel(focus_col)
        self._cycle_lbl.setObjectName("npCaption")
        cycle_row.addWidget(self._cycle_lbl)

        sep = QLabel("·", focus_col)
        sep.setObjectName("npCaption")
        cycle_row.addWidget(sep)

        self._cycle_dots: list[QFrame] = []
        for _ in range(4):
            dot = QFrame(focus_col)
            dot.setFixedSize(7, 7)
            self._cycle_dots.append(dot)
            cycle_row.addWidget(dot)

        self._session_lbl = QLabel(focus_col)
        self._session_lbl.setObjectName("npCaption")
        cycle_row.addWidget(self._session_lbl)
        f_lay.addLayout(cycle_row)

        body_lay.addWidget(focus_col, 1)

        # Side Settings Column (width 292px matching .np-body grid)
        side = QFrame(body)
        side.setObjectName("npSettingsPanel")
        side.setFixedWidth(292)
        s_lay = QVBoxLayout(side)
        s_lay.setContentsMargins(23, 26, 23, 22)
        s_lay.setSpacing(10)

        self._side_title = QLabel(side)
        self._side_title.setObjectName("npSectionTitle")
        s_lay.addWidget(self._side_title)

        self._side_caption = QLabel(side)
        self._side_caption.setObjectName("npCaption")
        s_lay.addWidget(self._side_caption)
        s_lay.addSpacing(10)

        self._lbl_theme = QLabel(side)
        s_lay.addWidget(self._lbl_theme)
        self._cmb_theme = QComboBox(side)
        self._cmb_theme.addItem("", "system")
        self._cmb_theme.addItem("", "dark")
        self._cmb_theme.addItem("", "light")
        self._cmb_theme.currentIndexChanged.connect(self._on_side_controls_changed)
        s_lay.addWidget(self._cmb_theme)
        s_lay.addSpacing(8)

        self._sw_motion, self._lbl_motion = self._add_switch_row(s_lay, side)
        self._sw_motion.toggled.connect(self._on_side_controls_changed)

        s_lay.addSpacing(8)
        div = QFrame(side)
        div.setObjectName("npDivider")
        s_lay.addWidget(div)
        s_lay.addSpacing(8)

        self._lbl_float_title = QLabel(side)
        self._lbl_float_title.setObjectName("npSectionTitle")
        s_lay.addWidget(self._lbl_float_title)

        self._lbl_float_caption = QLabel(side)
        self._lbl_float_caption.setObjectName("npCaption")
        s_lay.addWidget(self._lbl_float_caption)
        s_lay.addSpacing(6)

        self._sw_visible, self._lbl_visible = self._add_switch_row(s_lay, side)
        self._sw_visible.toggled.connect(self._on_side_controls_changed)

        self._sw_transparent, self._lbl_transparent = self._add_switch_row(s_lay, side)
        self._sw_transparent.toggled.connect(self._on_side_controls_changed)

        s_lay.addSpacing(6)
        op_head = QHBoxLayout()
        self._lbl_opacity = QLabel(side)
        op_head.addWidget(self._lbl_opacity)
        op_head.addStretch()
        self._lbl_opacity_val = QLabel("100%", side)
        self._lbl_opacity_val.setObjectName("npValue")
        op_head.addWidget(self._lbl_opacity_val)
        s_lay.addLayout(op_head)

        self._sld_opacity = QSlider(Qt.Orientation.Horizontal, side)
        self._sld_opacity.setRange(20, 100)
        self._sld_opacity.setValue(self.settings.floating_opacity)
        self._sld_opacity.valueChanged.connect(self._on_side_controls_changed)
        s_lay.addWidget(self._sld_opacity)

        s_lay.addSpacing(4)
        sz_head = QHBoxLayout()
        self._lbl_side_size = QLabel(side)
        sz_head.addWidget(self._lbl_side_size)
        sz_head.addStretch()
        self._lbl_side_size_val = QLabel("100%", side)
        self._lbl_side_size_val.setObjectName("npValue")
        sz_head.addWidget(self._lbl_side_size_val)
        s_lay.addLayout(sz_head)

        self._sld_side_size = QSlider(Qt.Orientation.Horizontal, side)
        self._sld_side_size.setRange(65, 160)
        self._sld_side_size.setValue(self.settings.floating_scale)
        self._sld_side_size.valueChanged.connect(self._on_side_controls_changed)
        s_lay.addWidget(self._sld_side_size)

        self._lbl_opacity_hint = QLabel(side)
        self._lbl_opacity_hint.setObjectName("npCaption")
        self._lbl_opacity_hint.setWordWrap(True)
        s_lay.addWidget(self._lbl_opacity_hint)
        s_lay.addStretch()

        body_lay.addWidget(side)
        outer.addWidget(body, 1)

        # Bottom Desktop Preview Bar (.np-desktop)
        desk = QFrame(page)
        desk.setObjectName("npDesktopBar")
        d_lay = QVBoxLayout(desk)
        d_lay.setContentsMargins(24, 14, 24, 18)
        d_lay.setSpacing(10)

        d_head = QHBoxLayout()
        self._lbl_preview_title = QLabel(desk)
        self._lbl_preview_title.setObjectName("npCaption")
        d_head.addWidget(self._lbl_preview_title)
        d_head.addStretch()
        self._lbl_preview_sync = QLabel(desk)
        self._lbl_preview_sync.setObjectName("npCaption")
        d_head.addWidget(self._lbl_preview_sync)
        d_lay.addLayout(d_head)

        self._preview_stage = FloatingPreviewStage(self._palette, desk)
        self._preview_stage.toggle_clicked.connect(self._on_primary_clicked)
        d_lay.addWidget(self._preview_stage)

        outer.addWidget(desk)
        return page

    # --- Page 1: Time, Sounds & System ---
    def _build_time_alerts_page(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(16)

        # Card 1: Durations & Cycle
        c1 = QFrame(content)
        c1.setObjectName("npCard")
        g1 = QGridLayout(c1)
        g1.setContentsMargins(20, 18, 20, 18)
        g1.setSpacing(12)

        self._lbl_sec_dur = QLabel(c1)
        self._lbl_sec_dur.setObjectName("npSectionTitle")
        g1.addWidget(self._lbl_sec_dur, 0, 0, 1, 2)

        self._lbl_focus_min = QLabel(c1)
        self._spn_focus = QSpinBox(c1)
        self._spn_focus.setRange(1, 180)
        self._spn_focus.valueChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_focus_min, 1, 0)
        g1.addWidget(self._spn_focus, 1, 1)

        self._lbl_sbreak_min = QLabel(c1)
        self._spn_sbreak = QSpinBox(c1)
        self._spn_sbreak.setRange(1, 60)
        self._spn_sbreak.valueChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_sbreak_min, 2, 0)
        g1.addWidget(self._spn_sbreak, 2, 1)

        self._lbl_lbreak_en = QLabel(c1)
        self._sw_lbreak_en = ToggleSwitch(self._palette, c1)
        self._sw_lbreak_en.toggled.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_lbreak_en, 3, 0)
        g1.addWidget(self._sw_lbreak_en, 3, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_lbreak_min = QLabel(c1)
        self._spn_lbreak = QSpinBox(c1)
        self._spn_lbreak.setRange(1, 120)
        self._spn_lbreak.valueChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_lbreak_min, 4, 0)
        g1.addWidget(self._spn_lbreak, 4, 1)

        self._lbl_lbreak_int = QLabel(c1)
        self._spn_lbreak_int = QSpinBox(c1)
        self._spn_lbreak_int.setRange(2, 12)
        self._spn_lbreak_int.valueChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_lbreak_int, 5, 0)
        g1.addWidget(self._spn_lbreak_int, 5, 1)

        self._btn_apply_now = QPushButton(c1)
        self._btn_apply_now.setObjectName("npSecondary")
        self._btn_apply_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_apply_now.clicked.connect(self.engine.apply_duration_to_current)
        g1.addWidget(self._btn_apply_now, 6, 0, 1, 2)

        self._lbl_auto_break = QLabel(c1)
        self._sw_auto_break = ToggleSwitch(self._palette, c1)
        self._sw_auto_break.toggled.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_auto_break, 7, 0)
        g1.addWidget(self._sw_auto_break, 7, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_auto_focus = QLabel(c1)
        self._sw_auto_focus = ToggleSwitch(self._palette, c1)
        self._sw_auto_focus.toggled.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_auto_focus, 8, 0)
        g1.addWidget(self._sw_auto_focus, 8, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_daily_lim_en = QLabel(c1)
        self._sw_daily_lim = ToggleSwitch(self._palette, c1)
        self._sw_daily_lim.toggled.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_daily_lim_en, 9, 0)
        g1.addWidget(self._sw_daily_lim, 9, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_daily_lim_cnt = QLabel(c1)
        self._spn_daily_lim = QSpinBox(c1)
        self._spn_daily_lim.setRange(1, 30)
        self._spn_daily_lim.valueChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_daily_lim_cnt, 10, 0)
        g1.addWidget(self._spn_daily_lim, 10, 1)

        self._lbl_count_dir = QLabel(c1)
        self._cmb_count_dir = QComboBox(c1)
        self._cmb_count_dir.addItem("", "down")
        self._cmb_count_dir.addItem("", "up")
        self._cmb_count_dir.currentIndexChanged.connect(self._on_time_settings_changed)
        g1.addWidget(self._lbl_count_dir, 11, 0)
        g1.addWidget(self._cmb_count_dir, 11, 1)

        root.addWidget(c1)

        # Card 2: Sounds & Notifications
        c2 = QFrame(content)
        c2.setObjectName("npCard")
        g2 = QGridLayout(c2)
        g2.setContentsMargins(20, 18, 20, 18)
        g2.setSpacing(12)

        self._lbl_sec_sound = QLabel(c2)
        self._lbl_sec_sound.setObjectName("npSectionTitle")
        g2.addWidget(self._lbl_sec_sound, 0, 0, 1, 2)

        self._lbl_sound_pack = QLabel(c2)
        self._cmb_sound_pack = QComboBox(c2)
        self._cmb_sound_pack.addItem("", "calm")
        self._cmb_sound_pack.addItem("", "warm")
        self._cmb_sound_pack.addItem("", "digital")
        self._cmb_sound_pack.currentIndexChanged.connect(self._on_sound_settings_changed)
        g2.addWidget(self._lbl_sound_pack, 1, 0)
        g2.addWidget(self._cmb_sound_pack, 1, 1)

        self._lbl_volume = QLabel(c2)
        vol_box = QHBoxLayout()
        self._sld_volume = QSlider(Qt.Orientation.Horizontal, c2)
        self._sld_volume.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._sld_volume.setRange(0, 100)
        self._sld_volume.valueChanged.connect(self._on_sound_settings_changed)
        self._lbl_volume_val = QLabel("80%", c2)
        self._lbl_volume_val.setObjectName("npValue")
        vol_box.addWidget(self._sld_volume, 1)
        vol_box.addWidget(self._lbl_volume_val)
        g2.addWidget(self._lbl_volume, 2, 0)
        g2.addLayout(vol_box, 2, 1)

        self._lbl_mute = QLabel(c2)
        self._sw_mute = ToggleSwitch(self._palette, c2)
        self._sw_mute.toggled.connect(self._on_sound_settings_changed)
        g2.addWidget(self._lbl_mute, 3, 0)
        g2.addWidget(self._sw_mute, 3, 1, Qt.AlignmentFlag.AlignRight)

        test_row = QHBoxLayout()
        self._btn_test_focus = QPushButton(c2)
        self._btn_test_focus.setObjectName("npSmall")
        self._btn_test_focus.clicked.connect(lambda: self.audio.play("focus_done", ignore_mute=True))
        self._btn_test_break = QPushButton(c2)
        self._btn_test_break.setObjectName("npSmall")
        self._btn_test_break.clicked.connect(lambda: self.audio.play("break_done", ignore_mute=True))
        test_row.addWidget(self._btn_test_focus)
        test_row.addWidget(self._btn_test_break)
        g2.addLayout(test_row, 4, 0, 1, 2)

        imp_row = QHBoxLayout()
        self._btn_imp_focus = QPushButton(c2)
        self._btn_imp_focus.setObjectName("npSecondary")
        self._btn_imp_focus.clicked.connect(lambda: self._import_sound("focus"))
        self._btn_imp_break = QPushButton(c2)
        self._btn_imp_break.setObjectName("npSecondary")
        self._btn_imp_break.clicked.connect(lambda: self._import_sound("break"))
        self._btn_clear_sound = QPushButton(c2)
        self._btn_clear_sound.setObjectName("npSecondary")
        self._btn_clear_sound.clicked.connect(self._clear_custom_sounds)
        imp_row.addWidget(self._btn_imp_focus)
        imp_row.addWidget(self._btn_imp_break)
        imp_row.addWidget(self._btn_clear_sound)
        g2.addLayout(imp_row, 5, 0, 1, 2)

        self._lbl_notif_en = QLabel(c2)
        self._sw_notif = ToggleSwitch(self._palette, c2)
        self._sw_notif.toggled.connect(self._on_sound_settings_changed)
        g2.addWidget(self._lbl_notif_en, 6, 0)
        g2.addWidget(self._sw_notif, 6, 1, Qt.AlignmentFlag.AlignRight)

        notif_row = QHBoxLayout()
        self._lbl_notif_status = QLabel(c2)
        self._lbl_notif_status.setObjectName("npCaption")
        self._btn_test_notif = QPushButton(c2)
        self._btn_test_notif.setObjectName("npSmall")
        self._btn_test_notif.clicked.connect(self.test_notification_requested.emit)
        notif_row.addWidget(self._lbl_notif_status, 1)
        notif_row.addWidget(self._btn_test_notif)
        g2.addLayout(notif_row, 7, 0, 1, 2)

        root.addWidget(c2)

        # Card 3: System, Appearance & Language
        c3 = QFrame(content)
        c3.setObjectName("npCard")
        g3 = QGridLayout(c3)
        g3.setContentsMargins(20, 18, 20, 18)
        g3.setSpacing(12)

        self._lbl_sec_sys = QLabel(c3)
        self._lbl_sec_sys.setObjectName("npSectionTitle")
        g3.addWidget(self._lbl_sec_sys, 0, 0, 1, 2)

        self._lbl_lang = QLabel(c3)
        self._cmb_lang = QComboBox(c3)
        self._cmb_lang.addItem("العربية", "ar")
        self._cmb_lang.addItem("English", "en")
        self._cmb_lang.currentIndexChanged.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_lang, 1, 0)
        g3.addWidget(self._cmb_lang, 1, 1)

        self._lbl_accent = QLabel(c3)
        self._cmb_accent = QComboBox(c3)
        self._cmb_accent.addItem("", "violet")
        self._cmb_accent.addItem("", "indigo")
        self._cmb_accent.addItem("", "teal")
        self._cmb_accent.addItem("", "rose")
        self._cmb_accent.currentIndexChanged.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_accent, 2, 0)
        g3.addWidget(self._cmb_accent, 2, 1)

        self._lbl_motion_lvl = QLabel(c3)
        self._cmb_motion_lvl = QComboBox(c3)
        self._cmb_motion_lvl.addItem("", "off")
        self._cmb_motion_lvl.addItem("", "calm")
        self._cmb_motion_lvl.addItem("", "lively")
        self._cmb_motion_lvl.currentIndexChanged.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_motion_lvl, 3, 0)
        g3.addWidget(self._cmb_motion_lvl, 3, 1)

        self._lbl_celebrate = QLabel(c3)
        self._sw_celebrate = ToggleSwitch(self._palette, c3)
        self._sw_celebrate.toggled.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_celebrate, 4, 0)
        g3.addWidget(self._sw_celebrate, 4, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_close_tray = QLabel(c3)
        self._sw_close_tray = ToggleSwitch(self._palette, c3)
        self._sw_close_tray.toggled.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_close_tray, 5, 0)
        g3.addWidget(self._sw_close_tray, 5, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_pause_sleep = QLabel(c3)
        self._sw_pause_sleep = ToggleSwitch(self._palette, c3)
        self._sw_pause_sleep.toggled.connect(self._on_system_settings_changed)
        g3.addWidget(self._lbl_pause_sleep, 6, 0)
        g3.addWidget(self._sw_pause_sleep, 6, 1, Qt.AlignmentFlag.AlignRight)

        root.addWidget(c3)
        root.addStretch()
        return scroll

    # --- Page 2: Floating Counter Settings ---
    def _build_floating_page(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(16)

        card = QFrame(content)
        card.setObjectName("npCard")
        g = QGridLayout(card)
        g.setContentsMargins(20, 18, 20, 18)
        g.setSpacing(14)

        self._lbl_f_shape = QLabel(card)
        self._cmb_f_shape = QComboBox(card)
        self._cmb_f_shape.addItem("", FloatingShape.BAR.value)
        self._cmb_f_shape.addItem("", FloatingShape.CIRCLE.value)
        self._cmb_f_shape.addItem("", FloatingShape.COMPACT.value)
        self._cmb_f_shape.currentIndexChanged.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_shape, 0, 0)
        g.addWidget(self._cmb_f_shape, 0, 1)

        self._lbl_f_size = QLabel(card)
        f_sz_box = QHBoxLayout()
        self._sld_f_size = QSlider(Qt.Orientation.Horizontal, card)
        self._sld_f_size.setRange(65, 160)
        self._sld_f_size.setValue(self.settings.floating_scale)
        self._sld_f_size.valueChanged.connect(self._on_floating_settings_changed)
        self._lbl_f_size_val = QLabel("100%", card)
        self._lbl_f_size_val.setObjectName("npValue")
        f_sz_box.addWidget(self._sld_f_size, 1)
        f_sz_box.addWidget(self._lbl_f_size_val)
        g.addWidget(self._lbl_f_size, 1, 0)
        g.addLayout(f_sz_box, 1, 1)

        self._lbl_f_top = QLabel(card)
        self._sw_f_top = ToggleSwitch(self._palette, card)
        self._sw_f_top.toggled.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_top, 2, 0)
        g.addWidget(self._sw_f_top, 2, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_f_hover = QLabel(card)
        self._sw_f_hover = ToggleSwitch(self._palette, card)
        self._sw_f_hover.toggled.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_hover, 3, 0)
        g.addWidget(self._sw_f_hover, 3, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_f_lock = QLabel(card)
        self._sw_f_lock = ToggleSwitch(self._palette, card)
        self._sw_f_lock.toggled.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_lock, 4, 0)
        g.addWidget(self._sw_f_lock, 4, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_f_snap = QLabel(card)
        self._sw_f_snap = ToggleSwitch(self._palette, card)
        self._sw_f_snap.toggled.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_snap, 5, 0)
        g.addWidget(self._sw_f_snap, 5, 1, Qt.AlignmentFlag.AlignRight)

        self._lbl_f_ct = QLabel(card)
        self._lbl_f_ct.setWordWrap(True)
        self._sw_f_ct = ToggleSwitch(self._palette, card)
        self._sw_f_ct.toggled.connect(self._on_floating_settings_changed)
        g.addWidget(self._lbl_f_ct, 6, 0)
        g.addWidget(self._sw_f_ct, 6, 1, Qt.AlignmentFlag.AlignRight)

        self._btn_f_recenter = QPushButton(card)
        self._btn_f_recenter.setObjectName("npSecondary")
        self._btn_f_recenter.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_f_recenter.clicked.connect(self.floating_recenter_requested.emit)
        g.addWidget(self._btn_f_recenter, 7, 0, 1, 2)

        self._lbl_f_note = QLabel(card)
        self._lbl_f_note.setObjectName("npCaption")
        self._lbl_f_note.setWordWrap(True)
        g.addWidget(self._lbl_f_note, 8, 0, 1, 2)

        root.addWidget(card)
        root.addStretch()
        return scroll

    def _add_switch_row(self, parent_layout: QVBoxLayout, parent: QWidget) -> tuple[ToggleSwitch, QLabel]:
        row = QHBoxLayout()
        lbl = QLabel(parent)
        sw = ToggleSwitch(self._palette, parent)
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(sw)
        parent_layout.addLayout(row)
        return sw, lbl

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Space"), self, activated=self._space_shortcut)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self.engine.skip)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self._on_reset_clicked)

    def _space_shortcut(self) -> None:
        if self._goal_input.hasFocus():
            return
        if self._stack.currentIndex() == 0:
            self._on_primary_clicked()

    def switch_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 3:
            self._history_view.refresh()

    # --- Theme & i18n ---
    def apply_theme_and_language(self) -> None:
        self._palette = resolve_palette(self.settings.theme, self.settings.accent_preset)
        is_rtl = self.settings.language == "ar"
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if is_rtl else Qt.LayoutDirection.LeftToRight
        )
        self.setStyleSheet(build_qss(self._palette))
        set_windows_titlebar_dark(self, self._palette.is_dark)

        self._dial.set_palette(self._palette)
        self._dial.set_motion(self.settings.motion_enabled, self.settings.motion_level)
        self._preview_stage.set_palette(self._palette)
        self._history_view.set_palette(self._palette)

        for sw in (
            self._sw_motion,
            self._sw_visible,
            self._sw_transparent,
            self._sw_lbreak_en,
            self._sw_auto_break,
            self._sw_auto_focus,
            self._sw_daily_lim,
            self._sw_mute,
            self._sw_notif,
            self._sw_celebrate,
            self._sw_close_tray,
            self._sw_pause_sleep,
            self._sw_f_top,
            self._sw_f_hover,
            self._sw_f_lock,
            self._sw_f_snap,
            self._sw_f_ct,
        ):
            sw.set_palette(self._palette)

        self._retranslate()
        self.update_timer_state(self.engine.snapshot())

    def _retranslate(self) -> None:
        lang = self.settings.language
        self.setWindowTitle(tr(lang, "app_name"))
        self._brand_lbl.setText(tr(lang, "app_name"))
        self._top_note_lbl.setText(tr(lang, "top_note"))

        tab_keys = ("tab_focus", "tab_time", "tab_floating", "tab_history")
        for btn, key in zip(self._nav_buttons, tab_keys):
            btn.setText(tr(lang, key))

        self._goal_prefix_lbl.setText(tr(lang, "goal_prefix"))
        self._goal_input.setPlaceholderText(tr(lang, "goal_placeholder"))
        self._btn_skip.setText(tr(lang, "btn_skip"))
        self._btn_reset.setText(tr(lang, "btn_reset"))

        self._side_title.setText(tr(lang, "side_title"))
        self._side_caption.setText(tr(lang, "side_caption"))
        self._lbl_theme.setText(tr(lang, "lbl_theme"))
        self._cmb_theme.setItemText(0, tr(lang, "theme_system"))
        self._cmb_theme.setItemText(1, tr(lang, "theme_dark"))
        self._cmb_theme.setItemText(2, tr(lang, "theme_light"))
        self._lbl_motion.setText(tr(lang, "lbl_calm_motion"))
        self._lbl_float_title.setText(tr(lang, "lbl_floating_title"))
        self._lbl_float_caption.setText(tr(lang, "lbl_floating_caption"))
        self._lbl_visible.setText(tr(lang, "lbl_show_floating"))
        self._lbl_transparent.setText(tr(lang, "lbl_transparent_bg"))
        self._lbl_opacity.setText(tr(lang, "lbl_bg_opacity"))
        self._lbl_side_size.setText(tr(lang, "lbl_float_size"))
        self._lbl_opacity_hint.setText(tr(lang, "lbl_opacity_hint"))
        self._lbl_preview_title.setText(tr(lang, "preview_title"))
        self._lbl_preview_sync.setText(tr(lang, "preview_sync"))

        # Time & alerts tab
        self._lbl_sec_dur.setText(tr(lang, "time_section_durations"))
        self._lbl_focus_min.setText(tr(lang, "time_focus_min"))
        self._lbl_sbreak_min.setText(tr(lang, "time_short_break_min"))
        self._lbl_lbreak_en.setText(tr(lang, "time_long_break_enable"))
        self._lbl_lbreak_min.setText(tr(lang, "time_long_break_min"))
        self._lbl_lbreak_int.setText(tr(lang, "time_long_break_interval"))
        self._btn_apply_now.setText(tr(lang, "time_apply_now"))
        self._lbl_auto_break.setText(tr(lang, "time_auto_break"))
        self._lbl_auto_focus.setText(tr(lang, "time_auto_focus"))
        self._lbl_daily_lim_en.setText(tr(lang, "time_daily_limit_enable"))
        self._lbl_daily_lim_cnt.setText(tr(lang, "time_daily_limit_count"))
        self._lbl_count_dir.setText(tr(lang, "lbl_count_dir"))
        self._cmb_count_dir.setItemText(0, tr(lang, "count_down"))
        self._cmb_count_dir.setItemText(1, tr(lang, "count_up"))

        self._lbl_sec_sound.setText(tr(lang, "sound_section"))
        self._lbl_sound_pack.setText(tr(lang, "sound_pack"))
        self._cmb_sound_pack.setItemText(0, tr(lang, "pack_calm"))
        self._cmb_sound_pack.setItemText(1, tr(lang, "pack_warm"))
        self._cmb_sound_pack.setItemText(2, tr(lang, "pack_digital"))
        self._lbl_volume.setText(tr(lang, "sound_volume"))
        self._lbl_mute.setText(tr(lang, "sound_mute"))
        self._btn_test_focus.setText(tr(lang, "sound_test_focus"))
        self._btn_test_break.setText(tr(lang, "sound_test_break"))
        self._btn_imp_focus.setText(tr(lang, "sound_import_focus"))
        self._btn_imp_break.setText(tr(lang, "sound_import_break"))
        self._btn_clear_sound.setText(tr(lang, "sound_clear_custom"))
        self._lbl_notif_en.setText(tr(lang, "notif_enable"))
        self._lbl_notif_status.setText(
            tr(lang, "notif_available" if self._notifications_available else "notif_unavailable")
        )
        self._btn_test_notif.setText(tr(lang, "notif_test"))

        self._lbl_sec_sys.setText(tr(lang, "system_section"))
        self._lbl_lang.setText(tr(lang, "lbl_language"))
        self._lbl_accent.setText(tr(lang, "lbl_accent"))
        self._cmb_accent.setItemText(0, tr(lang, "accent_violet"))
        self._cmb_accent.setItemText(1, tr(lang, "accent_indigo"))
        self._cmb_accent.setItemText(2, tr(lang, "accent_teal"))
        self._cmb_accent.setItemText(3, tr(lang, "accent_rose"))
        self._lbl_motion_lvl.setText(tr(lang, "lbl_motion_level"))
        self._cmb_motion_lvl.setItemText(0, tr(lang, "motion_off"))
        self._cmb_motion_lvl.setItemText(1, tr(lang, "motion_calm"))
        self._cmb_motion_lvl.setItemText(2, tr(lang, "motion_lively"))
        self._lbl_celebrate.setText(tr(lang, "lbl_celebration"))
        self._lbl_close_tray.setText(tr(lang, "lbl_close_to_tray"))
        self._lbl_pause_sleep.setText(tr(lang, "lbl_pause_on_sleep"))

        # Floating tab
        self._lbl_f_shape.setText(tr(lang, "float_shape"))
        self._lbl_f_size.setText(tr(lang, "lbl_float_size"))
        self._cmb_f_shape.setItemText(0, tr(lang, "shape_bar"))
        self._cmb_f_shape.setItemText(1, tr(lang, "shape_circle"))
        self._cmb_f_shape.setItemText(2, tr(lang, "shape_compact"))
        self._lbl_f_top.setText(tr(lang, "float_always_on_top"))
        self._lbl_f_hover.setText(tr(lang, "float_hover_opaque"))
        self._lbl_f_lock.setText(tr(lang, "float_lock"))
        self._lbl_f_snap.setText(tr(lang, "float_snap"))
        self._lbl_f_ct.setText(tr(lang, "float_click_through"))
        self._btn_f_recenter.setText(tr(lang, "float_recenter"))
        self._lbl_f_note.setText(tr(lang, "float_note"))

        self._history_view.retranslate()

    def sync_controls_from_settings(self) -> None:
        self._syncing_controls = True
        try:
            self._set_combo_by_data(self._cmb_theme, self.settings.theme)
            self._sw_motion.setChecked(self.settings.motion_enabled)
            self._sw_visible.setChecked(self.settings.floating_visible)
            self._sw_transparent.setChecked(self.settings.floating_transparent)
            self._sld_opacity.setEnabled(self.settings.floating_transparent)
            self._sld_opacity.setValue(self.settings.floating_opacity)
            shown_op = self.settings.floating_opacity if self.settings.floating_transparent else 100
            self._lbl_opacity_val.setText(f"{shown_op}%")
            self._sld_side_size.setValue(self.settings.floating_scale)
            self._lbl_side_size_val.setText(f"{self.settings.floating_scale}%")

            self._spn_focus.setValue(self.settings.focus_minutes)
            self._spn_sbreak.setValue(self.settings.short_break_minutes)
            self._sw_lbreak_en.setChecked(self.settings.long_break_enabled)
            self._spn_lbreak.setValue(self.settings.long_break_minutes)
            self._spn_lbreak.setEnabled(self.settings.long_break_enabled)
            self._spn_lbreak_int.setValue(self.settings.long_break_interval)
            self._spn_lbreak_int.setEnabled(self.settings.long_break_enabled)
            self._sw_auto_break.setChecked(self.settings.auto_start_break)
            self._sw_auto_focus.setChecked(self.settings.auto_start_focus)
            self._sw_daily_lim.setChecked(self.settings.daily_limit_enabled)
            self._spn_daily_lim.setValue(self.settings.daily_limit_sessions)
            self._spn_daily_lim.setEnabled(self.settings.daily_limit_enabled)
            self._set_combo_by_data(self._cmb_count_dir, self.settings.count_direction)

            self._set_combo_by_data(self._cmb_sound_pack, self.settings.sound_pack)
            self._sld_volume.setValue(self.settings.sound_volume)
            self._lbl_volume_val.setText(f"{self.settings.sound_volume}%")
            self._sw_mute.setChecked(not self.settings.sound_muted)
            self._sw_notif.setChecked(self.settings.notifications_enabled)

            self._set_combo_by_data(self._cmb_lang, self.settings.language)
            self._set_combo_by_data(self._cmb_accent, self.settings.accent_preset)
            self._set_combo_by_data(self._cmb_motion_lvl, self.settings.motion_level)
            self._sw_celebrate.setChecked(self.settings.celebration_enabled)
            self._sw_close_tray.setChecked(self.settings.close_to_tray)
            self._sw_pause_sleep.setChecked(self.settings.pause_on_sleep)

            self._set_combo_by_data(self._cmb_f_shape, self.settings.floating_shape)
            self._sld_f_size.setValue(self.settings.floating_scale)
            self._lbl_f_size_val.setText(f"{self.settings.floating_scale}%")
            self._sw_f_top.setChecked(self.settings.floating_always_on_top)
            self._sw_f_hover.setChecked(self.settings.floating_hover_opaque)
            self._sw_f_lock.setChecked(self.settings.floating_locked)
            self._sw_f_snap.setChecked(self.settings.floating_snap_edges)
            self._sw_f_ct.setChecked(self.settings.floating_click_through)
        finally:
            self._syncing_controls = False

    @staticmethod
    def _set_combo_by_data(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # --- Timer State Updates ---
    def update_timer_state(self, snap: TimerSnapshot) -> None:
        lang = self.settings.language
        is_break = snap.phase != Phase.FOCUS

        phase_key = (
            "phase_focus"
            if snap.phase == Phase.FOCUS
            else ("phase_long_break" if snap.phase == Phase.LONG_BREAK else "phase_short_break")
        )
        title_key = (
            "title_focus"
            if snap.phase == Phase.FOCUS
            else ("title_long_break" if snap.phase == Phase.LONG_BREAK else "title_break")
        )
        phase_text = tr(lang, phase_key)
        self._phase_eyebrow.setText(phase_text)
        self._phase_eyebrow.setProperty("isBreak", is_break)
        self._phase_eyebrow.style().unpolish(self._phase_eyebrow)
        self._phase_eyebrow.style().polish(self._phase_eyebrow)
        self._phase_title.setText(tr(lang, title_key))

        if snap.status == TimerStatus.RUNNING:
            status_text = tr(lang, "status_running_break" if is_break else "status_running_focus")
            primary_text = tr(lang, "btn_pause")
            float_btn_text = tr(lang, "float_pause")
        elif snap.status == TimerStatus.PAUSED:
            status_text = tr(lang, "status_paused")
            primary_text = tr(lang, "btn_resume")
            float_btn_text = tr(lang, "float_start")
        else:
            status_text = tr(lang, "status_ready")
            primary_text = tr(lang, "btn_start_break" if is_break else "btn_start_focus")
            float_btn_text = tr(lang, "float_start")

        self._btn_primary.setText(primary_text)
        self._btn_primary.setProperty("isBreak", is_break)
        self._btn_primary.style().unpolish(self._btn_primary)
        self._btn_primary.style().polish(self._btn_primary)
        self._btn_reset.setVisible(snap.has_progress or snap.status != TimerStatus.READY)

        self._dial.update_state(
            time_text=snap.formatted_time,
            status_text=status_text,
            progress=snap.progress_ratio,
            is_break=is_break,
            completed_today=snap.daily_completed,
        )

        # Cycle dots
        self._cycle_lbl.setText(
            tr(
                lang,
                "cycle_label",
                focus=self.settings.focus_minutes,
                brk=self.settings.short_break_minutes,
            )
        )
        self._session_lbl.setText(tr(lang, "session_num", n=snap.session_number))
        active_dots = max(1, (snap.completed_in_cycle % 4) + (1 if snap.phase == Phase.FOCUS else 0))
        for i, dot in enumerate(self._cycle_dots):
            color = self._palette.accent if i < active_dots else self._palette.line
            dot.setStyleSheet(f"background-color: {color}; border-radius: 3px;")

        # Sync preview stage
        self._preview_stage.update_preview(
            time_text=snap.formatted_time,
            phase_text=phase_text,
            btn_text=float_btn_text,
            hidden_text=tr(lang, "preview_hidden"),
            visible=self.settings.floating_visible,
            transparent=self.settings.floating_transparent,
            opacity=self.settings.floating_opacity,
            is_break=is_break,
        )

    def trigger_celebration(self) -> None:
        self._dial.trigger_celebration(self.settings.celebration_enabled)

    def show_sleep_banner(self) -> None:
        self._sleep_banner.setText(tr(self.settings.language, "sleep_resumed_banner"))
        self._sleep_banner.setVisible(True)

    def refresh_history(self) -> None:
        self._history_view.refresh()

    # --- Control Handlers ---
    def _on_primary_clicked(self) -> None:
        self._sleep_banner.setVisible(False)
        self.engine.toggle()

    def _on_goal_edited(self) -> None:
        self.engine.set_goal(self._goal_input.text())
        self.storage.save_settings(self.settings)

    def _on_reset_clicked(self) -> None:
        snap = self.engine.snapshot()
        if snap.has_progress:
            lang = self.settings.language
            ans = QMessageBox.question(
                self,
                tr(lang, "confirm_reset_title"),
                tr(lang, "confirm_reset_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._sleep_banner.setVisible(False)
        self.engine.reset()

    def _on_side_controls_changed(self) -> None:
        if self._syncing_controls:
            return
        self.settings.theme = str(self._cmb_theme.currentData())
        self.settings.motion_enabled = self._sw_motion.isChecked()
        self.settings.floating_visible = self._sw_visible.isChecked()
        self.settings.floating_transparent = self._sw_transparent.isChecked()
        self.settings.floating_opacity = self._sld_opacity.value()
        self.settings.floating_scale = self._sld_side_size.value()

        self._sld_opacity.setEnabled(self.settings.floating_transparent)
        shown_op = self.settings.floating_opacity if self.settings.floating_transparent else 100
        self._lbl_opacity_val.setText(f"{shown_op}%")
        self._lbl_side_size_val.setText(f"{self.settings.floating_scale}%")
        self._syncing_controls = True
        self._sld_f_size.setValue(self.settings.floating_scale)
        self._lbl_f_size_val.setText(f"{self.settings.floating_scale}%")
        self._syncing_controls = False

        self.storage.save_settings(self.settings)
        self.apply_theme_and_language()
        self.settings_changed.emit()

    def _on_time_settings_changed(self) -> None:
        if self._syncing_controls:
            return
        self.engine.update_duration_setting(Phase.FOCUS, self._spn_focus.value(), apply_now=False)
        self.engine.update_duration_setting(Phase.SHORT_BREAK, self._spn_sbreak.value(), apply_now=False)
        self.engine.update_duration_setting(Phase.LONG_BREAK, self._spn_lbreak.value(), apply_now=False)
        self.settings.long_break_enabled = self._sw_lbreak_en.isChecked()
        self.settings.long_break_interval = self._spn_lbreak_int.value()
        self.settings.auto_start_break = self._sw_auto_break.isChecked()
        self.settings.auto_start_focus = self._sw_auto_focus.isChecked()
        self.settings.daily_limit_enabled = self._sw_daily_lim.isChecked()
        self.settings.daily_limit_sessions = self._spn_daily_lim.value()
        self.settings.count_direction = str(self._cmb_count_dir.currentData())

        self._spn_lbreak.setEnabled(self.settings.long_break_enabled)
        self._spn_lbreak_int.setEnabled(self.settings.long_break_enabled)
        self._spn_daily_lim.setEnabled(self.settings.daily_limit_enabled)

        self.storage.save_settings(self.settings)
        self.update_timer_state(self.engine.snapshot())
        self.settings_changed.emit()

    def _on_sound_settings_changed(self) -> None:
        if self._syncing_controls:
            return
        self.settings.sound_pack = str(self._cmb_sound_pack.currentData())
        self.settings.sound_volume = self._sld_volume.value()
        self._lbl_volume_val.setText(f"{self.settings.sound_volume}%")
        self.settings.sound_muted = not self._sw_mute.isChecked()
        self.settings.notifications_enabled = self._sw_notif.isChecked()
        self.storage.save_settings(self.settings)
        self.settings_changed.emit()

    def _on_system_settings_changed(self) -> None:
        if self._syncing_controls:
            return
        self.settings.language = str(self._cmb_lang.currentData())
        self.settings.accent_preset = str(self._cmb_accent.currentData())
        self.settings.motion_level = str(self._cmb_motion_lvl.currentData())
        self.settings.celebration_enabled = self._sw_celebrate.isChecked()
        self.settings.close_to_tray = self._sw_close_tray.isChecked()
        self.settings.pause_on_sleep = self._sw_pause_sleep.isChecked()
        self.storage.save_settings(self.settings)
        self.apply_theme_and_language()
        self.settings_changed.emit()

    def _on_floating_settings_changed(self) -> None:
        if self._syncing_controls:
            return
        self.settings.floating_shape = str(self._cmb_f_shape.currentData())
        self.settings.floating_scale = self._sld_f_size.value()
        self._lbl_f_size_val.setText(f"{self.settings.floating_scale}%")
        self._syncing_controls = True
        self._sld_side_size.setValue(self.settings.floating_scale)
        self._lbl_side_size_val.setText(f"{self.settings.floating_scale}%")
        self._syncing_controls = False
        self.settings.floating_always_on_top = self._sw_f_top.isChecked()
        self.settings.floating_hover_opaque = self._sw_f_hover.isChecked()
        self.settings.floating_locked = self._sw_f_lock.isChecked()
        self.settings.floating_snap_edges = self._sw_f_snap.isChecked()
        self.settings.floating_click_through = self._sw_f_ct.isChecked()
        self.storage.save_settings(self.settings)
        self.settings_changed.emit()

    def _import_sound(self, which: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr(self.settings.language, "sound_import_focus" if which == "focus" else "sound_import_break"),
            "",
            "WAV Audio (*.wav)",
        )
        if not path:
            return
        if which == "focus":
            self.settings.focus_sound_custom = path
            self.audio.play("focus_done", ignore_mute=True)
        else:
            self.settings.break_sound_custom = path
            self.audio.play("break_done", ignore_mute=True)
        self.storage.save_settings(self.settings)

    def _clear_custom_sounds(self) -> None:
        self.settings.focus_sound_custom = ""
        self.settings.break_sound_custom = ""
        self.storage.save_settings(self.settings)

    def _apply_suggested_focus(self, minutes: int) -> None:
        self.engine.update_duration_setting(Phase.FOCUS, minutes, apply_now=False)
        self.storage.save_settings(self.settings)
        self.sync_controls_from_settings()
        self.switch_tab(0)

    def _on_history_changed(self) -> None:
        self.update_timer_state(self.engine.snapshot())

    def prepare_force_quit(self) -> None:
        self._force_quit = True

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._force_quit and self.settings.close_to_tray:
            event.ignore()
            self.hide()
            if not self.settings.close_to_tray_notified:
                self.settings.close_to_tray_notified = True
                self.storage.save_settings(self.settings)
                if self._on_close_to_tray_notice:
                    self._on_close_to_tray_notice()
            return
        self.quit_requested.emit()
        event.accept()
