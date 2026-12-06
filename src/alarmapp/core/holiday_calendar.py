"""공휴일 + 사용자 휴일 판정.

* 기본 공휴일: holidays 패키지의 holidays.KR (설날·추석 같은 음력 공휴일, 대체공휴일 포함,
  인터넷 연결 불필요). 연도별로 캐시한다.
* 사용자가 직접 추가한 "공휴일"(임시공휴일 등)은 기본 공휴일과 같이 취급한다.
* 사용자가 등록한 "내 휴일"(방학, 휴가 ...)은 별도로 취급한다.
* 기본 공휴일 중 사용자가 예외로 지정한 날짜는 공휴일로 보지 않는다(알람이 울림).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Callable, Protocol

from .models import Alarm, HolidayData

log = logging.getLogger(__name__)

SKIP_PUBLIC = "public"
SKIP_PERSONAL = "personal"


@dataclass(frozen=True)
class SkipReason:
    kind: str  # SKIP_PUBLIC | SKIP_PERSONAL
    name: str

    def describe(self) -> str:
        prefix = "공휴일" if self.kind == SKIP_PUBLIC else "내 휴일"
        return f"{prefix}({self.name})"


@dataclass(frozen=True)
class DayInfo:
    public: tuple[str, ...]  # 적용 중인 공휴일 이름 (기본 + 사용자 추가)
    personal: tuple[str, ...]  # 내 휴일 이름
    ignored_public: str | None  # 예외 처리된 기본 공휴일 이름

    @property
    def is_public(self) -> bool:
        return bool(self.public)

    @property
    def is_personal(self) -> bool:
        return bool(self.personal)


class PublicHolidayProvider(Protocol):
    def holidays_for_year(self, year: int) -> dict[date, str]: ...

    def clear(self) -> None: ...


class KoreanPublicHolidays:
    """holidays.KR 을 연도별로 캐시해서 제공한다."""

    def __init__(self, loader: Callable[[int], dict[date, str]] | None = None) -> None:
        self._loader = loader or self._load_from_package
        self._cache: dict[int, dict[date, str]] = {}
        self.last_error: str | None = None

    @staticmethod
    def _load_from_package(year: int) -> dict[date, str]:
        import holidays  # PyInstaller: --collect-all holidays 필요 (국가 모듈 동적 로딩)

        data = holidays.country_holidays("KR", years=year, language="ko")
        return {d: str(name) for d, name in data.items() if d.year == year}

    def holidays_for_year(self, year: int) -> dict[date, str]:
        cached = self._cache.get(year)
        if cached is not None:
            return cached
        try:
            result = dict(self._loader(year))
            self.last_error = None
        except Exception as exc:  # 패키지 누락 등 → 공휴일 없이 동작 (프로그램은 계속)
            log.exception("공휴일 데이터를 불러오지 못했습니다 (%s)", year)
            self.last_error = f"{type(exc).__name__}: {exc}"
            result = {}
        self._cache[year] = result
        return result

    def clear(self) -> None:
        self._cache.clear()


class HolidayCalendar:
    def __init__(
        self,
        data: HolidayData | None = None,
        provider: PublicHolidayProvider | None = None,
    ) -> None:
        self.provider: PublicHolidayProvider = provider or KoreanPublicHolidays()
        self.data = data or HolidayData()
        self._day_cache: dict[date, DayInfo] = {}

    # ----- 데이터 갱신 -----
    def set_data(self, data: HolidayData) -> None:
        self.data = data
        self._day_cache.clear()

    def refresh(self) -> None:
        """자정이 지났거나 데이터가 바뀌었을 때 캐시를 비운다."""
        self._day_cache.clear()
        self.provider.clear()

    # ----- 조회 -----
    def builtin_name(self, day: date) -> str | None:
        """예외 설정과 무관한 기본 공휴일 이름."""
        return self.provider.holidays_for_year(day.year).get(day)

    def builtin_holidays(self, year: int) -> list[tuple[date, str]]:
        return sorted(self.provider.holidays_for_year(year).items())

    def day_info(self, day: date) -> DayInfo:
        cached = self._day_cache.get(day)
        if cached is not None:
            return cached
        public: list[str] = []
        ignored: str | None = None
        builtin = self.builtin_name(day)
        if builtin:
            if day in self.data.ignored_public:
                ignored = builtin
            else:
                public.append(builtin)
        personal: list[str] = []
        for holiday in self.data.holidays:
            if holiday.occurs_on(day):
                (public if holiday.is_public else personal).append(holiday.name)
        info = DayInfo(tuple(public), tuple(personal), ignored)
        self._day_cache[day] = info
        return info

    def public_holiday_name(self, day: date) -> str | None:
        names = self.day_info(day).public
        return names[0] if names else None

    def personal_holiday_names(self, day: date) -> tuple[str, ...]:
        return self.day_info(day).personal

    def is_public_holiday(self, day: date) -> bool:
        return self.day_info(day).is_public

    def is_personal_holiday(self, day: date) -> bool:
        return self.day_info(day).is_personal

    def skip_reason(self, alarm: Alarm, day: date) -> SkipReason | None:
        """이 알람이 해당 날짜에 휴일이라서 건너뛰어야 하면 이유를, 아니면 None.

        요일 반복 알람에만 적용한다. 특정 날짜 알람, 요일 없는 한 번 알람, 스누즈는
        사용자가 직접 지정한 것이므로 휴일이어도 울린다.
        """
        if not alarm.is_repeating:
            return None
        if not (alarm.skip_public_holidays or alarm.skip_custom_holidays):
            return None
        info = self.day_info(day)
        if alarm.skip_public_holidays and info.public:
            return SkipReason(SKIP_PUBLIC, info.public[0])
        if alarm.skip_custom_holidays and info.personal:
            return SkipReason(SKIP_PERSONAL, info.personal[0])
        return None
