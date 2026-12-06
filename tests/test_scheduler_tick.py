"""틱 기반 스케줄러: 정확도, 일회성 자동 해제, 시계 변경, 절전 복귀, 동시 알람."""

from datetime import date, datetime, timedelta

from alarmapp.core.scheduler import AlarmScheduler, KIND_ALARM
from conftest import make_alarm

T0 = datetime(2026, 12, 7, 7, 0)  # 월요일 07:00
TICK = timedelta(milliseconds=250)


def run(sched, start, end, step=TICK):
    events = []
    moment = start
    while moment <= end:
        result = sched.tick(moment)
        events.extend((moment, e) for e in result.ring)
        moment += step
    return events


def test_fires_within_one_second():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=10))
    events = run(sched, T0 - timedelta(seconds=10), T0 + timedelta(seconds=10))
    assert len(events) == 1
    fired_at, event = events[0]
    assert timedelta(0) <= fired_at - T0 < timedelta(seconds=1)
    assert event.kind == KIND_ALARM and not event.missed


def test_repeating_alarm_does_not_fire_twice_in_same_minute():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4, 5, 6])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    events = run(sched, T0 - timedelta(seconds=1), T0 + timedelta(minutes=2))
    assert len(events) == 1
    assert alarm.enabled  # 반복 알람은 계속 켜져 있음


def test_one_shot_alarm_turns_off_after_ringing():
    alarm = make_alarm(7, 0, [])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    result = sched.tick(T0)
    assert len(result.ring) == 1
    assert result.changed
    assert alarm.enabled is False
    # 다음 날 같은 시각에도 다시 울리지 않음
    assert sched.tick(T0 + timedelta(days=1)).ring == []


def test_specific_date_alarm_turns_off_after_ringing():
    alarm = make_alarm(9, 0, date=date(2026, 12, 25))
    moment = datetime(2026, 12, 25, 9, 0)
    sched = AlarmScheduler(lambda: [alarm], now=moment - timedelta(seconds=1))
    assert len(sched.tick(moment).ring) == 1
    assert alarm.enabled is False


def test_alarm_created_after_time_waits_for_next_day():
    alarm = make_alarm(7, 0, [])
    alarm.armed_at = T0 + timedelta(seconds=5)  # 07:00:05 에 만든 07:00 알람
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    assert sched.tick(T0 + timedelta(seconds=10)).ring == []
    assert alarm.enabled
    tomorrow = T0 + timedelta(days=1)
    sched.reset_clock(tomorrow - timedelta(seconds=1))
    assert len(sched.tick(tomorrow).ring) == 1


def test_disabled_alarm_never_fires():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4], enabled=False)
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    assert sched.tick(T0 + timedelta(seconds=1)).ring == []


def test_simultaneous_alarms_fire_in_same_tick():
    a = make_alarm(7, 0, [0, 1, 2, 3, 4], label="A")
    b = make_alarm(7, 0, [], label="B")
    c = make_alarm(7, 1, [0, 1, 2, 3, 4], label="C")
    sched = AlarmScheduler(lambda: [a, b, c], now=T0 - timedelta(seconds=1))
    result = sched.tick(T0 + timedelta(milliseconds=100))
    assert {e.alarm_id for e in result.ring} == {a.id, b.id}


def test_wake_from_sleep_within_grace_rings_immediately():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    sched = AlarmScheduler(lambda: [alarm], grace=timedelta(minutes=10), now=T0 - timedelta(hours=1))
    result = sched.tick(T0 + timedelta(minutes=4))  # 06:00 에 잠들고 07:04 에 깨어남
    assert len(result.ring) == 1
    assert result.missed == []
    assert result.jump_seconds > 0


def test_wake_from_sleep_after_grace_reports_missed():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    once = make_alarm(6, 30, [])
    sched = AlarmScheduler(lambda: [alarm, once], grace=timedelta(minutes=10), now=T0 - timedelta(hours=2))
    result = sched.tick(T0 + timedelta(hours=2))  # 09:00 에 깨어남
    assert result.ring == []
    assert {e.alarm_id for e in result.missed} == {alarm.id, once.id}
    assert all(e.missed for e in result.missed)
    assert alarm.enabled  # 반복 알람은 다음 날을 위해 유지
    assert once.enabled is False  # 놓친 일회성 알람도 꺼짐


def test_long_sleep_reports_only_latest_occurrence():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4, 5, 6])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(days=3))
    result = sched.tick(T0 + timedelta(hours=1))
    assert len(result.missed) == 1
    assert result.missed[0].scheduled == T0


def test_clock_set_backward_does_not_refire():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4, 5, 6])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    assert len(sched.tick(T0).ring) == 1
    back = sched.tick(T0 - timedelta(minutes=30))  # 사용자가 시계를 30분 뒤로
    assert back.ring == [] and back.jump_seconds < 0
    events = run(sched, T0 - timedelta(minutes=30), T0 + timedelta(minutes=1), step=timedelta(seconds=1))
    assert events == []  # 같은 07:00 발생은 다시 울리지 않음


def test_clock_set_forward_past_alarm_rings_if_within_grace():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(minutes=2))
    result = sched.tick(T0 + timedelta(minutes=1))
    assert len(result.ring) == 1


def test_small_backward_adjustment_is_ignored():
    alarm = make_alarm(7, 0, [0, 1, 2, 3, 4])
    sched = AlarmScheduler(lambda: [alarm], now=T0 - timedelta(seconds=1))
    result = sched.tick(T0 - timedelta(seconds=2))  # NTP 가 1초 뒤로 보정
    assert result.jump_seconds == 0
    assert sched.last_tick == T0 - timedelta(seconds=1)
    assert len(sched.tick(T0).ring) == 1


def test_date_change_is_reported_at_midnight():
    sched = AlarmScheduler(lambda: [], now=datetime(2026, 12, 7, 23, 59, 59, 900000))
    assert sched.tick(datetime(2026, 12, 8, 0, 0, 0, 100000)).date_changed
    assert not sched.tick(datetime(2026, 12, 8, 0, 0, 0, 350000)).date_changed


def test_alarm_list_changes_are_seen_each_tick():
    alarms = []
    sched = AlarmScheduler(lambda: alarms, now=T0 - timedelta(seconds=2))
    sched.tick(T0 - timedelta(seconds=1))
    alarms.append(make_alarm(7, 0, [0, 1, 2, 3, 4]))
    assert len(sched.tick(T0).ring) == 1
