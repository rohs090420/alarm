"""메인 화면의 알람 카드 (시간을 크게, 이름과 반복 요일은 작게)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QMouseEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QToolButton, QVBoxLayout, QWidget

from ..controller import AlarmController
from ..core.holiday_calendar import SKIP_PUBLIC
from ..core.models import Alarm
from ..core.recurrence import describe_repeat, is_repeat_day
from ..core.scheduler import snooze_remaining
from ..core.timefmt import format_clock, format_date_short, format_remaining, format_when, split_time
from .theme import C, repolish
from .widgets import ToggleSwitch

STATUS_COLORS = {
    "accent": C["accent_hover"],
    "dim": C["text_dim"],
    "faint": C["text_faint"],
    "warning": C["warning"],
    "public": C["public"],
    "personal": C["personal"],
}


@dataclass(frozen=True)
class StatusLine:
    text: str
    kind: str  # STATUS_COLORS 의 키


def alarm_status(controller: AlarmController, alarm: Alarm, now: datetime) -> list[StatusLine]:
    """카드 아래쪽에 보여줄 안내 문구 (남은 시간, 휴일 건너뜀, 스누즈, 경고)."""
    use_24h = controller.settings.use_24h
    lines: list[StatusLine] = []
    if alarm.snooze_until is not None:
        left = snooze_remaining(alarm)
        extra = f" · 남은 스누즈 {left}회" if left is not None else ""
        lines.append(
            StatusLine(f"스누즈 중 · {format_clock(alarm.snooze_until, use_24h)}에 다시 울림{extra}", "accent")
        )
    if alarm.enabled:
        info = controller.next_occurrence_info(alarm, now)
        today = now.date()
        reason_today = controller.calendar.skip_reason(alarm, today) if is_repeat_day(alarm, today) else None
        if reason_today is not None:
            kind = "public" if reason_today.kind == SKIP_PUBLIC else "personal"
            lines.append(StatusLine(f"오늘은 휴일이라 건너뜀 · {reason_today.name}", kind))
        elif info.skipped:
            first = info.skipped[0]
            kind = "public" if first.reason.kind == SKIP_PUBLIC else "personal"
            more = f" 외 {len(info.skipped) - 1}일" if len(info.skipped) > 1 else ""
            lines.append(
                StatusLine(f"{format_date_short(first.day)}{more} 휴일이라 건너뜀 · {first.reason.name}", kind)
            )
        if info.when is not None:
            lines.append(
                StatusLine(f"{format_remaining(info.when - now)} · {format_when(info.when, now, use_24h)}", "dim")
            )
        elif alarm.is_repeating:
            lines.append(StatusLine("앞으로 1년 동안 울릴 날이 없습니다 (모두 휴일)", "warning"))
        else:
            lines.append(StatusLine("이미 지난 날짜입니다", "warning"))
    elif alarm.snooze_until is None and alarm.date is not None and alarm.date < now.date():
        lines.append(StatusLine("지난 날짜", "faint"))
    if controller.sound_missing(alarm):
        lines.append(StatusLine("mp3 파일이 없어 기본 알림음으로 울립니다", "warning"))
    return lines


class AlarmCard(QFrame):
    toggled = Signal(str, bool)
    edit_requested = Signal(str)
    duplicate_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(self, alarm: Alarm, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.alarm_id = alarm.id
        self.setObjectName("Card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("클릭해서 수정 · 오른쪽 클릭으로 복제/삭제")

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 14, 12, 14)
        root.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(2)
        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        self._meridiem = QLabel()
        self._time = QLabel()
        time_row.addWidget(self._meridiem, 0, Qt.AlignmentFlag.AlignBottom)
        time_row.addWidget(self._time, 0, Qt.AlignmentFlag.AlignBottom)
        time_row.addStretch(1)
        left.addLayout(time_row)
        self._subtitle = QLabel()
        left.addWidget(self._subtitle)
        self._status_box = QVBoxLayout()
        self._status_box.setSpacing(1)
        self._status_box.setContentsMargins(0, 4, 0, 0)
        left.addLayout(self._status_box)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        self._switch = ToggleSwitch()
        self._switch.setToolTip("알람 켜기/끄기")
        self._switch.toggled.connect(lambda checked: self.toggled.emit(self.alarm_id, checked))
        right.addWidget(self._switch, 0, Qt.AlignmentFlag.AlignRight)
        right.addStretch(1)
        more = QToolButton()
        more.setText("⋮")
        more.setToolTip("더보기")
        more.setStyleSheet("font-size: 15pt; padding: 0px 8px;")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.clicked.connect(lambda: self._show_menu(more.mapToGlobal(QPoint(0, more.height()))))
        right.addWidget(more, 0, Qt.AlignmentFlag.AlignRight)
        root.addLayout(right)

        self._status_labels: list[QLabel] = []
        self._last_state: tuple | None = None

    # ----- 표시 갱신 -----
    def update_view(self, alarm: Alarm, status: list[StatusLine], use_24h: bool) -> None:
        state = (
            alarm.hour, alarm.minute, alarm.label, tuple(alarm.repeat_days), alarm.date,
            alarm.enabled, use_24h, tuple(status),
        )
        if state == self._last_state:
            return
        self._last_state = state

        enabled = alarm.enabled or alarm.is_snoozing
        main_color = C["text"] if enabled else C["text_faint"]
        dim_color = C["text_dim"] if enabled else C["text_faint"]
        meridiem, clock = split_time(alarm.hour, alarm.minute, use_24h)
        self._meridiem.setText(meridiem)
        self._meridiem.setVisible(bool(meridiem))
        self._meridiem.setStyleSheet(f"color: {dim_color}; font-size: 13pt; padding-bottom: 7px;")
        self._time.setText(clock)
        self._time.setStyleSheet(f"color: {main_color}; font-size: 30pt; font-weight: 300;")
        subtitle = describe_repeat(alarm)
        if alarm.label.strip():
            subtitle = f"{alarm.label.strip()} · {subtitle}"
        if alarm.is_test:
            subtitle = f"[개발용] {subtitle}"
        self._subtitle.setText(subtitle)
        self._subtitle.setStyleSheet(f"color: {dim_color}; font-size: 10pt;")
        self._switch.set_checked_silently(alarm.enabled)
        self.setProperty("enabledAlarm", "true" if enabled else "false")
        repolish(self)

        while len(self._status_labels) < len(status):
            lbl = QLabel()
            lbl.setWordWrap(True)
            self._status_box.addWidget(lbl)
            self._status_labels.append(lbl)
        for i, lbl in enumerate(self._status_labels):
            if i < len(status):
                line = status[i]
                color = STATUS_COLORS.get(line.kind, C["text_dim"])
                if not enabled and line.kind not in ("warning",):
                    color = C["text_faint"]
                lbl.setText(line.text)
                lbl.setStyleSheet(f"color: {color}; font-size: 9pt;")
                lbl.show()
            else:
                lbl.hide()

    # ----- 마우스 -----
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.edit_requested.emit(self.alarm_id)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self._show_menu(event.globalPos())

    def _show_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        actions = [
            ("수정", lambda: self.edit_requested.emit(self.alarm_id)),
            ("복제", lambda: self.duplicate_requested.emit(self.alarm_id)),
            (None, None),
            ("삭제", lambda: self.delete_requested.emit(self.alarm_id)),
        ]
        for text, slot in actions:
            if text is None:
                menu.addSeparator()
                continue
            act = QAction(text, menu)
            act.triggered.connect(slot)
            menu.addAction(act)
        menu.exec(pos)

