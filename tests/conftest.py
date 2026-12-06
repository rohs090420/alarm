"""공통 테스트 설정."""

from __future__ import annotations

import os
from datetime import date, datetime

import pytest

# 화면/오디오 장치 없이 실행
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from alarmapp.core.holiday_calendar import HolidayCalendar, KoreanPublicHolidays  # noqa: E402
from alarmapp.core.models import Alarm, HolidayData  # noqa: E402


class FixedHolidays:
    """holidays 패키지 대신 쓰는 고정 공휴일 목록."""

    def __init__(self, days: dict[date, str]) -> None:
        self.days = days

    def holidays_for_year(self, year: int) -> dict[date, str]:
        return {d: n for d, n in self.days.items() if d.year == year}

    def clear(self) -> None:
        pass


@pytest.fixture(scope="session")
def kr_provider() -> KoreanPublicHolidays:
    """실제 holidays.KR 데이터 (세션 동안 캐시 공유)."""
    return KoreanPublicHolidays()


@pytest.fixture
def kr_calendar(kr_provider) -> HolidayCalendar:
    return HolidayCalendar(HolidayData(), provider=kr_provider)


def make_alarm(hour: int = 7, minute: int = 0, days=(), **kwargs) -> Alarm:
    alarm = Alarm(hour=hour, minute=minute, repeat_days=list(days), **kwargs)
    alarm.armed_at = datetime(2000, 1, 1)
    return alarm


@pytest.fixture
def alarm_factory():
    return make_alarm
