"""설정 창: 시간 표시, 자동 실행, 기본값, 트레이 동작, 공휴일 예외."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QRadioButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..controller import AlarmController
from ..core.models import SNOOZE_MAX_CHOICES, SNOOZE_MINUTE_CHOICES
from ..core.timefmt import weekday_name
from ..services import autostart
from .widgets import fill_combo, make_button, make_label


class SettingsDialog(QDialog):
    def __init__(self, controller: AlarmController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.settings = controller.settings.copy()
        self._ignored: set[date] = set(controller.holiday_data.ignored_public)
        self.setWindowTitle("설정")
        self.setModal(True)
        self.resize(560, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        tabs = QTabWidget()
        tabs.addTab(self._general_tab(), "일반")
        tabs.addTab(self._defaults_tab(), "알람 기본값")
        tabs.addTab(self._holiday_tab(), "공휴일 예외")
        layout.addWidget(tabs, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("취소")
        cancel.clicked.connect(self.reject)
        save = make_button("저장", "primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    # ------------------------------------------------------------------
    def _general_tab(self) -> QWidget:
        s = self.settings
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(6, 12, 6, 6)
        col.setSpacing(8)

        col.addWidget(make_label("시간 표시 방식", "section"))
        row = QHBoxLayout()
        self.fmt_12 = QRadioButton("오전/오후 (12시간제)")
        self.fmt_24 = QRadioButton("24시간제")
        group = QButtonGroup(page)
        group.addButton(self.fmt_12)
        group.addButton(self.fmt_24)
        (self.fmt_24 if s.use_24h else self.fmt_12).setChecked(True)
        row.addWidget(self.fmt_12)
        row.addWidget(self.fmt_24)
        row.addStretch(1)
        col.addLayout(row)

        col.addWidget(make_label("시작", "section"))
        self.autostart = QCheckBox("Windows 시작 시 자동 실행")
        registered = self.controller.autostart_registered()
        self.autostart.setChecked(s.autostart or registered)
        self.start_minimized = QCheckBox("자동 실행할 때 창 없이 트레이로 시작")
        self.start_minimized.setChecked(s.start_minimized)
        col.addWidget(self.autostart)
        col.addWidget(self.start_minimized)
        if not autostart.is_supported():
            self.autostart.setEnabled(False)
            self.start_minimized.setEnabled(False)
            col.addWidget(make_label("자동 실행은 Windows 에서만 사용할 수 있습니다.", "hint"))
        self.autostart.toggled.connect(self.start_minimized.setEnabled)
        self.start_minimized.setEnabled(self.autostart.isEnabled() and self.autostart.isChecked())

        col.addWidget(make_label("창 / 트레이", "section"))
        form = QFormLayout()
        self.close_action = QComboBox()
        self.close_action.addItem("트레이로 최소화 (계속 실행)", True)
        self.close_action.addItem("프로그램 종료", False)
        self.close_action.setCurrentIndex(0 if s.close_to_tray else 1)
        form.addRow("창 닫기(X)를 누르면", self.close_action)
        col.addLayout(form)
        self.minimize_to_tray = QCheckBox("최소화 버튼을 누르면 트레이로 숨기기")
        self.minimize_to_tray.setChecked(s.minimize_to_tray)
        col.addWidget(self.minimize_to_tray)

        col.addWidget(make_label("절전 모드 / 놓친 알람", "section"))
        grace_row = QHBoxLayout()
        grace_row.addWidget(make_label("절전에서 깨어났을 때"))
        self.grace = QSpinBox()
        self.grace.setRange(0, 180)
        self.grace.setSuffix(" 분")
        self.grace.setValue(s.missed_grace_minutes)
        grace_row.addWidget(self.grace)
        grace_row.addWidget(make_label("이내에 지난 알람은 바로 울림"))
        grace_row.addStretch(1)
        col.addLayout(grace_row)
        col.addWidget(make_label("그보다 늦게 확인된 알람은 울리지 않고 '놓친 알람'으로 알려 줍니다.", "hint", wrap=True))
        self.wake = QCheckBox("알람 시각에 절전 모드에서 컴퓨터 깨우기 (지원되는 PC만)")
        self.wake.setChecked(s.wake_from_sleep)
        self.wake.setToolTip(
            "Windows 대기 타이머를 사용합니다. 전원 옵션의 '절전 모드 해제 타이머 허용'이 켜져 있어야 합니다."
        )
        self.wake.setEnabled(self.controller.wake_timer.supported)
        col.addWidget(self.wake)

        col.addWidget(make_label("개발", "section"))
        self.test_button = QCheckBox("'테스트 알람' 버튼 표시 (1분 뒤 울리는 알람)")
        self.test_button.setChecked(s.show_test_button)
        col.addWidget(self.test_button)

        data_row = QHBoxLayout()
        data_dir = self.controller.storage.data_dir
        data_label = make_label(f"데이터 폴더: {data_dir}", "hint", wrap=True)
        data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        open_btn = make_button("폴더 열기", "chip")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir))))
        data_row.addWidget(data_label, 1)
        data_row.addWidget(open_btn)
        col.addStretch(1)
        col.addLayout(data_row)
        return page

    def _defaults_tab(self) -> QWidget:
        s = self.settings
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(6, 12, 6, 6)
        col.addWidget(make_label("새 알람을 만들 때 사용할 기본값입니다.", "hint"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.snooze_minutes = QComboBox()
        fill_combo(self.snooze_minutes, SNOOZE_MINUTE_CHOICES, s.default_snooze_minutes, lambda v: f"{v}분")
        form.addRow("기본 스누즈 간격", self.snooze_minutes)
        self.snooze_max = QComboBox()
        fill_combo(self.snooze_max, SNOOZE_MAX_CHOICES, s.default_snooze_max, lambda v: "무제한" if v == 0 else f"{v}회")
        form.addRow("기본 스누즈 횟수", self.snooze_max)
        vol_row = QHBoxLayout()
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(s.default_volume)
        vol_label = make_label(f"{s.default_volume}%", "dim")
        vol_label.setMinimumWidth(42)
        self.volume.valueChanged.connect(lambda v: vol_label.setText(f"{v}%"))
        vol_row.addWidget(self.volume, 1)
        vol_row.addWidget(vol_label)
        form.addRow("기본 볼륨", vol_row)
        col.addLayout(form)
        col.addStretch(1)
        return page

    def _holiday_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(6, 12, 6, 6)
        col.addWidget(
            make_label(
                "체크한 날은 기본 공휴일이어도 '공휴일에는 울리지 않기' 알람이 울립니다.\n"
                "임시공휴일처럼 목록에 없는 날은 캘린더 탭에서 '공휴일'로 추가하세요.",
                "hint",
                wrap=True,
            )
        )
        row = QHBoxLayout()
        row.addWidget(make_label("연도"))
        self.year_combo = QComboBox()
        this_year = self.controller.clock().year
        for year in range(this_year - 1, this_year + 3):
            self.year_combo.addItem(f"{year}년", year)
        self.year_combo.setCurrentIndex(1)
        row.addWidget(self.year_combo)
        row.addStretch(1)
        col.addLayout(row)
        self.holiday_list = QListWidget()
        col.addWidget(self.holiday_list, 1)
        self.provider_error = make_label("", "warning", wrap=True)
        self.provider_error.hide()
        col.addWidget(self.provider_error)
        self.year_combo.currentIndexChanged.connect(self._fill_holidays)
        self.holiday_list.itemChanged.connect(self._holiday_toggled)
        self._fill_holidays()
        return page

    def _fill_holidays(self) -> None:
        year = int(self.year_combo.currentData())
        self.holiday_list.blockSignals(True)
        self.holiday_list.clear()
        holidays = self.controller.calendar.builtin_holidays(year)
        for day, name in holidays:
            item = QListWidgetItem(f"{day.month}월 {day.day}일 ({weekday_name(day)})  ·  {name}  —  이 날은 알람 울림")
            item.setData(Qt.ItemDataRole.UserRole, day.isoformat())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if day in self._ignored else Qt.CheckState.Unchecked)
            self.holiday_list.addItem(item)
        self.holiday_list.blockSignals(False)
        error = getattr(self.controller.calendar.provider, "last_error", None)
        self.provider_error.setText(f"공휴일 데이터를 불러오지 못했습니다: {error}" if error else "")
        self.provider_error.setVisible(bool(error))

    def _holiday_toggled(self, item: QListWidgetItem) -> None:
        day = date.fromisoformat(item.data(Qt.ItemDataRole.UserRole))
        if item.checkState() == Qt.CheckState.Checked:
            self._ignored.add(day)
        else:
            self._ignored.discard(day)

    # ------------------------------------------------------------------
    def _save(self) -> None:
        s = self.settings
        s.use_24h = self.fmt_24.isChecked()
        s.autostart = self.autostart.isChecked() and self.autostart.isEnabled()
        s.start_minimized = self.start_minimized.isChecked()
        s.close_to_tray = bool(self.close_action.currentData())
        s.minimize_to_tray = self.minimize_to_tray.isChecked()
        s.missed_grace_minutes = self.grace.value()
        s.wake_from_sleep = self.wake.isChecked()
        s.show_test_button = self.test_button.isChecked()
        s.default_snooze_minutes = int(self.snooze_minutes.currentData())
        s.default_snooze_max = int(self.snooze_max.currentData())
        s.default_volume = self.volume.value()
        errors = self.controller.apply_settings(s)
        if self._ignored != self.controller.holiday_data.ignored_public:
            self.controller.set_ignored_public(self._ignored)
        if errors:
            QMessageBox.warning(self, "설정", "\n".join(errors))
        self.accept()
