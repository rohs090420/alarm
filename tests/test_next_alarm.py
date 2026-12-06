"""다음 알람 시각 계산 (휴일 제외 없는 기본 동작)."""

from datetime import date, datetime, timedelta

from alarmapp.core.models import Alarm
from alarmapp.core.recurrence import find_next, next_occurrence
from alarmapp.core.scheduler import next_alarm, next_ring_time
from alarmapp.core.timefmt import format_remaining, format_time, format_when
from conftest import make_alarm


def test_later_today():
    alarm = make_alarm(7, 30, [0, 1, 2, 3, 4, 5, 6])
    assert next_occurrence(alarm, datetime(2026, 12, 7, 7, 0)) == datetime(2026, 12, 7, 7, 30)


def test_exact_time_is_excluded():
    alarm = make_alarm(7, 30, [0, 1, 2, 3, 4, 5, 6])
    assert next_occurrence(alarm, datetime(2026, 12, 7, 7, 30)) == datetime(2026, 12, 8, 7, 30)


def test_one_shot_without_days_uses_next_matching_time():
    alarm = make_alarm(7, 0, [])
    assert next_occurrence(alarm, datetime(2026, 12, 7, 6, 0)) == datetime(2026, 12, 7, 7, 0)
    assert next_occurrence(alarm, datetime(2026, 12, 7, 8, 0)) == datetime(2026, 12, 8, 7, 0)


def test_one_shot_across_month_and_year_boundary():
    alarm = make_alarm(0, 5, [])
    assert next_occurrence(alarm, datetime(2026, 12, 31, 23, 0)) == datetime(2027, 1, 1, 0, 5)


def test_specific_date_alarm():
    alarm = make_alarm(9, 0, date=date(2026, 12, 25))
    assert next_occurrence(alarm, datetime(2026, 12, 7, 12, 0)) == datetime(2026, 12, 25, 9, 0)
    assert next_occurrence(alarm, datetime(2026, 12, 25, 9, 0)) is None  # 지난 날짜


def test_weekly_alarm_skips_to_next_week_when_passed():
    alarm = make_alarm(7, 0, [0])  # 월
    assert next_occurrence(alarm, datetime(2026, 12, 7, 7, 1)) == datetime(2026, 12, 14, 7, 0)


def test_find_next_reports_no_skips_without_calendar():
    result = find_next(make_alarm(7, 0, [0, 1, 2, 3, 4]), datetime(2026, 12, 7, 8, 0))
    assert result.when == datetime(2026, 12, 8, 7, 0)
    assert result.skipped == []


def test_next_alarm_picks_earliest_enabled():
    now = datetime(2026, 12, 7, 5, 0)
    a = make_alarm(7, 0, [0, 1, 2, 3, 4], label="A")
    b = make_alarm(6, 30, [0, 1, 2, 3, 4], label="B")
    c = make_alarm(5, 30, [0, 1, 2, 3, 4], label="C", enabled=False)
    best = next_alarm([a, b, c], now)
    assert best is not None
    assert best[0].label == "B"
    assert best[1] == datetime(2026, 12, 7, 6, 30)


def test_next_ring_time_prefers_pending_snooze():
    now = datetime(2026, 12, 7, 7, 2)
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    alarm.snooze_until = datetime(2026, 12, 7, 7, 5)
    assert next_ring_time(alarm, now) == (datetime(2026, 12, 7, 7, 5), "snooze")


def test_next_ring_time_none_for_disabled_alarm():
    alarm = make_alarm(7, 0, [0], enabled=False)
    assert next_ring_time(alarm, datetime(2026, 12, 7)) is None


def test_next_ring_time_respects_future_armed_at():
    alarm = make_alarm(7, 0, [])
    alarm.armed_at = datetime(2026, 12, 7, 7, 30)
    assert next_ring_time(alarm, datetime(2026, 12, 7, 6, 0))[0] == datetime(2026, 12, 8, 7, 0)


def test_format_remaining():
    assert format_remaining(timedelta(hours=7, minutes=20)) == "7시간 20분 후"
    assert format_remaining(timedelta(hours=7, minutes=19, seconds=1)) == "7시간 20분 후"
    assert format_remaining(timedelta(minutes=59, seconds=30)) == "1시간 후"
    assert format_remaining(timedelta(seconds=30)) == "1분 이내"
    assert format_remaining(timedelta(minutes=5)) == "5분 후"
    assert format_remaining(timedelta(days=1, hours=3, minutes=10)) == "1일 3시간 후"
    assert format_remaining(timedelta(days=2)) == "2일 후"
    assert format_remaining(timedelta(seconds=-1)) == "지금"


def test_format_time_12h_and_24h():
    assert format_time(0, 5, False) == "오전 12:05"
    assert format_time(7, 0, False) == "오전 7:00"
    assert format_time(12, 0, False) == "오후 12:00"
    assert format_time(13, 45, False) == "오후 1:45"
    assert format_time(7, 0, True) == "07:00"
    assert format_time(23, 59, True) == "23:59"


def test_format_when_relative_days():
    now = datetime(2026, 12, 7, 22, 0)
    assert format_when(datetime(2026, 12, 7, 23, 0), now, True) == "오늘 23:00"
    assert format_when(datetime(2026, 12, 8, 7, 0), now, False) == "내일 오전 7:00"
    assert format_when(datetime(2026, 12, 11, 7, 0), now, True) == "12월 11일 (금) 07:00"


def test_alarm_without_label_has_default_display_label():
    assert Alarm().display_label() == "알람"
    assert Alarm(label="  기상 ").display_label() == "기상"
