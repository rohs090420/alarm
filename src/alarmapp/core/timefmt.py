"""시간/날짜 표시 문자열 (한국어)."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from .models import WEEKDAY_NAMES


def to_12h(hour: int) -> tuple[str, int]:
    """24시 → ("오전"/"오후", 1~12)."""
    meridiem = "오전" if hour < 12 else "오후"
    h = hour % 12
    return meridiem, 12 if h == 0 else h


def split_time(hour: int, minute: int, use_24h: bool) -> tuple[str, str]:
    """카드 표시용 (오전/오후 문구, 시:분). 24시간제면 앞 문구는 빈 문자열."""
    if use_24h:
        return "", f"{hour:02d}:{minute:02d}"
    meridiem, h = to_12h(hour)
    return meridiem, f"{h}:{minute:02d}"


def format_time(hour: int, minute: int, use_24h: bool) -> str:
    meridiem, text = split_time(hour, minute, use_24h)
    return f"{meridiem} {text}" if meridiem else text


def format_clock(moment: datetime, use_24h: bool, seconds: bool = False) -> str:
    text = format_time(moment.hour, moment.minute, use_24h)
    if seconds:
        text += f":{moment.second:02d}"
    return text


def weekday_name(day: date) -> str:
    return WEEKDAY_NAMES[day.weekday()]


def format_date_short(day: date) -> str:
    """12월 7일 (월)"""
    return f"{day.month}월 {day.day}일 ({weekday_name(day)})"


def format_date_full(day: date) -> str:
    """2026년 12월 7일 (월)"""
    return f"{day.year}년 {day.month}월 {day.day}일 ({weekday_name(day)})"


def format_day_relative(day: date, today: date) -> str:
    delta = (day - today).days
    if delta == 0:
        return "오늘"
    if delta == 1:
        return "내일"
    if delta == 2:
        return "모레"
    if day.year == today.year:
        return format_date_short(day)
    return format_date_full(day)


def format_when(moment: datetime, now: datetime, use_24h: bool) -> str:
    """오늘 오전 7:00 / 내일 07:00 / 12월 9일 (수) 오전 7:00"""
    return f"{format_day_relative(moment.date(), now.date())} {format_clock(moment, use_24h)}"


def format_remaining(delta: timedelta) -> str:
    """남은 시간 → "7시간 20분 후" (분 단위 올림)."""
    seconds = delta.total_seconds()
    if seconds <= 0:
        return "지금"
    if seconds < 60:
        return "1분 이내"
    minutes = math.ceil(seconds / 60)
    days, rem = divmod(minutes, 24 * 60)
    hours, mins = divmod(rem, 60)
    if days:
        text = f"{days}일" + (f" {hours}시간" if hours else "")
    elif hours:
        text = f"{hours}시간" + (f" {mins}분" if mins else "")
    else:
        text = f"{mins}분"
    return f"{text} 후"
