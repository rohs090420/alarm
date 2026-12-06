"""알람 추가/수정 창."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..controller import AlarmController
from ..core.models import AUTO_STOP_CHOICES, SNOOZE_MAX_CHOICES, SNOOZE_MINUTE_CHOICES, Alarm
from ..services.audio import AudioEngine
from .widgets import DaySelector, TimePicker, fill_combo, make_button, make_label

AUDIO_FILTER = "MP3 파일 (*.mp3);;오디오 파일 (*.mp3 *.wav *.ogg);;모든 파일 (*.*)"


class AlarmEditor(QDialog):
    _last_dir = ""

    def __init__(
        self,
        controller: AlarmController,
        audio: AudioEngine,
        alarm: Alarm | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.audio = audio
        self.is_new = alarm is None
        self.alarm = alarm.copy() if alarm is not None else controller.new_alarm_template()
        self.deleted = False
        self._sound_source: Path | None = None  # 이번에 새로 고른 파일 (저장 시 데이터 폴더로 복사)
        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(300)
        self._preview_timer.timeout.connect(self._check_preview)

        self.setWindowTitle("알람 추가" if self.is_new else "알람 수정")
        self.setModal(True)
        self.resize(540, 820)
        self.setMinimumWidth(500)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        form = QVBoxLayout(body)
        form.setContentsMargins(24, 12, 24, 8)
        form.setSpacing(8)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        a = self.alarm
        use_24h = controller.settings.use_24h

        # 시간
        self.time_picker = TimePicker(use_24h)
        self.time_picker.set_time(a.hour, a.minute)
        form.addWidget(self.time_picker)

        # 이름
        self.label_edit = QLineEdit(a.label)
        self.label_edit.setPlaceholderText("알람 이름 (예: 기상, 약 먹기)")
        self.label_edit.setMaxLength(60)
        form.addWidget(self.label_edit)

        # 반복
        form.addWidget(make_label("반복", "section"))
        self.days = DaySelector()
        self.days.set_days(a.repeat_days)
        form.addWidget(self.days)
        self.repeat_hint = make_label("", "hint", wrap=True)
        form.addWidget(self.repeat_hint)

        date_row = QHBoxLayout()
        self.date_check = QCheckBox("특정 날짜에 한 번만 울림")
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy년 M월 d일 (ddd)")
        self.date_edit.setMinimumDate(QDate.currentDate().addYears(-1))
        initial = a.date or controller.clock().date()
        self.date_edit.setDate(QDate(initial.year, initial.month, initial.day))
        self.date_check.setChecked(a.date is not None)
        date_row.addWidget(self.date_check)
        date_row.addWidget(self.date_edit, 1)
        form.addLayout(date_row)

        # 알람음
        form.addWidget(make_label("알람음", "section"))
        sound_row = QHBoxLayout()
        self.sound_label = make_label("", wrap=True)
        sound_row.addWidget(self.sound_label, 1)
        self.choose_btn = make_button("파일 선택…")
        self.preview_btn = make_button("▶ 미리듣기")
        self.default_btn = make_button("기본음", "ghost", "내장 기본 알람음으로 되돌립니다")
        sound_row.addWidget(self.choose_btn)
        sound_row.addWidget(self.preview_btn)
        sound_row.addWidget(self.default_btn)
        form.addLayout(sound_row)
        self.sound_warning = make_label("", "warning", wrap=True)
        form.addWidget(self.sound_warning)

        vol_row = QHBoxLayout()
        vol_row.addWidget(make_label("볼륨"))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(a.volume)
        self.volume_value = make_label(f"{a.volume}%", "dim")
        self.volume_value.setMinimumWidth(42)
        vol_row.addWidget(self.volume, 1)
        vol_row.addWidget(self.volume_value)
        form.addLayout(vol_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.fade_check = QCheckBox("점점 크게 (페이드 인)")
        self.fade_check.setChecked(a.fade_in)
        self.fade_seconds = QSpinBox()
        self.fade_seconds.setRange(5, 300)
        self.fade_seconds.setSuffix(" 초 동안")
        self.fade_seconds.setValue(a.fade_in_seconds)
        grid.addWidget(self.fade_check, 0, 0)
        grid.addWidget(self.fade_seconds, 0, 1)
        self.loop_check = QCheckBox("mp3 반복 재생")
        self.loop_check.setChecked(a.loop_sound)
        self.loop_check.setToolTip("끄면 mp3 를 한 번만 재생합니다")
        grid.addWidget(self.loop_check, 1, 0)
        stop_row = QHBoxLayout()
        stop_row.addWidget(make_label("자동 정지", "dim"))
        self.auto_stop = QComboBox()
        fill_combo(self.auto_stop, AUTO_STOP_CHOICES, a.auto_stop_minutes, lambda v: "끌 때까지" if v == 0 else f"{v}분 후")
        stop_row.addWidget(self.auto_stop, 1)
        grid.addLayout(stop_row, 1, 1)
        grid.setColumnStretch(1, 1)
        form.addLayout(grid)

        # 스누즈
        form.addWidget(make_label("스누즈", "section"))
        snooze_row = QHBoxLayout()
        self.snooze_check = QCheckBox("스누즈 사용")
        self.snooze_check.setChecked(a.snooze_enabled)
        self.snooze_minutes = QComboBox()
        fill_combo(self.snooze_minutes, SNOOZE_MINUTE_CHOICES, a.snooze_minutes, lambda v: f"{v}분 간격")
        self.snooze_max = QComboBox()
        fill_combo(self.snooze_max, SNOOZE_MAX_CHOICES, a.snooze_max, lambda v: "무제한" if v == 0 else f"최대 {v}회")
        snooze_row.addWidget(self.snooze_check)
        snooze_row.addWidget(self.snooze_minutes, 1)
        snooze_row.addWidget(self.snooze_max, 1)
        form.addLayout(snooze_row)

        # 휴일
        form.addWidget(make_label("휴일", "section"))
        self.skip_public = QCheckBox("공휴일에는 울리지 않기")
        self.skip_public.setChecked(a.skip_public_holidays)
        self.skip_custom = QCheckBox("내 휴일(캘린더에 등록한 날)에는 울리지 않기")
        self.skip_custom.setChecked(a.skip_custom_holidays)
        form.addWidget(self.skip_public)
        form.addWidget(self.skip_custom)
        self.holiday_hint = make_label("", "hint", wrap=True)
        form.addWidget(self.holiday_hint)
        form.addStretch(1)

        # 하단 버튼
        buttons = QHBoxLayout()
        buttons.setContentsMargins(24, 10, 24, 18)
        if not self.is_new:
            delete_btn = make_button("삭제", "danger")
            delete_btn.clicked.connect(self._delete)
            buttons.addWidget(delete_btn)
        buttons.addStretch(1)
        cancel = make_button("취소")
        cancel.clicked.connect(self.reject)
        save = make_button("저장", "primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        outer.addLayout(buttons)

        # 연결
        self.days.changed.connect(self._sync)
        self.date_check.toggled.connect(self._sync)
        self.fade_check.toggled.connect(self._sync)
        self.snooze_check.toggled.connect(self._sync)
        self.volume.valueChanged.connect(self._volume_changed)
        self.choose_btn.clicked.connect(self._choose_file)
        self.preview_btn.clicked.connect(self._toggle_preview)
        self.default_btn.clicked.connect(self._use_default_sound)
        self._sync()
        self._update_sound_label()
        self.label_edit.setFocus()

    # ----- 상태 동기화 -----
    def _sync(self) -> None:
        dated = self.date_check.isChecked()
        self.date_edit.setEnabled(dated)
        self.days.setEnabled(not dated)
        repeating = bool(self.days.days()) and not dated
        if dated:
            self.repeat_hint.setText("지정한 날짜에 한 번 울린 뒤 자동으로 꺼집니다.")
        elif repeating:
            self.repeat_hint.setText("선택한 요일마다 울립니다.")
        else:
            self.repeat_hint.setText("요일을 선택하지 않으면 한 번만 울리고, 울린 뒤 자동으로 꺼집니다.")
        self.skip_public.setEnabled(repeating)
        self.skip_custom.setEnabled(repeating)
        self.holiday_hint.setText(
            "요일 반복 알람에만 적용됩니다. 건너뛴 날은 다음 울릴 날짜로 넘어갑니다."
            if repeating
            else "휴일 제외는 요일 반복 알람에만 적용됩니다. 한 번만 울리는 알람과 스누즈는 휴일에도 울립니다."
        )
        self.fade_seconds.setEnabled(self.fade_check.isChecked())
        self.snooze_minutes.setEnabled(self.snooze_check.isChecked())
        self.snooze_max.setEnabled(self.snooze_check.isChecked())

    def _current_sound_path(self) -> Path | None:
        if self._sound_source is not None:
            return self._sound_source
        return self.controller.sound_path(self.alarm)

    def _current_sound_name(self) -> str:
        if self._sound_source is not None:
            return self._sound_source.name
        return self.alarm.sound_name or (Path(self.alarm.sound_file).name if self.alarm.sound_file else "")

    def _update_sound_label(self) -> None:
        name = self._current_sound_name()
        self.sound_label.setText(f"🎵 {name}" if name else "🔔 기본 알람음")
        self.sound_label.setToolTip(str(self._current_sound_path() or "내장 기본 알람음"))
        path = self._current_sound_path()
        missing = path is not None and not path.is_file()
        self.sound_warning.setText("파일을 찾을 수 없습니다. 기본 알림음으로 울립니다." if missing else "")
        self.sound_warning.setVisible(missing)
        self.default_btn.setEnabled(bool(name))

    def _volume_changed(self, value: int) -> None:
        self.volume_value.setText(f"{value}%")
        if self.audio.owner == "preview":
            self.audio.set_volume(value)

    # ----- 알람음 -----
    def _choose_file(self) -> None:
        start = AlarmEditor._last_dir or str(Path.home() / "Music")
        path, _ = QFileDialog.getOpenFileName(self, "알람음 선택", start, AUDIO_FILTER)
        if not path:
            return
        chosen = Path(path)
        AlarmEditor._last_dir = str(chosen.parent)
        self._stop_preview()
        self._sound_source = chosen
        self._update_sound_label()

    def _use_default_sound(self) -> None:
        self._stop_preview()
        self._sound_source = None
        self.alarm.sound_file = ""
        self.alarm.sound_name = ""
        self._update_sound_label()

    def _toggle_preview(self) -> None:
        if self.audio.owner == "preview" and self.audio.is_playing:
            self._stop_preview()
            return
        result = self.audio.preview(self._current_sound_path(), self.volume.value(), self._current_sound_name())
        if result.warning:
            self.sound_warning.setText(result.warning)
            self.sound_warning.show()
        if result.playing:
            self.preview_btn.setText("■ 정지")
            self._preview_timer.start()

    def _check_preview(self) -> None:
        if self.audio.owner != "preview" or not self.audio.is_playing:
            self._preview_timer.stop()
            self.preview_btn.setText("▶ 미리듣기")

    def _stop_preview(self) -> None:
        self.audio.stop_if_owner("preview")
        self._preview_timer.stop()
        self.preview_btn.setText("▶ 미리듣기")

    # ----- 저장 / 삭제 -----
    def _build(self) -> Alarm | None:
        a = self.alarm
        a.hour, a.minute = self.time_picker.time()
        a.second = 0
        a.label = self.label_edit.text().strip()
        if self.date_check.isChecked():
            qd = self.date_edit.date()
            a.date = datetime(qd.year(), qd.month(), qd.day()).date()
            a.repeat_days = []
            moment = datetime(a.date.year, a.date.month, a.date.day, a.hour, a.minute)
            if moment <= self.controller.clock():
                QMessageBox.warning(self, "지난 시각", "이미 지난 날짜와 시각입니다. 날짜나 시간을 바꿔 주세요.")
                return None
        else:
            a.date = None
            a.repeat_days = self.days.days()
        a.volume = self.volume.value()
        a.fade_in = self.fade_check.isChecked()
        a.fade_in_seconds = self.fade_seconds.value()
        a.loop_sound = self.loop_check.isChecked()
        a.auto_stop_minutes = int(self.auto_stop.currentData())
        a.snooze_enabled = self.snooze_check.isChecked()
        a.snooze_minutes = int(self.snooze_minutes.currentData())
        a.snooze_max = int(self.snooze_max.currentData())
        a.skip_public_holidays = self.skip_public.isChecked()
        a.skip_custom_holidays = self.skip_custom.isChecked()
        if a.is_test and not self.is_new:
            a.is_test = False  # 사용자가 손본 테스트 알람은 일반 알람으로
        return a

    def _save(self) -> None:
        alarm = self._build()
        if alarm is None:
            return
        try:
            if self.is_new:
                self.controller.add_alarm(alarm, self._sound_source)
            else:
                self.controller.update_alarm(alarm, self._sound_source)
        except OSError as exc:
            QMessageBox.warning(self, "알람음 복사 실패", f"선택한 파일을 복사하지 못했습니다.\n{exc}")
            return
        self.accept()

    def _delete(self) -> None:
        answer = QMessageBox.question(self, "알람 삭제", f"'{self.alarm.display_label()}' 알람을 삭제할까요?")
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.delete_alarm(self.alarm.id)
            self.deleted = True
            self.accept()

    def done(self, result: int) -> None:
        self._stop_preview()
        super().done(result)
