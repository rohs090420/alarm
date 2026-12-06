"""사용자 휴일 추가/수정 창과 ICS 가져오기 창."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..core.models import HOLIDAY_KIND_PERSONAL, HOLIDAY_KIND_PUBLIC, CustomHoliday
from ..services.ics_import import IcsImportResult
from .widgets import make_button, make_label


def to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def from_qdate(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def describe_holiday(h: CustomHoliday) -> str:
    if h.start == h.end:
        period = f"{h.start.year}.{h.start.month:02d}.{h.start.day:02d}"
    else:
        period = (
            f"{h.start.year}.{h.start.month:02d}.{h.start.day:02d} ~ "
            f"{h.end.year}.{h.end.month:02d}.{h.end.day:02d} ({h.span_days + 1}일)"
        )
    tags = []
    if h.yearly:
        tags.append("매년")
    if h.is_public:
        tags.append("공휴일")
    suffix = f"  [{', '.join(tags)}]" if tags else ""
    return f"{h.name}  ·  {period}{suffix}"


class _KindSelector(QWidget):
    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.personal = QRadioButton("내 휴일")
        self.public = QRadioButton("공휴일 (임시공휴일 등)")
        self.personal.setToolTip("알람의 '내 휴일에는 울리지 않기' 옵션에 적용됩니다")
        self.public.setToolTip("알람의 '공휴일에는 울리지 않기' 옵션에 적용됩니다")
        group = QButtonGroup(self)
        group.addButton(self.personal)
        group.addButton(self.public)
        (self.public if kind == HOLIDAY_KIND_PUBLIC else self.personal).setChecked(True)
        row.addWidget(self.personal)
        row.addWidget(self.public)
        row.addStretch(1)

    def kind(self) -> str:
        return HOLIDAY_KIND_PUBLIC if self.public.isChecked() else HOLIDAY_KIND_PERSONAL


class HolidayEditor(QDialog):
    def __init__(
        self,
        holiday: CustomHoliday | None = None,
        default_date: date | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.is_new = holiday is None
        start = default_date or date.today()
        self.holiday = holiday or CustomHoliday(name="", start=start, end=start)
        self.setWindowTitle("휴일 추가" if self.is_new else "휴일 수정")
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        self.name_edit = QLineEdit(self.holiday.name)
        self.name_edit.setPlaceholderText("예: 방학, 휴가, 시험 기간")
        self.name_edit.setMaxLength(40)
        form.addRow("이름", self.name_edit)
        self.kind = _KindSelector(self.holiday.kind)
        form.addRow("종류", self.kind)
        self.start_edit = QDateEdit(to_qdate(self.holiday.start))
        self.end_edit = QDateEdit(to_qdate(self.holiday.end))
        for edit in (self.start_edit, self.end_edit):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy년 M월 d일 (ddd)")
        form.addRow("시작일", self.start_edit)
        form.addRow("종료일", self.end_edit)
        self.yearly = QCheckBox("매년 반복")
        self.yearly.setChecked(self.holiday.yearly)
        form.addRow("", self.yearly)
        layout.addLayout(form)
        layout.addWidget(make_label("하루만 등록하려면 시작일과 종료일을 같은 날짜로 두세요.", "hint", wrap=True))

        self.start_edit.dateChanged.connect(self._start_changed)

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
        self.name_edit.setFocus()

    def _start_changed(self, qdate: QDate) -> None:
        if self.end_edit.date() < qdate:
            self.end_edit.setDate(qdate)

    def _save(self) -> None:
        start = from_qdate(self.start_edit.date())
        end = from_qdate(self.end_edit.date())
        if end < start:
            QMessageBox.warning(self, "기간 확인", "종료일이 시작일보다 빠릅니다.")
            return
        if (end - start).days > 366:
            QMessageBox.warning(self, "기간 확인", "기간은 최대 1년까지 등록할 수 있습니다.")
            return
        if self.yearly.isChecked() and (end - start).days >= 365:
            QMessageBox.warning(self, "기간 확인", "매년 반복하는 휴일은 1년보다 짧아야 합니다.")
            return
        h = self.holiday
        h.name = self.name_edit.text().strip() or "휴일"
        h.start, h.end = start, end
        h.yearly = self.yearly.isChecked()
        h.kind = self.kind.kind()
        self.accept()


class IcsImportDialog(QDialog):
    """ICS 파일에서 읽은 일정 중 휴일로 등록할 것을 고른다."""

    def __init__(self, result: IcsImportResult, filename: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.result = result
        self.setWindowTitle("ICS 일정 가져오기")
        self.setModal(True)
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)
        summary = f"'{filename}'에서 일정 {len(result.holidays)}개를 찾았습니다."
        if result.skipped:
            summary += f" (읽을 수 없는 일정 {result.skipped}개 제외)"
        layout.addWidget(make_label(summary, wrap=True))
        layout.addWidget(make_label("휴일로 등록할 일정을 선택하세요.", "dim"))

        self.list = QListWidget()
        for holiday in result.holidays:
            item = QListWidgetItem(describe_holiday(holiday))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        layout.addWidget(self.list, 1)

        tools = QHBoxLayout()
        all_btn = make_button("모두 선택", "chip")
        none_btn = make_button("모두 해제", "chip")
        all_btn.clicked.connect(lambda: self._check_all(True))
        none_btn.clicked.connect(lambda: self._check_all(False))
        tools.addWidget(all_btn)
        tools.addWidget(none_btn)
        tools.addStretch(1)
        layout.addLayout(tools)

        kind_row = QHBoxLayout()
        kind_row.addWidget(make_label("등록할 종류", "dim"))
        self.kind = _KindSelector(HOLIDAY_KIND_PERSONAL)
        kind_row.addWidget(self.kind, 1)
        layout.addLayout(kind_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = make_button("취소")
        cancel.clicked.connect(self.reject)
        ok = make_button("가져오기", "primary")
        ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def _check_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)

    def selected(self) -> list[CustomHoliday]:
        kind = self.kind.kind()
        chosen = []
        for i, holiday in enumerate(self.result.holidays):
            if self.list.item(i).checkState() == Qt.CheckState.Checked:
                holiday.kind = kind
                chosen.append(holiday)
        return chosen
