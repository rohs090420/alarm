"""틱 기반 알람 스케줄러 (Qt 에 의존하지 않는 순수 로직).

동작 방식
---------
타이머가 짧은 간격(기본 250ms)으로 tick(now) 를 호출한다. 매 틱마다 "지난 틱 시각 ~ 현재
시각" 구간에 들어오는 발생 시각이 있는지 현재 벽시계 시각과 직접 비교한다. 다음 알람 시각을
미리 계산해 타이머를 맞춰 두는 방식이 아니므로 다음 상황에도 오작동하지 않는다.

* 시스템 시간을 앞으로 바꾸거나 절전 모드에서 깨어남: 건너뛴 구간의 알람을 찾아서
  유예 시간(기본 10분) 이내면 바로 울리고, 더 늦었으면 "놓친 알람"으로 알린다.
* 시스템 시간을 뒤로 바꿈: 구간이 비므로 아무것도 울리지 않는다. 같은 발생 시각은
  last_fired 로 중복을 막아 두 번 울리지 않는다. 미래로 밀린 스누즈/무장 시각은 보정한다.
* 날짜가 바뀜: 휴일 캐시를 갱신한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Callable, Iterable

from .models import Alarm
from .recurrence import next_occurrence

if TYPE_CHECKING:
    from .holiday_calendar import HolidayCalendar

KIND_ALARM = "alarm"
KIND_SNOOZE = "snooze"

DEFAULT_GRACE = timedelta(minutes=10)
BACKWARD_TOLERANCE = timedelta(seconds=2)  # 이보다 작게 뒤로 간 시계(NTP 보정)는 무시
JUMP_THRESHOLD = timedelta(seconds=30)  # 틱 간격이 이보다 크면 절전 복귀/시계 변경으로 봄
MAX_CATCHUP_STEPS = 400


@dataclass(frozen=True)
class FireEvent:
    alarm_id: str
    kind: str  # KIND_ALARM | KIND_SNOOZE
    scheduled: datetime  # 원래 울려야 했던 시각
    missed: bool  # 유예 시간보다 늦게 발견됨 → 울리지 않고 알림만
    late_seconds: float = 0.0


@dataclass
class TickResult:
    ring: list[FireEvent] = field(default_factory=list)
    missed: list[FireEvent] = field(default_factory=list)
    changed: bool = False  # 알람 상태가 바뀜 → 저장 필요
    date_changed: bool = False
    jump_seconds: float = 0.0  # 양수: 앞으로 건너뜀, 음수: 시계가 뒤로 감


# ---------------------------------------------------------------------------
# 스누즈 / 해제 / 무장
# ---------------------------------------------------------------------------

def can_snooze(alarm: Alarm) -> bool:
    if not alarm.snooze_enabled:
        return False
    return alarm.snooze_max == 0 or alarm.snooze_count < alarm.snooze_max


def snooze_remaining(alarm: Alarm) -> int | None:
    """남은 스누즈 횟수 (None = 무제한)."""
    if alarm.snooze_max == 0:
        return None
    return max(0, alarm.snooze_max - alarm.snooze_count)


def snooze(alarm: Alarm, now: datetime) -> datetime | None:
    """스누즈를 걸고 다시 울릴 시각을 돌려준다. 횟수를 다 썼으면 None."""
    if not can_snooze(alarm):
        return None
    alarm.snooze_count += 1
    alarm.snooze_until = now + timedelta(minutes=alarm.snooze_minutes)
    return alarm.snooze_until


def dismiss(alarm: Alarm) -> None:
    """알람 해제: 스누즈 상태를 초기화한다."""
    alarm.snooze_until = None
    alarm.snooze_count = 0


def arm(alarm: Alarm, now: datetime) -> None:
    """알람을 켜거나 수정했을 때 호출. now 이전의 발생은 울리지 않는다."""
    alarm.armed_at = now
    alarm.snooze_until = None
    alarm.snooze_count = 0


def next_ring_time(
    alarm: Alarm, now: datetime, calendar: "HolidayCalendar | None" = None
) -> tuple[datetime, str] | None:
    """다음에 실제로 울릴 시각과 종류 (스누즈 포함). 없으면 None."""
    candidates: list[tuple[datetime, str]] = []
    if alarm.snooze_until is not None:
        candidates.append((alarm.snooze_until, KIND_SNOOZE))
    if alarm.enabled:
        after = now
        if alarm.armed_at is not None and alarm.armed_at > after:
            after = alarm.armed_at
        moment = next_occurrence(alarm, after, calendar)
        if moment is not None:
            candidates.append((moment, KIND_ALARM))
    return min(candidates, key=lambda c: c[0]) if candidates else None


def next_alarm(
    alarms: Iterable[Alarm], now: datetime, calendar: "HolidayCalendar | None" = None
) -> tuple[Alarm, datetime, str] | None:
    best: tuple[Alarm, datetime, str] | None = None
    for alarm in alarms:
        ring = next_ring_time(alarm, now, calendar)
        if ring is None:
            continue
        if best is None or ring[0] < best[1]:
            best = (alarm, ring[0], ring[1])
    return best


# ---------------------------------------------------------------------------
# 스케줄러
# ---------------------------------------------------------------------------

class AlarmScheduler:
    def __init__(
        self,
        alarms: Callable[[], Iterable[Alarm]],
        calendar: "HolidayCalendar | None" = None,
        *,
        grace: timedelta = DEFAULT_GRACE,
        now: datetime | None = None,
    ) -> None:
        self._alarms = alarms
        self.calendar = calendar
        self.grace = grace
        self.last_tick: datetime = now or datetime.now()

    def reset_clock(self, moment: datetime) -> None:
        """검사 구간의 시작점을 지정한다 (예: 프로그램이 꺼져 있던 동안의 놓친 알람 확인)."""
        self.last_tick = moment

    def tick(self, now: datetime) -> TickResult:
        result = TickResult()
        prev = self.last_tick

        if now.date() != prev.date():
            result.date_changed = True
            if self.calendar is not None:
                self.calendar.refresh()

        if now < prev:
            if prev - now <= BACKWARD_TOLERANCE:
                return result  # 미세한 보정: 구간을 비워 두고 시계가 따라올 때까지 대기
            # 시계가 크게 뒤로 감 → 아무것도 울리지 않고 기준점을 옮긴다
            result.jump_seconds = (now - prev).total_seconds()
            result.changed = self._clamp_future_state(now)
            self.last_tick = now
            return result

        if now - prev > JUMP_THRESHOLD:
            result.jump_seconds = (now - prev).total_seconds()

        for alarm in list(self._alarms()):
            self._check_snooze(alarm, now, result)
            self._check_regular(alarm, prev, now, result)

        self.last_tick = now
        return result

    # ----- 내부 -----
    def _emit(self, result: TickResult, event: FireEvent) -> None:
        (result.missed if event.missed else result.ring).append(event)

    def _check_snooze(self, alarm: Alarm, now: datetime, result: TickResult) -> None:
        if alarm.snooze_until is None or now < alarm.snooze_until:
            return
        late = now - alarm.snooze_until
        missed = late > self.grace
        event = FireEvent(alarm.id, KIND_SNOOZE, alarm.snooze_until, missed, late.total_seconds())
        alarm.snooze_until = None
        if missed:
            alarm.snooze_count = 0
        result.changed = True
        self._emit(result, event)

    def _check_regular(self, alarm: Alarm, prev: datetime, now: datetime, result: TickResult) -> None:
        if not alarm.enabled:
            return
        start = prev
        if alarm.armed_at is not None and alarm.armed_at > start:
            start = alarm.armed_at
        if start >= now:
            return
        moment = next_occurrence(alarm, start, self.calendar)
        if moment is None or moment > now:
            return
        # 구간이 길면(절전 등) 여러 번의 발생이 있을 수 있다 → 가장 최근 것만 처리
        latest = moment
        for _ in range(MAX_CATCHUP_STEPS):
            following = next_occurrence(alarm, latest, self.calendar)
            if following is None or following > now:
                break
            latest = following
        if alarm.last_fired is not None and latest == alarm.last_fired:
            return  # 이미 처리한 발생 (시계가 뒤로 갔다가 다시 온 경우)

        late = now - latest
        missed = late > self.grace
        alarm.last_fired = latest
        alarm.snooze_until = None
        alarm.snooze_count = 0
        if alarm.is_one_shot:
            alarm.enabled = False  # 한 번 알람은 울린 뒤 자동으로 꺼짐
        result.changed = True
        self._emit(result, FireEvent(alarm.id, KIND_ALARM, latest, missed, late.total_seconds()))

    def _clamp_future_state(self, now: datetime) -> bool:
        changed = False
        for alarm in self._alarms():
            if alarm.armed_at is not None and alarm.armed_at > now:
                alarm.armed_at = now
                changed = True
            if alarm.snooze_until is not None:
                limit = now + timedelta(minutes=alarm.snooze_minutes)
                if alarm.snooze_until > limit:
                    alarm.snooze_until = limit
                    changed = True
        return changed
