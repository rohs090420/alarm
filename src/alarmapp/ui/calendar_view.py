"""캘린더 탭: 월간 달력(공휴일·내 휴일·알람 수 표시) + 등록한 휴일 목록."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..controller import AlarmController
from ..core.models import Alarm
from ..core.recurrence import next_occurrence
from ..core.timefmt import format_date_full, format_time
from ..services.ics_import import load_ics_file
from .holiday_editor import HolidayEditor, IcsImportDialog, describe_holiday
from .theme import C
from .widgets import make_button, make_label, ui_icon

HEADER = ("일", "월", "화", "수", "목", "금", "토")


@dataclass
class DayAlarms:
    ringing: list[Alarm]
    skipped: list[tuple[Alarm, str]]


def alarms_on_day(controller: AlarmController, day: date, today: date) -> DayAlarms:
    """해당 날짜에 울릴 예정인 알람과 휴일이라 건너뛰는 알람."""
    ringing: list[Alarm] = []
    skipped: list[tuple[Alarm, str]] = []
    if day < today:
        return DayAlarms(ringing, skipped)
    now = controller.clock()
    for alarm in controller.alarms:
        if not alarm.enabled:
            continue
        if alarm.date is not None:
            if alarm.date == day:
                ringing.append(alarm)
            continue
        if not alarm.repeat_days:
            moment = next_occurrence(alarm, now)
            if moment is not None and moment.date() == day:
                ringing.append(alarm)
            continue
        if day.weekday() not in alarm.repeat_days:
            continue
        reason = controller.calendar.skip_reason(alarm, day)
        if reason is not None:
            skipped.append((alarm, reason.name))
        else:
            ringing.append(alarm)
    return DayAlarms(ringing, skipped)


class MonthView(QWidget):
    date_clicked = Signal(object)  # date

    HEADER_H = 30

    def __init__(self, controller: AlarmController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        today = controller.clock().date()
        self.year, self.month = today.year, today.month
        self._hover: int | None = None
        self.setMouseTracking(True)
        self.setMinimumSize(420, 380)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ----- 데이터 -----
    def set_month(self, year: int, month: int) -> None:
        self.year, self.month = year, month
        self.update()

    def dates(self) -> list[date]:
        first = date(self.year, self.month, 1)
        offset = (first.weekday() + 1) % 7  # 일요일 시작
        start = first - timedelta(days=offset)
        return [start + timedelta(days=i) for i in range(42)]

    def _cell(self, index: int) -> QRectF:
        w = self.width() / 7
        h = (self.height() - self.HEADER_H) / 6
        row, col = divmod(index, 7)
        return QRectF(col * w, self.HEADER_H + row * h, w, h).adjusted(2, 2, -2, -2)

    def _index_at(self, pos: QPointF) -> int | None:
        if pos.y() < self.HEADER_H:
            return None
        w = self.width() / 7
        h = (self.height() - self.HEADER_H) / 6
        col = int(pos.x() // w)
        row = int((pos.y() - self.HEADER_H) // h)
        if 0 <= col < 7 and 0 <= row < 6:
            return row * 7 + col
        return None

    # ----- 그리기 -----
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QFont(self.font())
        w = self.width() / 7

        header_font = QFont(base)
        header_font.setPointSizeF(9)
        header_font.setBold(True)
        p.setFont(header_font)
        for col, name in enumerate(HEADER):
            color = C["sunday"] if col == 0 else C["saturday"] if col == 6 else C["text_dim"]
            p.setPen(QColor(color))
            p.drawText(QRectF(col * w, 0, w, self.HEADER_H), Qt.AlignmentFlag.AlignCenter, name)

        today = self.controller.clock().date()
        calendar = self.controller.calendar
        num_font = QFont(base)
        num_font.setPointSizeF(10.5)
        num_font.setBold(True)
        small = QFont(base)
        small.setPointSizeF(8)
        fm_small = QFontMetrics(small)

        for index, day in enumerate(self.dates()):
            rect = self._cell(index)
            in_month = day.month == self.month
            info = calendar.day_info(day)
            bg = QColor(C["card"] if in_month else C["bg"])
            if index == self._hover:
                bg = QColor(C["card_hover"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(rect, 8, 8)
            if day == today:
                p.setPen(QPen(QColor(C["accent"]), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, 8, 8)

            # 날짜 숫자
            weekday_col = index % 7
            if info.is_public or weekday_col == 0:
                num_color = QColor(C["public"])
            elif weekday_col == 6:
                num_color = QColor(C["saturday"])
            else:
                num_color = QColor(C["text"])
            if not in_month:
                num_color.setAlphaF(0.35)
            p.setFont(num_font)
            num_rect = QRectF(rect.left() + 6, rect.top() + 4, 26, 22)
            if day == today:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(C["accent"]))
                p.drawEllipse(num_rect.center(), 12, 12)
                num_color = QColor("#ffffff")
            p.setPen(num_color)
            p.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, str(day.day))

            # 알람 수: 날짜 숫자와 같은 줄 오른쪽 (파란 알약 = 울릴 알람, 흐린 알약 = 휴일이라 건너뜀)
            day_alarms = alarms_on_day(self.controller, day, today)
            right = rect.right() - 5
            center_y = num_rect.center().y()
            if day_alarms.skipped:
                right = self._pill(p, right, center_y, str(len(day_alarms.skipped)), None, C["text_faint"], True)
            if day_alarms.ringing:
                self._pill(p, right, center_y, str(len(day_alarms.ringing)), C["accent"], "#ffffff", False)

            # 휴일 이름 (빨간 점 = 공휴일, 청록 점 = 내 휴일)
            p.setFont(small)
            y = rect.top() + 28
            labels = [(n, C["public"]) for n in info.public] + [(n, C["personal"]) for n in info.personal]
            line_h = fm_small.height() + 1
            max_lines = max(0, int((rect.bottom() - 2 - y) // line_h))
            for name, color in labels[:max_lines]:
                dot = QColor(color)
                text_color = QColor(color if in_month else C["text_faint"])
                if not in_month:
                    dot.setAlphaF(0.4)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(dot)
                p.drawEllipse(QPointF(rect.left() + 10, y + line_h / 2), 3, 3)
                p.setPen(text_color)
                text = fm_small.elidedText(name, Qt.TextElideMode.ElideRight, int(rect.width() - 22))
                p.drawText(QRectF(rect.left() + 17, y, rect.width() - 20, line_h), Qt.AlignmentFlag.AlignVCenter, text)
                y += line_h

    def _pill(self, p: QPainter, right: float, center_y: float, text: str, fill: str | None, fg: str, strike: bool) -> float:
        font = QFont(self.font())
        font.setPointSizeF(7.5)
        font.setBold(True)
        p.setFont(font)
        width = max(16.0, QFontMetrics(font).horizontalAdvance(text) + 10.0)
        height = 15.0
        rect = QRectF(right - width, center_y - height / 2, width, height)
        if fill:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(fill))
        else:
            p.setPen(QPen(QColor(fg), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, height / 2, height / 2)
        p.setPen(QColor(fg))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        if strike:
            p.drawLine(QPointF(rect.left() + 3, rect.bottom() - 3), QPointF(rect.right() - 3, rect.top() + 3))
        return rect.left() - 4

    # ----- 마우스 -----
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position())
        if index != self._hover:
            self._hover = index
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover = None
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self._index_at(event.position())
        if index is not None:
            self.date_clicked.emit(self.dates()[index])

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            index = self._index_at(QPointF(event.pos()))
            if index is None:
                QToolTip.hideText()
                return True
            QToolTip.showText(event.globalPos(), self.tooltip_for(self.dates()[index]), self)
            return True
        return super().event(event)

    def tooltip_for(self, day: date) -> str:
        info = self.controller.calendar.day_info(day)
        lines = [format_date_full(day)]
        for name in info.public:
            lines.append(f"● 공휴일: {name}")
        for name in info.personal:
            lines.append(f"● 내 휴일: {name}")
        if info.ignored_public:
            lines.append(f"○ {info.ignored_public} (예외: 알람 울림)")
        today = self.controller.clock().date()
        day_alarms = alarms_on_day(self.controller, day, today)
        use_24h = self.controller.settings.use_24h
        for alarm in sorted(day_alarms.ringing, key=lambda a: (a.hour, a.minute)):
            lines.append(f"⏰ {format_time(alarm.hour, alarm.minute, use_24h)} {alarm.display_label()}")
        for alarm, why in sorted(day_alarms.skipped, key=lambda x: (x[0].hour, x[0].minute)):
            lines.append(f"⏰ {format_time(alarm.hour, alarm.minute, use_24h)} {alarm.display_label()} (휴일 건너뜀: {why})")
        lines.append("클릭해서 휴일 추가")
        return "\n".join(lines)


class CalendarTab(QWidget):
    def __init__(self, controller: AlarmController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 16)
        layout.setSpacing(8)

        nav = QHBoxLayout()
        self.prev_btn = QToolButton()
        self.prev_btn.setIcon(ui_icon("chevron-left@2x.png"))
        self.next_btn = QToolButton()
        self.next_btn.setIcon(ui_icon("chevron-right@2x.png"))
        for btn, tip in ((self.prev_btn, "이전 달"), (self.next_btn, "다음 달")):
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 14pt; font-weight: 700;")
        today_btn = make_button("오늘", "chip")
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.title)
        nav.addWidget(self.next_btn)
        nav.addStretch(1)
        nav.addWidget(today_btn)
        layout.addLayout(nav)

        self.month_view = MonthView(controller)
        layout.addWidget(self.month_view, 1)

        legend = QHBoxLayout()
        legend.setSpacing(14)
        for color, text in (
            (C["public"], "공휴일"),
            (C["personal"], "내 휴일"),
            (C["accent"], "오늘"),
        ):
            lbl = QLabel(f"<span style='color:{color}'>●</span> {text}")
            lbl.setProperty("role", "hint")
            legend.addWidget(lbl)
        hint = make_label(
            f"<span style='background:{C['accent']}; color:white;'>&nbsp;2&nbsp;</span> 울릴 알람 &nbsp; "
            f"<span style='color:{C['text_faint']};'><s>&nbsp;1&nbsp;</s></span> 휴일이라 건너뛰는 알람",
            "hint",
        )
        legend.addWidget(hint)
        legend.addStretch(1)
        layout.addLayout(legend)

        head = QHBoxLayout()
        head.addWidget(make_label("등록한 휴일", "section"))
        head.addStretch(1)
        add_btn = make_button("+ 휴일 추가", "chip")
        ics_btn = make_button("ICS 가져오기", "chip", "구글 캘린더 등에서 내보낸 .ics 파일의 일정을 휴일로 등록")
        self.edit_btn = make_button("수정", "chip")
        self.delete_btn = make_button("삭제", "chip")
        for b in (add_btn, ics_btn, self.edit_btn, self.delete_btn):
            head.addWidget(b)
        layout.addLayout(head)

        self.list = QListWidget()
        self.list.setMaximumHeight(170)
        layout.addWidget(self.list)
        self.empty_hint = make_label("등록한 휴일이 없습니다. 달력에서 날짜를 클릭해 추가하세요.", "hint")
        layout.addWidget(self.empty_hint)

        self.prev_btn.clicked.connect(lambda: self._shift(-1))
        self.next_btn.clicked.connect(lambda: self._shift(1))
        today_btn.clicked.connect(self.go_today)
        self.month_view.date_clicked.connect(self._date_clicked)
        add_btn.clicked.connect(lambda: self.add_holiday(self.controller.clock().date()))
        ics_btn.clicked.connect(self.import_ics)
        self.edit_btn.clicked.connect(self._edit_selected)
        self.delete_btn.clicked.connect(self._delete_selected)
        self.list.itemDoubleClicked.connect(lambda _i: self._edit_selected())
        self.list.itemSelectionChanged.connect(self._update_buttons)
        controller.holidays_changed.connect(self.refresh)
        controller.alarms_changed.connect(self.month_view.update)
        controller.settings_changed.connect(self.month_view.update)
        controller.date_changed.connect(self.refresh)
        self.refresh()

    # ----- 표시 -----
    def refresh(self) -> None:
        self.title.setText(f"{self.month_view.year}년 {self.month_view.month}월")
        self.month_view.update()
        self.list.clear()
        for holiday in sorted(self.controller.holiday_data.holidays, key=lambda h: (h.start, h.name)):
            item = QListWidgetItem(describe_holiday(holiday))
            item.setData(Qt.ItemDataRole.UserRole, holiday.id)
            item.setForeground(QColor(C["public"] if holiday.is_public else C["personal"]))
            self.list.addItem(item)
        has_items = self.list.count() > 0
        self.list.setVisible(has_items)
        self.empty_hint.setVisible(not has_items)
        self._update_buttons()

    def _update_buttons(self) -> None:
        selected = bool(self.list.selectedItems())
        self.edit_btn.setEnabled(selected)
        self.delete_btn.setEnabled(selected)

    def _shift(self, months: int) -> None:
        y, m = self.month_view.year, self.month_view.month + months
        y += (m - 1) // 12
        m = (m - 1) % 12 + 1
        self.month_view.set_month(y, m)
        self.refresh()

    def go_today(self) -> None:
        today = self.controller.clock().date()
        self.month_view.set_month(today.year, today.month)
        self.refresh()

    # ----- 휴일 편집 -----
    def _holiday(self, holiday_id: str):
        return next((h for h in self.controller.holiday_data.holidays if h.id == holiday_id), None)

    def _selected_holiday(self):
        items = self.list.selectedItems()
        return self._holiday(items[0].data(Qt.ItemDataRole.UserRole)) if items else None

    def _date_clicked(self, day: date) -> None:
        existing = [h for h in self.controller.holiday_data.holidays if h.occurs_on(day)]
        if not existing:
            self.add_holiday(day)
            return
        menu = QMenu(self)
        add = QAction(f"새 휴일 추가 ({day.month}월 {day.day}일)", menu)
        add.triggered.connect(lambda: self.add_holiday(day))
        menu.addAction(add)
        menu.addSeparator()
        for holiday in existing:
            edit = QAction(f"'{holiday.name}' 수정", menu)
            edit.triggered.connect(lambda _=False, h=holiday: self.edit_holiday(h))
            delete = QAction(f"'{holiday.name}' 삭제", menu)
            delete.triggered.connect(lambda _=False, h=holiday: self.delete_holiday(h))
            menu.addAction(edit)
            menu.addAction(delete)
        menu.exec(QCursor.pos() + QPoint(4, 4))

    def add_holiday(self, day: date) -> None:
        dialog = HolidayEditor(None, day, self)
        if dialog.exec():
            self.controller.add_holiday(dialog.holiday)

    def edit_holiday(self, holiday) -> None:
        copy = type(holiday).from_dict(holiday.to_dict())
        dialog = HolidayEditor(copy, None, self)
        if dialog.exec():
            self.controller.update_holiday(dialog.holiday)

    def delete_holiday(self, holiday) -> None:
        answer = QMessageBox.question(self, "휴일 삭제", f"'{holiday.name}' 휴일을 삭제할까요?")
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.delete_holiday(holiday.id)

    def _edit_selected(self) -> None:
        holiday = self._selected_holiday()
        if holiday is not None:
            self.edit_holiday(holiday)

    def _delete_selected(self) -> None:
        holiday = self._selected_holiday()
        if holiday is not None:
            self.delete_holiday(holiday)

    def import_ics(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "ICS 파일 선택", str(Path.home()), "iCalendar 파일 (*.ics);;모든 파일 (*.*)")
        if not path:
            return
        try:
            result = load_ics_file(Path(path))
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "ICS 가져오기", f"파일을 읽지 못했습니다.\n{exc}")
            return
        if not result.holidays:
            QMessageBox.information(self, "ICS 가져오기", "가져올 수 있는 일정이 없습니다.")
            return
        dialog = IcsImportDialog(result, Path(path).name, self)
        if dialog.exec():
            added = self.controller.import_holidays(dialog.selected())
            QMessageBox.information(self, "ICS 가져오기", f"휴일 {added}개를 등록했습니다.")
