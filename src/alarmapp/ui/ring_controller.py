"""알람 울림 처리: 소리 재생 + 팝업 + 스누즈/해제 + 자동 정지.

같은 시각에 여러 알람이 겹치면 하나의 팝업에 모두 표시하고, 해제/스누즈는 한 번에 처리한다.
이미 울리는 중에 다른 알람이 오면 같은 팝업에 추가한다.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ..controller import AlarmController
from ..core.models import Alarm
from ..core.scheduler import KIND_SNOOZE, FireEvent, can_snooze, snooze_remaining
from ..core.timefmt import format_clock, format_time
from ..services import winapi
from ..services.audio import AudioEngine
from .ring_window import RingItem, RingWindow

log = logging.getLogger(__name__)

Notifier = Callable[[str, str], None]


class RingController(QObject):
    session_started = Signal()
    session_ended = Signal()

    def __init__(
        self,
        controller: AlarmController,
        audio: AudioEngine,
        notify: Notifier | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.audio = audio
        self.notify = notify or (lambda title, text: None)
        self.window: RingWindow | None = None
        self.events: list[FireEvent] = []
        self.warning: str | None = None
        self._deadline: float | None = None
        self._auto_stop_minutes = 0
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._on_timer)

    @property
    def active(self) -> bool:
        return bool(self.events)

    def alarms(self) -> list[Alarm]:
        result = []
        for event in self.events:
            alarm = self.controller.alarm_by_id(event.alarm_id)
            if alarm is not None:
                result.append(alarm)
        return result

    # ------------------------------------------------------------------
    def start(self, events: list[FireEvent]) -> None:
        fresh = [e for e in events if self.controller.alarm_by_id(e.alarm_id) is not None]
        if not fresh:
            return
        first_session = not self.events
        known = {e.alarm_id: i for i, e in enumerate(self.events)}
        for event in fresh:
            if event.alarm_id in known:
                self.events[known[event.alarm_id]] = event
            else:
                known[event.alarm_id] = len(self.events)
                self.events.append(event)

        if first_session:
            alarm = self.controller.alarm_by_id(self.events[0].alarm_id)
            assert alarm is not None
            self._start_sound(alarm)
            winapi.keep_awake(True)
            self.window = RingWindow(self.controller.settings.use_24h)
            self.window.snooze_clicked.connect(self.snooze)
            self.window.dismiss_clicked.connect(self.dismiss)
            self._timer.start()
            self.session_started.emit()
        elif self.audio.last_result is not None and not self.audio.last_result.playing:
            alarm = self.controller.alarm_by_id(fresh[0].alarm_id)
            if alarm is not None:
                self._start_sound(alarm)  # 소리가 안 나고 있었다면 새 알람으로 다시 시도

        self._refresh_window()
        assert self.window is not None
        self.window.show_ring()
        labels = ", ".join(a.display_label() for a in self.alarms())
        log.info("알람 울림: %s (소리: %s)", labels, self.audio.last_result.source if self.audio.last_result else "-")
        self.notify("알람", f"{format_time_now(self.controller)} · {labels}")

    def _start_sound(self, alarm: Alarm) -> None:
        path = self.controller.sound_path(alarm)
        result = self.audio.play(
            path,
            volume=alarm.volume,
            loop=alarm.loop_sound,
            fade_in_seconds=alarm.fade_in_seconds if alarm.fade_in else 0,
            display_name=alarm.sound_name or (path.name if path else None),
            owner="ring",
        )
        self.warning = result.warning
        if result.warning:
            log.warning("알람 소리 대체: %s", result.warning)
        self._auto_stop_minutes = alarm.auto_stop_minutes
        self._deadline = time.monotonic() + alarm.auto_stop_minutes * 60 if alarm.auto_stop_minutes > 0 else None

    def _refresh_window(self) -> None:
        if self.window is None:
            return
        use_24h = self.controller.settings.use_24h
        items: list[RingItem] = []
        for event in self.events:
            alarm = self.controller.alarm_by_id(event.alarm_id)
            if alarm is None:
                continue
            detail = f"{format_time(event.scheduled.hour, event.scheduled.minute, use_24h)} 알람"
            if event.kind == KIND_SNOOZE:
                detail = f"스누즈 {alarm.snooze_count}회째 · {detail}"
            items.append(RingItem(alarm.display_label(), detail))
        self.window.set_items(items)
        self.window.set_warning(self.warning)

        alarms = self.alarms()
        snoozable = [a for a in alarms if can_snooze(a)]
        if not snoozable:
            used_up = any(a.snooze_enabled for a in alarms)
            self.window.set_snooze("스누즈 횟수 초과" if used_up else "스누즈 없음", False)
        else:
            minutes = {a.snooze_minutes for a in snoozable}
            text = f"스누즈 {minutes.pop()}분" if len(minutes) == 1 else "스누즈"
            if len(snoozable) == 1:
                left = snooze_remaining(snoozable[0])
                if left is not None:
                    text += f" ({left}회 남음)"
            self.window.set_snooze(text, True)

    # ------------------------------------------------------------------
    def snooze(self) -> None:
        if not self.events:
            return
        use_24h = self.controller.settings.use_24h
        messages = []
        for event in list(self.events):
            alarm = self.controller.alarm_by_id(event.alarm_id)
            if alarm is None:
                continue
            if can_snooze(alarm):
                until = self.controller.snooze_alarm(alarm.id)
                if until is not None:
                    messages.append(f"{alarm.display_label()} → {format_clock(until, use_24h)}")
            else:
                self.controller.dismiss_alarm(alarm.id)
        self._end()
        if messages:
            self.notify("스누즈", "다시 울림: " + ", ".join(messages))

    def dismiss(self) -> None:
        for event in list(self.events):
            self.controller.dismiss_alarm(event.alarm_id)
        self._end()

    def _end(self) -> None:
        self._timer.stop()
        self.audio.stop_if_owner("ring")
        winapi.keep_awake(False)
        self.events.clear()
        self.warning = None
        self._deadline = None
        if self.window is not None:
            self.window.close_ring()
            self.window = None
        self.session_ended.emit()

    def _on_timer(self) -> None:
        self.audio.update()
        if self._deadline is not None and time.monotonic() >= self._deadline:
            labels = ", ".join(a.display_label() for a in self.alarms())
            minutes = self._auto_stop_minutes
            log.info("알람 자동 정지 (%s분): %s", minutes, labels)
            self.dismiss()
            self.notify("알람 자동 정지", f"{minutes}분 동안 응답이 없어 알람을 껐습니다: {labels}")


def format_time_now(controller: AlarmController) -> str:
    now = controller.clock()
    return format_time(now.hour, now.minute, controller.settings.use_24h)
