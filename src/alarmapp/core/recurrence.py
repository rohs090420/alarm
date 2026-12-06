"""반복 요일 처리와 다음 알람 시각 계산.

규칙
* 요일을 하나 이상 고른 알람: 해당 요일마다 울린다. 휴일 제외 옵션이 켜져 있으면 그 날짜가
  휴일일 때 건너뛰고 다음 후보 날짜로 넘어간다. 최대 1년(366일) 앞까지만 탐색한다.
* 요일이 없는 알람: 지정 시각이 다음에 돌아올 때 한 번 울린다 (휴일 무시).
* 특정 날짜 알람: 그 날짜, 그 시각에 한 번 울린다 (휴일 무시).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

from .models import WEEKDAY_NAMES, Alarm, normalize_days
from .timefmt import format_date_full

if TYPE_CHECKING:
    from .holiday_calendar import HolidayCalendar, SkipReason

EVERYDAY = (0, 1, 2, 3, 4, 5, 6)
WEEKDAYS = (0, 1, 2, 3, 4)
WEEKEND = (5, 6)
MAX_SEARCH_DAYS = 366  # 연휴가 길어도 1년 앞까지만 탐색 → 무한 루프 없음


def describe_days(days: list[int] | tuple[int, ...]) -> str:
    normalized = tuple(normalize_days(list(days)))
    if not normalized:
        return "한 번"
    if normalized == EVERYDAY:
        return "매일"
    if normalized == WEEKDAYS:
        return "평일"
    if normalized == WEEKEND:
        return "주말"
    return ", ".join(WEEKDAY_NAMES[d] for d in normalized)


def describe_repeat(alarm: Alarm) -> str:
    if alarm.date is not None:
        return f"{format_date_full(alarm.date)} 한 번"
    return describe_days(alarm.repeat_days)


def occurrence_on(alarm: Alarm, day: date) -> datetime:
    return datetime.combine(day, time(alarm.hour, alarm.minute, alarm.second))


def is_repeat_day(alarm: Alarm, day: date) -> bool:
    """요일 조건만 확인 (휴일은 고려하지 않음)."""
    return alarm.is_repeating and day.weekday() in alarm.repeat_days


@dataclass(frozen=True)
class SkippedDay:
    day: date
    reason: "SkipReason"


@dataclass
class NextOccurrence:
    when: datetime | None
    skipped: list[SkippedDay] = field(default_factory=list)  # 휴일이라 건너뛴 후보 날짜


def find_next(
    alarm: Alarm,
    after: datetime,
    calendar: "HolidayCalendar | None" = None,
    max_days: int = MAX_SEARCH_DAYS,
) -> NextOccurrence:
    """after 보다 엄격히 뒤인 다음 발생 시각 (켜짐 여부, 스누즈는 고려하지 않음)."""
    if alarm.date is not None:
        moment = occurrence_on(alarm, alarm.date)
        return NextOccurrence(moment if moment > after else None)

    if not alarm.repeat_days:
        moment = occurrence_on(alarm, after.date())
        if moment <= after:
            moment = occurrence_on(alarm, after.date() + timedelta(days=1))
        return NextOccurrence(moment)

    skipped: list[SkippedDay] = []
    start = after.date()
    for offset in range(max_days + 1):
        day = start + timedelta(days=offset)
        if day.weekday() not in alarm.repeat_days:
            continue
        moment = occurrence_on(alarm, day)
        if moment <= after:
            continue
        reason = calendar.skip_reason(alarm, day) if calendar is not None else None
        if reason is not None:
            skipped.append(SkippedDay(day, reason))
            continue
        return NextOccurrence(moment, skipped)
    return NextOccurrence(None, skipped)


def next_occurrence(
    alarm: Alarm,
    after: datetime,
    calendar: "HolidayCalendar | None" = None,
    max_days: int = MAX_SEARCH_DAYS,
) -> datetime | None:
    return find_next(alarm, after, calendar, max_days).when
