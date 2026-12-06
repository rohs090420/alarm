"""알람, 앱 설정, 사용자 휴일 데이터 모델과 JSON 직렬화.

모든 from_dict 는 관대하게 동작한다. 모르는 키는 무시하고, 없거나 잘못된 값은 기본값으로
채운다. 그래서 이전 버전 파일(예: skip_public_holidays 필드가 없는 파일)도 그대로 읽히며
없는 불리언 필드는 False 가 된다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from typing import Any

WEEKDAY_NAMES = ("월", "화", "수", "목", "금", "토", "일")  # date.weekday() 순서 (0=월)

SNOOZE_MINUTE_CHOICES = (1, 3, 5, 10, 15, 20, 30)
SNOOZE_MAX_CHOICES = (1, 2, 3, 5, 10, 0)  # 0 = 무제한
AUTO_STOP_CHOICES = (0, 1, 3, 5, 10, 15, 30)  # 0 = 끌 때까지

HOLIDAY_KIND_PERSONAL = "personal"  # 내 휴일 (방학, 휴가 ...)
HOLIDAY_KIND_PUBLIC = "public"  # 사용자가 추가한 공휴일 (임시공휴일 등)


def new_id() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# 값 변환 도우미 (잘못된 값이 들어와도 예외 대신 기본값)
# ---------------------------------------------------------------------------

def as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
    return default


def as_int(value: Any, default: int, lo: int | None = None, hi: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None and result < lo:
        result = lo
    if hi is not None and result > hi:
        result = hi
    return result


def as_str(value: Any, default: str = "") -> str:
    return value if isinstance(value, str) else default


def parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str) and value.strip():
        try:
            result = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    if result.tzinfo is not None:  # 시간대 정보가 있으면 로컬 시각으로 변환
        result = result.astimezone().replace(tzinfo=None)
    return result


def format_datetime(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def normalize_days(days: Any) -> list[int]:
    """요일 목록을 0(월)~6(일) 범위의 정렬된 고유 목록으로 정리한다."""
    if not isinstance(days, (list, tuple, set, frozenset)):
        return []
    result: set[int] = set()
    for item in days:
        value = as_int(item, -1)
        if 0 <= value <= 6:
            result.add(value)
    return sorted(result)


# ---------------------------------------------------------------------------
# 알람
# ---------------------------------------------------------------------------

@dataclass
class Alarm:
    id: str = field(default_factory=new_id)
    hour: int = 7
    minute: int = 0
    second: int = 0  # UI 에는 노출하지 않음 (테스트 알람에서만 사용)
    label: str = ""
    enabled: bool = True
    repeat_days: list[int] = field(default_factory=list)  # 비어 있으면 한 번만 울림
    date: date | None = None  # 지정하면 그 날짜에 한 번만 울림
    sound_file: str = ""  # 데이터 폴더 sounds/ 안의 파일명. 빈 값이면 내장 기본 알람음
    sound_name: str = ""  # 표시용 원본 파일명
    volume: int = 80  # 0~100
    fade_in: bool = False
    fade_in_seconds: int = 30
    loop_sound: bool = True  # mp3 반복 재생
    auto_stop_minutes: int = 0  # 0 = 끌 때까지
    snooze_enabled: bool = True
    snooze_minutes: int = 5
    snooze_max: int = 3  # 0 = 무제한
    skip_public_holidays: bool = False
    skip_custom_holidays: bool = False
    is_test: bool = False
    # ----- 실행 상태 (함께 저장되어 재시작 후에도 유지) -----
    snooze_until: datetime | None = None
    snooze_count: int = 0
    armed_at: datetime | None = None  # 켜거나 수정한 시각. 이보다 이른 발생은 울리지 않음
    last_fired: datetime | None = None  # 마지막으로 처리한 정규 발생 시각 (중복 방지)

    # ----- 파생 속성 -----
    @property
    def is_repeating(self) -> bool:
        """요일 반복 알람인지 여부 (특정 날짜 알람은 반복이 아님)."""
        return self.date is None and bool(self.repeat_days)

    @property
    def is_one_shot(self) -> bool:
        """한 번만 울리는 알람 (요일 없음 또는 특정 날짜)."""
        return not self.is_repeating

    @property
    def is_snoozing(self) -> bool:
        return self.snooze_until is not None

    @property
    def can_skip_holidays(self) -> bool:
        return self.is_repeating

    def display_label(self) -> str:
        return self.label.strip() or "알람"

    # ----- 직렬화 -----
    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "hour": self.hour,
            "minute": self.minute,
            "second": self.second,
            "label": self.label,
            "enabled": self.enabled,
            "repeat_days": list(self.repeat_days),
            "date": self.date.isoformat() if self.date else None,
            "sound_file": self.sound_file,
            "sound_name": self.sound_name,
            "volume": self.volume,
            "fade_in": self.fade_in,
            "fade_in_seconds": self.fade_in_seconds,
            "loop_sound": self.loop_sound,
            "auto_stop_minutes": self.auto_stop_minutes,
            "snooze_enabled": self.snooze_enabled,
            "snooze_minutes": self.snooze_minutes,
            "snooze_max": self.snooze_max,
            "skip_public_holidays": self.skip_public_holidays,
            "skip_custom_holidays": self.skip_custom_holidays,
            "is_test": self.is_test,
            "snooze_until": format_datetime(self.snooze_until),
            "snooze_count": self.snooze_count,
            "armed_at": format_datetime(self.armed_at),
            "last_fired": format_datetime(self.last_fired),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Alarm":
        if not isinstance(data, dict):
            raise ValueError("알람 항목이 객체 형식이 아닙니다")
        d = cls()
        d.id = as_str(data.get("id")) or new_id()
        d.hour = as_int(data.get("hour"), 7, 0, 23)
        d.minute = as_int(data.get("minute"), 0, 0, 59)
        d.second = as_int(data.get("second"), 0, 0, 59)
        d.label = as_str(data.get("label"))
        d.enabled = as_bool(data.get("enabled"), True)
        d.repeat_days = normalize_days(data.get("repeat_days", []))
        d.date = parse_date(data.get("date"))
        d.sound_file = as_str(data.get("sound_file"))
        d.sound_name = as_str(data.get("sound_name"))
        d.volume = as_int(data.get("volume"), 80, 0, 100)
        d.fade_in = as_bool(data.get("fade_in"), False)
        d.fade_in_seconds = as_int(data.get("fade_in_seconds"), 30, 1, 600)
        d.loop_sound = as_bool(data.get("loop_sound"), True)
        d.auto_stop_minutes = as_int(data.get("auto_stop_minutes"), 0, 0, 180)
        d.snooze_enabled = as_bool(data.get("snooze_enabled"), True)
        d.snooze_minutes = as_int(data.get("snooze_minutes"), 5, 1, 120)
        d.snooze_max = as_int(data.get("snooze_max"), 3, 0, 99)
        # 이전 버전 파일에는 없을 수 있음 → 기본값 False
        d.skip_public_holidays = as_bool(data.get("skip_public_holidays"), False)
        d.skip_custom_holidays = as_bool(data.get("skip_custom_holidays"), False)
        d.is_test = as_bool(data.get("is_test"), False)
        d.snooze_until = parse_datetime(data.get("snooze_until"))
        d.snooze_count = as_int(data.get("snooze_count"), 0, 0, 999)
        d.armed_at = parse_datetime(data.get("armed_at"))
        d.last_fired = parse_datetime(data.get("last_fired"))
        return d

    def copy(self) -> "Alarm":
        return Alarm.from_dict(self.to_dict())

    def duplicate(self) -> "Alarm":
        """새 id 로 복제한다. 실행 상태(스누즈 등)는 초기화한다."""
        clone = self.copy()
        clone.id = new_id()
        clone.label = f"{self.label} (복사본)" if self.label.strip() else "복사본"
        clone.is_test = False
        clone.reset_runtime_state()
        return clone

    def reset_runtime_state(self) -> None:
        self.snooze_until = None
        self.snooze_count = 0
        self.last_fired = None
        self.armed_at = None


# ---------------------------------------------------------------------------
# 앱 설정
# ---------------------------------------------------------------------------

@dataclass
class AppSettings:
    use_24h: bool = False  # False = 오전/오후 12시간제
    autostart: bool = False
    start_minimized: bool = True  # 자동 실행 시 트레이로 시작
    default_snooze_minutes: int = 5
    default_snooze_max: int = 3
    default_volume: int = 80
    close_to_tray: bool = True  # 창 닫기(X) → 트레이로 최소화
    minimize_to_tray: bool = False  # 최소화 버튼 → 트레이로 숨김
    missed_grace_minutes: int = 10  # 절전 복귀 시 이 시간 이내로 지난 알람은 즉시 울림
    wake_from_sleep: bool = False  # 알람 시각에 절전 모드에서 깨우기 (Windows 대기 타이머)
    show_test_button: bool = True  # 개발용 "테스트 알람" 버튼

    _RANGES = {
        "default_snooze_minutes": (1, 120),
        "default_snooze_max": (0, 99),
        "default_volume": (0, 100),
        "missed_grace_minutes": (0, 180),
    }

    def to_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: Any) -> "AppSettings":
        result = cls()
        if not isinstance(data, dict):
            return result
        for f in fields(cls):
            if f.name not in data:
                continue
            default = getattr(result, f.name)
            value = data[f.name]
            if isinstance(default, bool):
                setattr(result, f.name, as_bool(value, default))
            elif isinstance(default, int):
                lo, hi = cls._RANGES.get(f.name, (None, None))
                setattr(result, f.name, as_int(value, default, lo, hi))
            elif isinstance(default, str):
                setattr(result, f.name, as_str(value, default))
        return result

    def copy(self) -> "AppSettings":
        return AppSettings.from_dict(self.to_dict())


# ---------------------------------------------------------------------------
# 사용자 휴일
# ---------------------------------------------------------------------------

def _same_day_in_year(d: date, year: int) -> date:
    try:
        return d.replace(year=year)
    except ValueError:  # 2월 29일 → 평년에는 2월 28일
        return d.replace(year=year, day=28)


@dataclass
class CustomHoliday:
    name: str = "휴일"
    start: date = field(default_factory=date.today)
    end: date = field(default_factory=date.today)
    yearly: bool = False
    kind: str = HOLIDAY_KIND_PERSONAL
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        if self.end < self.start:
            self.start, self.end = self.end, self.start

    @property
    def span_days(self) -> int:
        return (self.end - self.start).days

    @property
    def is_public(self) -> bool:
        return self.kind == HOLIDAY_KIND_PUBLIC

    def occurs_on(self, day: date) -> bool:
        if not self.yearly:
            return self.start <= day <= self.end
        if day < self.start:
            return False  # 매년 반복은 시작 연도부터 적용
        span = timedelta(days=self.span_days)
        # 연말~연초에 걸친 기간(예: 12/24~1/2)을 위해 전년도 시작분도 확인
        for year in (day.year - 1, day.year):
            start = _same_day_in_year(self.start, year)
            if start < self.start:
                continue
            if start <= day <= start + span:
                return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "yearly": self.yearly,
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "CustomHoliday":
        if not isinstance(data, dict):
            raise ValueError("휴일 항목이 객체 형식이 아닙니다")
        start = parse_date(data.get("start"))
        if start is None:
            raise ValueError("휴일 시작일이 없습니다")
        end = parse_date(data.get("end")) or start
        kind = as_str(data.get("kind"), HOLIDAY_KIND_PERSONAL)
        if kind not in (HOLIDAY_KIND_PERSONAL, HOLIDAY_KIND_PUBLIC):
            kind = HOLIDAY_KIND_PERSONAL
        return cls(
            name=as_str(data.get("name")).strip() or "휴일",
            start=start,
            end=end,
            yearly=as_bool(data.get("yearly"), False),
            kind=kind,
            id=as_str(data.get("id")) or new_id(),
        )


@dataclass
class HolidayData:
    """holidays_custom.json 의 내용."""

    holidays: list[CustomHoliday] = field(default_factory=list)
    # 기본 공휴일 중 "이 날은 알람을 울림"으로 지정한 날짜 (제외 대상에서 뺌)
    ignored_public: set[date] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "holidays": [h.to_dict() for h in self.holidays],
            "ignored_public_holidays": sorted(d.isoformat() for d in self.ignored_public),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "HolidayData":
        result = cls()
        if isinstance(data, list):  # 목록만 저장된 형식도 허용
            data = {"holidays": data}
        if not isinstance(data, dict):
            return result
        for item in data.get("holidays", []) or []:
            try:
                result.holidays.append(CustomHoliday.from_dict(item))
            except ValueError:
                continue
        for item in data.get("ignored_public_holidays", []) or []:
            parsed = parse_date(item)
            if parsed:
                result.ignored_public.add(parsed)
        return result

    def copy(self) -> "HolidayData":
        return HolidayData.from_dict(self.to_dict())
