"""반복 요일 계산."""

from datetime import date, datetime

from alarmapp.core.models import Alarm, normalize_days
from alarmapp.core.recurrence import (
    EVERYDAY,
    WEEKDAYS,
    WEEKEND,
    describe_days,
    describe_repeat,
    is_repeat_day,
    next_occurrence,
)
from conftest import make_alarm

MONDAY = date(2026, 12, 7)  # 2026-12-07 은 월요일


def test_monday_reference():
    assert MONDAY.weekday() == 0


def test_normalize_days_sorts_dedupes_and_drops_invalid():
    assert normalize_days([4, 0, 4, 9, -1, "2", None, "x"]) == [0, 2, 4]
    assert normalize_days("월화수") == []
    assert normalize_days(None) == []


def test_describe_days_presets():
    assert describe_days(list(EVERYDAY)) == "매일"
    assert describe_days(list(WEEKDAYS)) == "평일"
    assert describe_days(list(WEEKEND)) == "주말"
    assert describe_days([]) == "한 번"
    assert describe_days([4, 0, 2]) == "월, 수, 금"


def test_describe_repeat_for_specific_date():
    alarm = Alarm(date=date(2026, 12, 25))
    assert describe_repeat(alarm) == "2026년 12월 25일 (금) 한 번"


def test_is_repeat_day_matches_selected_weekdays_only():
    alarm = make_alarm(days=[0, 2, 4])  # 월, 수, 금
    week = [MONDAY.replace(day=7 + i) for i in range(7)]
    assert [is_repeat_day(alarm, d) for d in week] == [True, False, True, False, True, False, False]


def test_is_repeat_day_false_for_one_shot_and_date_alarms():
    assert not is_repeat_day(make_alarm(days=[]), MONDAY)
    dated = make_alarm(days=[0], date=MONDAY)  # 날짜가 있으면 요일은 무시
    assert not dated.is_repeating
    assert not is_repeat_day(dated, MONDAY)


def test_weekday_preset_rings_monday_to_friday():
    alarm = make_alarm(7, 0, WEEKDAYS)
    now = datetime(2026, 12, 4, 8, 0)  # 금요일 08:00 (이미 지남)
    found = []
    for _ in range(5):
        now = next_occurrence(alarm, now)
        found.append(now)
    assert [d.date() for d in found] == [date(2026, 12, d) for d in (7, 8, 9, 10, 11)]
    assert all(d.hour == 7 and d.minute == 0 for d in found)


def test_weekend_preset_rings_saturday_and_sunday():
    alarm = make_alarm(9, 30, WEEKEND)
    first = next_occurrence(alarm, datetime(2026, 12, 7, 0, 0))
    second = next_occurrence(alarm, first)
    third = next_occurrence(alarm, second)
    assert [first.date(), second.date(), third.date()] == [
        date(2026, 12, 12),
        date(2026, 12, 13),
        date(2026, 12, 19),
    ]


def test_everyday_preset_rings_each_day():
    alarm = make_alarm(6, 0, EVERYDAY)
    moment = datetime(2026, 12, 7, 6, 0)
    days = []
    for _ in range(7):
        moment = next_occurrence(alarm, moment)
        days.append(moment.date())
    assert days == [date(2026, 12, d) for d in range(8, 15)]


def test_single_weekday_wraps_to_next_week():
    alarm = make_alarm(7, 0, [2])  # 수요일만
    assert next_occurrence(alarm, datetime(2026, 12, 9, 7, 0)) == datetime(2026, 12, 16, 7, 0)
    assert next_occurrence(alarm, datetime(2026, 12, 9, 6, 59)) == datetime(2026, 12, 9, 7, 0)
