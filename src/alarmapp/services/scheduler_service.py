"""스케줄러를 Qt 타이머로 구동하는 서비스.

* 250ms 마다 core.scheduler.AlarmScheduler.tick(현재 시각) 호출 → 1초 이내 정확도
* 30초마다 "마지막 동작 시각"을 저장해, 프로그램이 꺼져 있던 동안 놓친 알람을 다음 실행 때 알림
* 절전 복귀 신호를 받으면 즉시 다시 확인
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from ..core.scheduler import AlarmScheduler, TickResult
from .storage import Storage

log = logging.getLogger(__name__)

TICK_MS = 250
ALIVE_SAVE_INTERVAL = timedelta(seconds=30)
MISSED_LOOKBACK = timedelta(hours=24)  # 이보다 오래 꺼져 있었으면 놓친 알람을 따지지 않음


class SchedulerService(QObject):
    ticked = Signal(object)  # TickResult
    resumed = Signal()

    def __init__(
        self,
        scheduler: AlarmScheduler,
        storage: Storage,
        clock: Callable[[], datetime] = datetime.now,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.scheduler = scheduler
        self.storage = storage
        self.clock = clock
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.check_now)
        self._last_alive_saved: datetime | None = None

    def start(self) -> None:
        now = self.clock()
        last_alive = self.storage.load_last_alive()
        if last_alive is not None and timedelta(0) < now - last_alive <= MISSED_LOOKBACK:
            log.info("마지막 동작 시각 %s 부터 놓친 알람을 확인합니다", last_alive)
            self.scheduler.reset_clock(last_alive)
        else:
            self.scheduler.reset_clock(now)
        self._timer.start()
        QTimer.singleShot(0, self.check_now)

    def stop(self) -> None:
        self._timer.stop()
        self.storage.save_last_alive(self.clock(), clean_exit=True)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def check_now(self) -> TickResult:
        now = self.clock()
        try:
            result = self.scheduler.tick(now)
        except Exception:  # 스케줄러 오류로 프로그램이 죽지 않게
            log.exception("스케줄러 틱 처리 중 오류")
            result = TickResult()
        if result.jump_seconds:
            log.info("시계 변화 감지: %.1f초 (절전 복귀 또는 시간 변경)", result.jump_seconds)
        self._save_alive(now)
        self.ticked.emit(result)
        return result

    def on_system_resume(self) -> None:
        log.info("절전 모드에서 복귀 → 알람 즉시 확인")
        self.check_now()
        self.resumed.emit()

    def _save_alive(self, now: datetime) -> None:
        last = self._last_alive_saved
        if last is None or abs(now - last) >= ALIVE_SAVE_INTERVAL:
            self.storage.save_last_alive(now)
            self._last_alive_saved = now
