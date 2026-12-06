"""스누즈 로직."""

from datetime import date, datetime, timedelta

from alarmapp.core.holiday_calendar import HolidayCalendar
from alarmapp.core.models import HolidayData
from alarmapp.core.scheduler import (
    AlarmScheduler,
    arm,
    can_snooze,
    dismiss,
    snooze,
    snooze_remaining,
)
from conftest import FixedHolidays, make_alarm

T0 = datetime(2026, 12, 7, 7, 0)


def scheduler_for(alarms, now, calendar=None):
    return AlarmScheduler(lambda: alarms, calendar, now=now)


def test_snooze_sets_time_and_counts():
    alarm = make_alarm(snooze_minutes=10, snooze_max=3)
    until = snooze(alarm, T0)
    assert until == T0 + timedelta(minutes=10)
    assert alarm.snooze_until == until
    assert alarm.snooze_count == 1
    assert snooze_remaining(alarm) == 2


def test_snooze_limit_reached():
    alarm = make_alarm(snooze_minutes=5, snooze_max=2)
    assert snooze(alarm, T0) is not None
    assert snooze(alarm, T0) is not None
    assert not can_snooze(alarm)
    assert snooze(alarm, T0) is None
    assert alarm.snooze_count == 2


def test_unlimited_snooze():
    alarm = make_alarm(snooze_max=0)
    for _ in range(50):
        assert snooze(alarm, T0) is not None
    assert snooze_remaining(alarm) is None


def test_snooze_disabled():
    alarm = make_alarm(snooze_enabled=False)
    assert not can_snooze(alarm)
    assert snooze(alarm, T0) is None


def test_dismiss_resets_snooze_state():
    alarm = make_alarm()
    snooze(alarm, T0)
    dismiss(alarm)
    assert alarm.snooze_until is None
    assert alarm.snooze_count == 0


def test_snooze_rings_again_after_interval():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4], snooze_minutes=5)
    sched = scheduler_for([alarm], T0 - timedelta(seconds=1))
    first = sched.tick(T0)
    assert [e.kind for e in first.ring] == ["alarm"]
    snooze(alarm, T0 + timedelta(seconds=20))  # 7:00:20 에 스누즈
    assert sched.tick(T0 + timedelta(minutes=5, seconds=19)).ring == []
    second = sched.tick(T0 + timedelta(minutes=5, seconds=20, milliseconds=100))
    assert len(second.ring) == 1
    assert second.ring[0].kind == "snooze"
    assert second.ring[0].scheduled == T0 + timedelta(minutes=5, seconds=20)
    assert alarm.snooze_until is None
    assert alarm.snooze_count == 1  # 해제 전까지 횟수 유지


def test_snooze_count_is_reset_by_next_regular_occurrence():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4, 5, 6], snooze_max=2)
    sched = scheduler_for([alarm], T0 - timedelta(seconds=1))
    sched.tick(T0)
    snooze(alarm, T0)
    snooze(alarm, T0)
    assert not can_snooze(alarm)
    alarm.snooze_until = None
    next_day = T0 + timedelta(days=1)
    sched.reset_clock(next_day - timedelta(seconds=1))
    result = sched.tick(next_day)
    assert len(result.ring) == 1
    assert alarm.snooze_count == 0
    assert can_snooze(alarm)


def test_snooze_rings_even_on_holiday():
    """스누즈는 사용자가 직접 요청한 것이므로 휴일 제외 대상이 아니다."""
    calendar = HolidayCalendar(HolidayData(), FixedHolidays({date(2026, 12, 25): "기독탄신일"}))
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4], skip_public_holidays=True)
    alarm.snooze_until = datetime(2026, 12, 25, 7, 5)
    sched = scheduler_for([alarm], datetime(2026, 12, 25, 7, 4, 59), calendar)
    result = sched.tick(datetime(2026, 12, 25, 7, 5, 0, 200000))
    assert [e.kind for e in result.ring] == ["snooze"]


def test_one_shot_alarm_can_still_snooze_after_auto_disable():
    alarm = make_alarm(7, 0, [])
    sched = scheduler_for([alarm], T0 - timedelta(seconds=1))
    sched.tick(T0)
    assert not alarm.enabled
    snooze(alarm, T0)
    result = sched.tick(T0 + timedelta(minutes=5))
    assert [e.kind for e in result.ring] == ["snooze"]


def test_missed_snooze_while_asleep_is_reported_not_rung():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4], snooze_minutes=5)
    alarm.snooze_until = T0 + timedelta(minutes=5)
    alarm.snooze_count = 1
    sched = scheduler_for([alarm], T0 + timedelta(minutes=1))
    result = sched.tick(T0 + timedelta(hours=2))  # 절전에서 2시간 뒤 복귀
    assert result.ring == []
    assert [e.kind for e in result.missed] == ["snooze"]
    assert alarm.snooze_until is None
    assert alarm.snooze_count == 0


def test_arm_clears_snooze():
    alarm = make_alarm()
    snooze(alarm, T0)
    arm(alarm, T0)
    assert alarm.snooze_until is None
    assert alarm.snooze_count == 0
    assert alarm.armed_at == T0


def test_backward_clock_change_clamps_far_snooze():
    alarm = make_alarm(snooze_minutes=5)
    alarm.snooze_until = T0 + timedelta(minutes=5)
    sched = scheduler_for([alarm], T0)
    earlier = T0 - timedelta(hours=3)
    result = sched.tick(earlier)  # 시계를 3시간 뒤로
    assert result.jump_seconds < 0
    assert alarm.snooze_until == earlier + timedelta(minutes=5)
