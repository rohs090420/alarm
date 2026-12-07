"""ICS(iCalendar) 파일에서 일정을 읽어 휴일 후보로 만든다.

구글 캘린더 "내보내기" 파일 등에서 VEVENT 를 읽는다.
* 종일 일정의 DTEND 는 "다음 날"(배타적)이므로 하루를 빼서 종료일로 쓴다.
* 시간 지정 일정은 시작~종료 날짜(로컬 시간 기준)를 사용한다.
* RRULE:FREQ=YEARLY 는 "매년 반복"으로 가져온다. 그 밖의 반복 규칙은 첫 발생만 가져온다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..core.models import HOLIDAY_KIND_PERSONAL, CustomHoliday

log = logging.getLogger(__name__)

MAX_SPAN_DAYS = 366
_NEWLINES = re.compile(rb"\r*\n|\r")


def _normalize(data: bytes) -> bytes:
    """BOM 을 떼고 줄바꿈을 RFC 5545 의 CRLF 로 통일한다.

    메모장 등으로 고쳐 저장한 파일에는 \\n, \\r, \\r\\r\\n 이 섞여 있을 수 있는데,
    icalendar 는 줄 끝에 남은 \\r 을 값의 일부로 읽어 날짜 해석에 실패한다.
    """
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return _NEWLINES.sub(b"\r\n", data)


@dataclass
class IcsImportResult:
    holidays: list[CustomHoliday] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)


def _to_local_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone()  # 로컬 시간대로
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _decoded(component: Any, name: str) -> Any:
    try:
        return component.decoded(name)
    except KeyError:
        return None
    except Exception as exc:  # 잘못된 값
        log.debug("ICS 값 해석 실패 %s: %s", name, exc)
        return None


def parse_ics(data: bytes | str, kind: str = HOLIDAY_KIND_PERSONAL) -> IcsImportResult:
    try:
        from icalendar import Calendar  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - requirements 에 포함됨
        raise RuntimeError("icalendar 패키지가 설치되어 있지 않습니다.") from exc

    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        calendar = Calendar.from_ical(_normalize(data))
    except Exception as exc:
        raise ValueError(f"ICS 파일을 읽을 수 없습니다: {exc}") from exc

    result = IcsImportResult()
    seen: set[tuple[str, date, date, bool]] = set()
    for event in calendar.walk("VEVENT"):
        start_raw = _decoded(event, "DTSTART")
        start = _to_local_date(start_raw)
        if start is None:
            result.skipped += 1
            continue
        all_day = isinstance(start_raw, date) and not isinstance(start_raw, datetime)
        end_raw = _decoded(event, "DTEND")
        end = _to_local_date(end_raw)
        if end is None:
            duration = _decoded(event, "DURATION")
            if isinstance(duration, timedelta) and isinstance(start_raw, (date, datetime)):
                end_raw = start_raw + duration
                end = _to_local_date(end_raw)
        if end is None:
            end = start
        elif all_day or (isinstance(end_raw, datetime) and end_raw.time() == datetime.min.time() and end > start):
            end = end - timedelta(days=1)  # DTEND 는 배타적
        if end < start:
            end = start
        if (end - start).days > MAX_SPAN_DAYS:
            result.skipped += 1
            continue

        rrule = event.get("RRULE")
        yearly = False
        if rrule is not None:
            freq = rrule.get("FREQ", [""])
            freq = (freq[0] if isinstance(freq, list) and freq else str(freq)).upper()
            yearly = freq == "YEARLY"

        name = str(event.get("SUMMARY", "")).strip() or "가져온 일정"
        key = (name, start, end, yearly)
        if key in seen:
            continue
        seen.add(key)
        result.holidays.append(CustomHoliday(name=name, start=start, end=end, yearly=yearly, kind=kind))

    result.holidays.sort(key=lambda h: (h.start, h.name))
    if not result.holidays:
        result.warnings.append("가져올 수 있는 일정이 없습니다.")
    return result


def load_ics_file(path: Path, kind: str = HOLIDAY_KIND_PERSONAL) -> IcsImportResult:
    return parse_ics(Path(path).read_bytes(), kind)
