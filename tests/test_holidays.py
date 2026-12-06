"""공휴일 / 사용자 휴일 제외 로직.

실제 holidays.KR 데이터를 사용한다 (인터넷 불필요).
* 2024 설날: 2/9(금)~2/11(일), 2/12(월) 대체공휴일
* 2025: 10/3(금) 개천절, 10/5(일)~10/7(화) 추석, 10/8(수) 대체공휴일, 10/9(목) 한글날
* 2026 설날: 2/16(월)~2/18(수), 2026 추석: 9/24(목)~9/26(토)
* 2026: 3/2(월) 삼일절 대체공휴일, 12/25(금) 기독탄신일
"""

from datetime import date, datetime, timedelta

import pytest

from alarmapp.core.holiday_calendar import SKIP_PERSONAL, SKIP_PUBLIC, HolidayCalendar
from alarmapp.core.models import (
    HOLIDAY_KIND_PUBLIC,
    CustomHoliday,
    HolidayData,
)
from alarmapp.core.recurrence import MAX_SEARCH_DAYS, find_next, next_occurrence
from alarmapp.core.scheduler import AlarmScheduler
from conftest import FixedHolidays, make_alarm

WEEKDAYS = [0, 1, 2, 3, 4]


def weekday_alarm(**kwargs):
    return make_alarm(7, 0, WEEKDAYS, **kwargs)


def calendar_with(kr_provider, *holidays, ignored=()):
    return HolidayCalendar(HolidayData(list(holidays), set(ignored)), provider=kr_provider)


# ---------------------------------------------------------------------------
# 기본 공휴일 데이터 (holidays.KR)
# ---------------------------------------------------------------------------

def test_korean_lunar_holidays_are_computed_offline(kr_calendar):
    for day in (date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18)):
        assert kr_calendar.is_public_holiday(day), day
    for day in (date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 26)):
        assert kr_calendar.is_public_holiday(day), day
    assert "추석" in kr_calendar.public_holiday_name(date(2026, 9, 25))
    assert not kr_calendar.is_public_holiday(date(2026, 9, 23))


def test_substitute_holidays_are_included(kr_calendar):
    assert "대체" in kr_calendar.public_holiday_name(date(2024, 2, 12))  # 설날 대체
    assert "대체" in kr_calendar.public_holiday_name(date(2026, 3, 2))  # 삼일절 대체
    assert "대체" in kr_calendar.public_holiday_name(date(2025, 10, 8))  # 추석 대체


# ---------------------------------------------------------------------------
# 평일 알람의 공휴일 건너뛰기
# ---------------------------------------------------------------------------

def test_weekday_alarm_skips_public_holiday(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    # 12/24(목) 08:00 이후 → 12/25(금) 성탄절 건너뜀 → 12/28(월)
    result = find_next(alarm, datetime(2026, 12, 24, 8, 0), kr_calendar)
    assert result.when == datetime(2026, 12, 28, 7, 0)
    assert [s.day for s in result.skipped] == [date(2026, 12, 25)]
    assert result.skipped[0].reason.kind == SKIP_PUBLIC


def test_seollal_holidays_are_skipped_consecutively(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    result = find_next(alarm, datetime(2026, 2, 13, 8, 0), kr_calendar)  # 금요일 아침 이후
    assert result.when == datetime(2026, 2, 19, 7, 0)
    assert [s.day for s in result.skipped] == [date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18)]


def test_chuseok_long_weekend_is_skipped_consecutively(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    # 2025: 10/3 개천절 ~ 10/9 한글날까지 평일이 모두 휴일
    result = find_next(alarm, datetime(2025, 10, 2, 8, 0), kr_calendar)
    assert result.when == datetime(2025, 10, 10, 7, 0)
    assert [s.day for s in result.skipped] == [
        date(2025, 10, 3),
        date(2025, 10, 6),
        date(2025, 10, 7),
        date(2025, 10, 8),
        date(2025, 10, 9),
    ]


def test_chuseok_2026_is_skipped(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 9, 23, 8, 0), kr_calendar) == datetime(2026, 9, 28, 7, 0)


def test_substitute_holiday_is_skipped(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    # 2024 설날 2/9(금)~2/11(일) + 2/12(월) 대체공휴일 → 2/13(화)
    assert next_occurrence(alarm, datetime(2024, 2, 8, 8, 0), kr_calendar) == datetime(2024, 2, 13, 7, 0)
    # 2026 삼일절(일) → 3/2(월) 대체공휴일 → 3/3(화)
    assert next_occurrence(alarm, datetime(2026, 2, 27, 8, 0), kr_calendar) == datetime(2026, 3, 3, 7, 0)


def test_scheduler_skips_holiday_and_rings_next_valid_day(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=True)
    sched = AlarmScheduler(lambda: [alarm], kr_calendar, now=datetime(2026, 12, 25, 6, 59, 59))
    assert sched.tick(datetime(2026, 12, 25, 7, 0, 0, 100000)).ring == []
    sched.reset_clock(datetime(2026, 12, 28, 6, 59, 59))
    assert len(sched.tick(datetime(2026, 12, 28, 7, 0, 0, 100000)).ring) == 1


# ---------------------------------------------------------------------------
# 사용자 휴일 (기간, 매년 반복)
# ---------------------------------------------------------------------------

def test_period_custom_holiday_is_skipped(kr_provider):
    vacation = CustomHoliday("겨울 휴가", date(2026, 12, 7), date(2026, 12, 11))
    calendar = calendar_with(kr_provider, vacation)
    alarm = weekday_alarm(skip_custom_holidays=True)
    result = find_next(alarm, datetime(2026, 12, 6, 12, 0), calendar)
    assert result.when == datetime(2026, 12, 14, 7, 0)
    assert len(result.skipped) == 5
    assert all(s.reason.kind == SKIP_PERSONAL for s in result.skipped)
    assert result.skipped[0].reason.name == "겨울 휴가"


def test_single_day_custom_holiday(kr_provider):
    day_off = CustomHoliday("연차", date(2026, 12, 9), date(2026, 12, 9))
    calendar = calendar_with(kr_provider, day_off)
    alarm = weekday_alarm(skip_custom_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 8, 8, 0), calendar) == datetime(2026, 12, 10, 7, 0)


def test_yearly_custom_holiday_repeats_every_year(kr_provider):
    founding = CustomHoliday("창립기념일", date(2026, 3, 10), date(2026, 3, 10), yearly=True)
    calendar = calendar_with(kr_provider, founding)
    assert calendar.is_personal_holiday(date(2026, 3, 10))
    assert calendar.is_personal_holiday(date(2027, 3, 10))
    assert calendar.is_personal_holiday(date(2030, 3, 10))
    assert not calendar.is_personal_holiday(date(2025, 3, 10))  # 시작 연도 이전에는 적용 안 함
    alarm = weekday_alarm(skip_custom_holidays=True)
    # 2027-03-10 은 수요일 → 3/11(목)
    assert next_occurrence(alarm, datetime(2027, 3, 9, 8, 0), calendar) == datetime(2027, 3, 11, 7, 0)


def test_yearly_period_across_year_boundary(kr_provider):
    winter = CustomHoliday("연말 휴무", date(2026, 12, 30), date(2027, 1, 2), yearly=True)
    calendar = calendar_with(kr_provider, winter)
    for day in (date(2027, 12, 30), date(2027, 12, 31), date(2028, 1, 1), date(2028, 1, 2)):
        assert calendar.is_personal_holiday(day), day
    assert not calendar.is_personal_holiday(date(2028, 1, 3))
    assert not calendar.is_personal_holiday(date(2027, 12, 29))


def test_yearly_feb_29_falls_back_to_feb_28(kr_provider):
    leap = CustomHoliday("윤일", date(2028, 2, 29), date(2028, 2, 29), yearly=True)
    calendar = calendar_with(kr_provider, leap)
    assert calendar.is_personal_holiday(date(2029, 2, 28))


def test_user_added_public_holiday_counts_as_public(kr_provider):
    temp = CustomHoliday("임시공휴일", date(2026, 12, 9), date(2026, 12, 9), kind=HOLIDAY_KIND_PUBLIC)
    calendar = calendar_with(kr_provider, temp)
    assert calendar.is_public_holiday(date(2026, 12, 9))
    assert not calendar.is_personal_holiday(date(2026, 12, 9))
    alarm = weekday_alarm(skip_public_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 8, 8, 0), calendar) == datetime(2026, 12, 10, 7, 0)
    personal_only = weekday_alarm(skip_custom_holidays=True)
    assert next_occurrence(personal_only, datetime(2026, 12, 8, 8, 0), calendar) == datetime(2026, 12, 9, 7, 0)


def test_ignored_builtin_public_holiday_rings(kr_provider):
    calendar = calendar_with(kr_provider, ignored=[date(2026, 12, 25)])
    alarm = weekday_alarm(skip_public_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 24, 8, 0), calendar) == datetime(2026, 12, 25, 7, 0)
    info = calendar.day_info(date(2026, 12, 25))
    assert info.ignored_public and not info.is_public


# ---------------------------------------------------------------------------
# 일회성 알람, 옵션 꺼짐
# ---------------------------------------------------------------------------

def test_specific_date_alarm_rings_on_public_holiday(kr_calendar):
    alarm = make_alarm(9, 0, date=date(2026, 9, 25), skip_public_holidays=True, skip_custom_holidays=True)
    assert kr_calendar.skip_reason(alarm, date(2026, 9, 25)) is None
    assert next_occurrence(alarm, datetime(2026, 9, 1), kr_calendar) == datetime(2026, 9, 25, 9, 0)
    sched = AlarmScheduler(lambda: [alarm], kr_calendar, now=datetime(2026, 9, 25, 8, 59, 59))
    assert len(sched.tick(datetime(2026, 9, 25, 9, 0, 0, 100000)).ring) == 1


def test_one_shot_alarm_without_days_rings_on_holiday(kr_provider):
    vacation = CustomHoliday("방학", date(2026, 12, 20), date(2027, 2, 28))
    calendar = calendar_with(kr_provider, vacation)
    alarm = make_alarm(7, 0, [], skip_public_holidays=True, skip_custom_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 24, 8, 0), calendar) == datetime(2026, 12, 25, 7, 0)


def test_public_option_off_rings_on_public_holiday(kr_calendar):
    alarm = weekday_alarm(skip_public_holidays=False, skip_custom_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 24, 8, 0), kr_calendar) == datetime(2026, 12, 25, 7, 0)


def test_custom_option_off_rings_on_custom_holiday(kr_provider):
    vacation = CustomHoliday("휴가", date(2026, 12, 7), date(2026, 12, 11))
    calendar = calendar_with(kr_provider, vacation)
    alarm = weekday_alarm(skip_public_holidays=True, skip_custom_holidays=False)
    assert next_occurrence(alarm, datetime(2026, 12, 6, 12, 0), calendar) == datetime(2026, 12, 7, 7, 0)


def test_both_options_are_independent(kr_provider):
    vacation = CustomHoliday("휴가", date(2026, 12, 24), date(2026, 12, 24))
    calendar = calendar_with(kr_provider, vacation)
    after = datetime(2026, 12, 23, 8, 0)
    both = weekday_alarm(skip_public_holidays=True, skip_custom_holidays=True)
    public_only = weekday_alarm(skip_public_holidays=True)
    custom_only = weekday_alarm(skip_custom_holidays=True)
    neither = weekday_alarm()
    assert next_occurrence(both, after, calendar) == datetime(2026, 12, 28, 7, 0)
    assert next_occurrence(public_only, after, calendar) == datetime(2026, 12, 24, 7, 0)
    custom_next = next_occurrence(custom_only, after, calendar)
    assert custom_next == datetime(2026, 12, 25, 7, 0)
    assert next_occurrence(neither, after, calendar) == datetime(2026, 12, 24, 7, 0)


# ---------------------------------------------------------------------------
# 탐색 한도
# ---------------------------------------------------------------------------

def test_search_is_limited_to_one_year_without_infinite_loop(kr_provider):
    forever = CustomHoliday("무한 휴가", date(2026, 1, 1), date(2030, 12, 31))
    calendar = calendar_with(kr_provider, forever)
    alarm = weekday_alarm(skip_custom_holidays=True)
    result = find_next(alarm, datetime(2026, 12, 7, 8, 0), calendar)
    assert result.when is None
    assert result.skipped[-1].day <= date(2026, 12, 7) + timedelta(days=MAX_SEARCH_DAYS)
    sched = AlarmScheduler(lambda: [alarm], calendar, now=datetime(2026, 12, 8, 6, 0))
    assert sched.tick(datetime(2026, 12, 8, 8, 0)).ring == []


def test_holiday_found_within_a_year_is_used(kr_provider):
    long_break = CustomHoliday("안식년", date(2026, 12, 7), date(2027, 11, 30))
    calendar = calendar_with(kr_provider, long_break)
    alarm = weekday_alarm(skip_custom_holidays=True)
    assert next_occurrence(alarm, datetime(2026, 12, 7, 8, 0), calendar) == datetime(2027, 12, 1, 7, 0)


def test_calendar_refresh_reloads_data():
    calls = []

    class Counting(FixedHolidays):
        def holidays_for_year(self, year):
            calls.append(year)
            return super().holidays_for_year(year)

    calendar = HolidayCalendar(HolidayData(), Counting({date(2026, 12, 25): "성탄절"}))
    assert calendar.is_public_holiday(date(2026, 12, 25))
    assert calendar.is_public_holiday(date(2026, 12, 25))
    assert calls == [2026]  # 날짜 캐시
    calendar.refresh()
    calendar.is_public_holiday(date(2026, 12, 25))
    assert calls == [2026, 2026]


def test_provider_failure_does_not_crash():
    from alarmapp.core.holiday_calendar import KoreanPublicHolidays

    def broken(year):
        raise ImportError("holidays.countries.south_korea 없음")

    provider = KoreanPublicHolidays(loader=broken)
    calendar = HolidayCalendar(HolidayData(), provider)
    assert not calendar.is_public_holiday(date(2026, 9, 25))
    assert "ImportError" in provider.last_error


@pytest.mark.parametrize("day", [date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 26)])
def test_chuseok_2026_names(kr_calendar, day):
    assert "추석" in kr_calendar.public_holiday_name(day)
