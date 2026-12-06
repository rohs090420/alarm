"""앱의 중심 상태(알람, 설정, 휴일)를 관리하고 저장/스케줄러/OS 연동을 묶는다.

UI 는 이 컨트롤러의 메서드로만 데이터를 바꾸고, 시그널을 받아 화면을 갱신한다.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal

from .core.holiday_calendar import HolidayCalendar, PublicHolidayProvider
from .core.models import Alarm, AppSettings, CustomHoliday, HolidayData
from .core.recurrence import NextOccurrence, find_next
from .core.scheduler import (
    AlarmScheduler,
    FireEvent,
    TickResult,
    arm,
    dismiss,
    next_alarm,
    next_ring_time,
    snooze,
)
from .services import autostart
from .services.scheduler_service import SchedulerService
from .services.storage import Storage
from .services.winapi import WakeTimer

log = logging.getLogger(__name__)

WAKE_AHEAD = timedelta(seconds=20)  # 절전 해제는 알람보다 조금 일찍


class AlarmController(QObject):
    alarms_changed = Signal()
    settings_changed = Signal()
    holidays_changed = Signal()
    ring = Signal(list)  # list[FireEvent] - 지금 울려야 할 알람
    missed = Signal(list)  # list[FireEvent] - 놓친 알람
    date_changed = Signal()

    def __init__(
        self,
        storage: Storage,
        *,
        provider: PublicHolidayProvider | None = None,
        clock: Callable[[], datetime] = datetime.now,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.storage = storage
        self.clock = clock
        self.settings: AppSettings = storage.load_settings()
        self.alarms: list[Alarm] = storage.load_alarms()
        self.holiday_data: HolidayData = storage.load_holidays()
        self.calendar = HolidayCalendar(self.holiday_data, provider)
        self.scheduler = AlarmScheduler(
            lambda: self.alarms,
            self.calendar,
            grace=timedelta(minutes=self.settings.missed_grace_minutes),
            now=clock(),
        )
        self.service = SchedulerService(self.scheduler, storage, clock, self)
        self.service.ticked.connect(self._on_tick)
        self.wake_timer = WakeTimer()
        self.missed_events: list[FireEvent] = []
        self._normalize_loaded_alarms()

    # ------------------------------------------------------------------
    # 수명 주기
    # ------------------------------------------------------------------
    def start(self) -> None:
        self.storage.cleanup_sounds(self.alarms)
        try:
            if self.settings.autostart:
                autostart.sync(True, self.settings.start_minimized)
        except autostart.AutostartError as exc:
            log.warning("자동 실행 경로 갱신 실패: %s", exc)
        self.service.start()
        self._update_wake_timer()

    def shutdown(self) -> None:
        self.service.stop()
        self.save_alarms()
        self.wake_timer.close()

    def check_now(self) -> TickResult:
        return self.service.check_now()

    def on_system_resume(self) -> None:
        self.service.on_system_resume()

    def _normalize_loaded_alarms(self) -> None:
        now = self.clock()
        for alarm in self.alarms:
            if alarm.armed_at is None:
                alarm.armed_at = now

    def _on_tick(self, result: TickResult) -> None:
        if result.changed:
            self.save_alarms()
            self.alarms_changed.emit()
        if result.date_changed:
            self.date_changed.emit()
        if result.missed:
            self.missed_events.extend(result.missed)
            self.missed.emit(result.missed)
        if result.ring:
            self.ring.emit(result.ring)
        if result.changed or result.date_changed or result.jump_seconds:
            self._update_wake_timer()

    # ------------------------------------------------------------------
    # 조회
    # ------------------------------------------------------------------
    def alarm_by_id(self, alarm_id: str) -> Alarm | None:
        return next((a for a in self.alarms if a.id == alarm_id), None)

    def sorted_alarms(self) -> list[Alarm]:
        return sorted(self.alarms, key=lambda a: (a.hour, a.minute, a.second, a.display_label(), a.id))

    def next_alarm(self, now: datetime | None = None) -> tuple[Alarm, datetime, str] | None:
        return next_alarm(self.alarms, now or self.clock(), self.calendar)

    def next_ring_time(self, alarm: Alarm, now: datetime | None = None) -> tuple[datetime, str] | None:
        return next_ring_time(alarm, now or self.clock(), self.calendar)

    def next_occurrence_info(self, alarm: Alarm, now: datetime | None = None) -> NextOccurrence:
        after = now or self.clock()
        if alarm.armed_at is not None and alarm.armed_at > after:
            after = alarm.armed_at
        return find_next(alarm, after, self.calendar)

    def sound_path(self, alarm: Alarm) -> Path | None:
        return self.storage.sound_path(alarm)

    def sound_missing(self, alarm: Alarm) -> bool:
        return self.storage.sound_missing(alarm)

    # ------------------------------------------------------------------
    # 알람 편집
    # ------------------------------------------------------------------
    def new_alarm_template(self) -> Alarm:
        now = self.clock()
        start = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        return Alarm(
            hour=start.hour,
            minute=0,
            volume=self.settings.default_volume,
            snooze_minutes=self.settings.default_snooze_minutes,
            snooze_max=self.settings.default_snooze_max,
        )

    def _apply_sound(self, alarm: Alarm, sound_source: Path | None) -> None:
        if sound_source is not None:
            stored, display = self.storage.import_sound(Path(sound_source))
            alarm.sound_file, alarm.sound_name = stored, display

    def add_alarm(self, alarm: Alarm, sound_source: Path | None = None) -> Alarm:
        self._apply_sound(alarm, sound_source)
        alarm.enabled = True
        arm(alarm, self.clock())
        self.alarms.append(alarm)
        self._alarms_edited()
        return alarm

    def update_alarm(self, alarm: Alarm, sound_source: Path | None = None) -> None:
        self._apply_sound(alarm, sound_source)
        for index, existing in enumerate(self.alarms):
            if existing.id == alarm.id:
                alarm.enabled = True  # 수정하면 다시 켬 (스마트폰 알람과 동일)
                arm(alarm, self.clock())
                self.alarms[index] = alarm
                break
        else:
            raise KeyError(alarm.id)
        self._alarms_edited()

    def delete_alarm(self, alarm_id: str) -> None:
        self.alarms = [a for a in self.alarms if a.id != alarm_id]
        self._alarms_edited()

    def duplicate_alarm(self, alarm_id: str) -> Alarm | None:
        source = self.alarm_by_id(alarm_id)
        if source is None:
            return None
        clone = source.duplicate()
        arm(clone, self.clock())
        self.alarms.append(clone)
        self._alarms_edited()
        return clone

    def set_enabled(self, alarm_id: str, enabled: bool) -> None:
        alarm = self.alarm_by_id(alarm_id)
        if alarm is None or (alarm.enabled == enabled and not alarm.is_snoozing):
            return
        alarm.enabled = enabled
        if enabled:
            arm(alarm, self.clock())
        else:
            dismiss(alarm)
        self._alarms_edited(cleanup=False)

    def create_test_alarm(self, delay: timedelta = timedelta(minutes=1)) -> Alarm:
        """개발용: 지금부터 delay 뒤(기본 1분)에 울리는 일회성 알람."""
        self.alarms = [a for a in self.alarms if not a.is_test]
        target = (self.clock() + delay).replace(microsecond=0)
        alarm = self.new_alarm_template()
        alarm.hour, alarm.minute, alarm.second = target.hour, target.minute, target.second
        alarm.date = target.date()
        alarm.label = "테스트 알람"
        alarm.is_test = True
        alarm.snooze_minutes = 1
        return self.add_alarm(alarm)

    # ----- 울림 중 조작 -----
    def snooze_alarm(self, alarm_id: str) -> datetime | None:
        alarm = self.alarm_by_id(alarm_id)
        if alarm is None:
            return None
        until = snooze(alarm, self.clock())
        if until is None:
            dismiss(alarm)
        self._alarms_edited(cleanup=False)
        return until

    def dismiss_alarm(self, alarm_id: str) -> None:
        alarm = self.alarm_by_id(alarm_id)
        if alarm is None:
            return
        dismiss(alarm)
        self._alarms_edited(cleanup=False)

    def clear_missed(self) -> None:
        self.missed_events.clear()

    def save_alarms(self) -> None:
        try:
            self.storage.save_alarms(self.alarms)
        except OSError:
            log.exception("알람 저장 실패")

    def _alarms_edited(self, cleanup: bool = True) -> None:
        self.save_alarms()
        if cleanup:
            self.storage.cleanup_sounds(self.alarms)
        self.alarms_changed.emit()
        self._update_wake_timer()

    # ------------------------------------------------------------------
    # 휴일
    # ------------------------------------------------------------------
    def add_holiday(self, holiday: CustomHoliday) -> None:
        self.holiday_data.holidays.append(holiday)
        self._holidays_edited()

    def update_holiday(self, holiday: CustomHoliday) -> None:
        for index, existing in enumerate(self.holiday_data.holidays):
            if existing.id == holiday.id:
                self.holiday_data.holidays[index] = holiday
                break
        else:
            self.holiday_data.holidays.append(holiday)
        self._holidays_edited()

    def delete_holiday(self, holiday_id: str) -> None:
        self.holiday_data.holidays = [h for h in self.holiday_data.holidays if h.id != holiday_id]
        self._holidays_edited()

    def import_holidays(self, holidays: list[CustomHoliday]) -> int:
        existing = {(h.name, h.start, h.end, h.yearly, h.kind) for h in self.holiday_data.holidays}
        added = 0
        for holiday in holidays:
            key = (holiday.name, holiday.start, holiday.end, holiday.yearly, holiday.kind)
            if key in existing:
                continue
            existing.add(key)
            self.holiday_data.holidays.append(holiday)
            added += 1
        if added:
            self._holidays_edited()
        return added

    def set_ignored_public(self, days: set[date]) -> None:
        self.holiday_data.ignored_public = set(days)
        self._holidays_edited()

    def _holidays_edited(self) -> None:
        try:
            self.storage.save_holidays(self.holiday_data)
        except OSError:
            log.exception("휴일 저장 실패")
        self.calendar.set_data(self.holiday_data)
        self.holidays_changed.emit()
        self.alarms_changed.emit()  # 건너뜀 안내, 다음 알람 시각이 바뀔 수 있음
        self._update_wake_timer()

    # ------------------------------------------------------------------
    # 설정
    # ------------------------------------------------------------------
    def apply_settings(self, new: AppSettings) -> list[str]:
        """설정을 적용한다. 일부 실패(예: 레지스트리)는 메시지 목록으로 돌려준다."""
        errors: list[str] = []
        old = self.settings
        if (new.autostart, new.start_minimized) != (old.autostart, old.start_minimized) or (
            new.autostart and not autostart.is_enabled()
        ):
            if autostart.is_supported():
                try:
                    autostart.set_enabled(new.autostart, new.start_minimized)
                except autostart.AutostartError as exc:
                    errors.append(str(exc))
                    new.autostart = autostart.is_enabled()
            elif new.autostart:
                errors.append("자동 실행은 Windows 에서만 지원됩니다.")
                new.autostart = False
        self.settings = new
        self.scheduler.grace = timedelta(minutes=new.missed_grace_minutes)
        try:
            self.storage.save_settings(new)
        except OSError as exc:
            errors.append(f"설정을 저장하지 못했습니다: {exc}")
        self.settings_changed.emit()
        self._update_wake_timer()
        return errors

    def autostart_registered(self) -> bool:
        return autostart.is_enabled() if autostart.is_supported() else False

    # ------------------------------------------------------------------
    # 절전 해제 타이머
    # ------------------------------------------------------------------
    def _update_wake_timer(self) -> None:
        if not (self.settings.wake_from_sleep and self.wake_timer.supported):
            if self.wake_timer.armed_for is not None:
                self.wake_timer.cancel()
            return
        upcoming = self.next_alarm()
        if upcoming is None:
            self.wake_timer.cancel()
            return
        when = upcoming[1] - WAKE_AHEAD
        if self.wake_timer.armed_for != when:
            if not self.wake_timer.set(when):
                log.warning("절전 해제 타이머를 설정하지 못했습니다")
