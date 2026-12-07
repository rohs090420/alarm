"""자체 점검 모드:  AlarmApp.exe --selftest report.json

빌드된 exe 안에서 다음을 확인하고 결과를 JSON 으로 저장한다 (창은 띄우지 않음).
* sys._MEIPASS 기준 리소스(아이콘, 기본 mp3, 비프음 wav, UI 이미지)가 존재하고 Qt 로 불러와지는지
* holidays 패키지의 한국 공휴일 모듈이 번들에 포함되어 2026년 추석 연휴(9/24~9/26)가 공휴일로
  인식되는지, 휴일 건너뛰기 계산이 맞는지
* icalendar 로 ICS 를 해석할 수 있는지
* pygame 으로 mp3/wav 를 디코딩·재생할 수 있는지 (오디오 장치가 없으면 dummy 드라이버로 재시도)
* JSON 저장소의 저장/복원과 손상 파일 처리
"""

from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .paths import is_frozen, resource_path, resource_root

RESOURCES = (
    ("icon.ico",),
    ("icon.png",),
    ("sounds", "default_alarm.mp3"),
    ("sounds", "fallback_beep.wav"),
    ("ui", "check.png"),
    ("ui", "chevron-down.png"),
)

SAMPLE_ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//selftest//EN
BEGIN:VEVENT
UID:1@selftest
SUMMARY:\xea\xb2\xa8\xec\x9a\xb8 \xeb\xb0\xa9\xed\x95\x99
DTSTART;VALUE=DATE:20261221
DTEND;VALUE=DATE:20270101
END:VEVENT
END:VCALENDAR
"""


def _check_resources() -> dict[str, Any]:
    found = {}
    for parts in RESOURCES:
        path = resource_path(*parts)
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError(str(path))
        found["/".join(parts)] = path.stat().st_size
    return {"resource_root": str(resource_root()), "files": found}


def _check_qt_resources() -> dict[str, Any]:
    if sys.platform != "win32" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QIcon, QImageReader, QPixmap
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    formats = sorted(bytes(f).decode() for f in QImageReader.supportedImageFormats())
    icon = QIcon(str(resource_path("icon.ico")))
    pixmap = QPixmap(str(resource_path("icon.png")))
    check = QPixmap(str(resource_path("ui", "check.png")))
    if pixmap.isNull() or check.isNull():
        raise RuntimeError("PNG 리소스를 불러오지 못했습니다")
    if icon.isNull() or not icon.availableSizes():
        raise RuntimeError(f"icon.ico 를 불러오지 못했습니다 (지원 형식: {formats})")
    from .ui import theme

    theme.apply(app)  # 스타일시트 적용 (리소스 경로 포함)
    return {
        "qt_platform": app.platformName(),
        "ico_sizes": [f"{s.width()}x{s.height()}" for s in icon.availableSizes()],
        "png_size": [pixmap.width(), pixmap.height()],
        "image_formats": formats,
    }


def _check_holidays() -> dict[str, Any]:
    import holidays  # noqa: F401 - 패키지 존재 확인
    import holidays.countries.south_korea  # noqa: F401 - 국가 모듈이 번들에 있는지

    from .core.holiday_calendar import KoreanPublicHolidays

    provider = KoreanPublicHolidays()
    year = provider.holidays_for_year(2026)
    if provider.last_error:
        raise RuntimeError(provider.last_error)
    expected = {
        date(2026, 9, 24): "추석",
        date(2026, 9, 25): "추석",
        date(2026, 9, 26): "추석",
        date(2026, 2, 16): "설날",
        date(2026, 2, 17): "설날",
        date(2026, 2, 18): "설날",
        date(2026, 3, 2): "대체",
    }
    problems = [f"{d}: {year.get(d)!r} (기대: '{word}' 포함)" for d, word in expected.items() if word not in (year.get(d) or "")]
    if problems:
        raise AssertionError("; ".join(problems))
    return {
        "package_version": getattr(sys.modules.get("holidays"), "__version__", "?"),
        "count_2026": len(year),
        "chuseok_2026": {d.isoformat(): year[d] for d in sorted(year) if d.month == 9},
        "seollal_2026": {d.isoformat(): year[d] for d in sorted(year) if d.month == 2},
    }


def _check_holiday_logic() -> dict[str, Any]:
    from .core.holiday_calendar import HolidayCalendar
    from .core.models import Alarm, CustomHoliday, HolidayData
    from .core.recurrence import find_next

    calendar = HolidayCalendar(HolidayData([CustomHoliday("방학", date(2026, 12, 21), date(2026, 12, 31))]))
    weekday = Alarm(hour=7, minute=0, repeat_days=[0, 1, 2, 3, 4], skip_public_holidays=True)
    result = find_next(weekday, datetime(2026, 9, 23, 8, 0), calendar)
    if result.when != datetime(2026, 9, 28, 7, 0):
        raise AssertionError(f"추석 연휴 건너뛰기 실패: {result.when}")
    personal = Alarm(hour=7, minute=0, repeat_days=[0, 1, 2, 3, 4], skip_custom_holidays=True)
    after_break = find_next(personal, datetime(2026, 12, 20, 8, 0), calendar).when
    if after_break != datetime(2027, 1, 1, 7, 0):
        raise AssertionError(f"내 휴일 건너뛰기 실패: {after_break}")
    return {
        "weekday_alarm_after_2026-09-23": result.when.isoformat(),
        "skipped": [f"{s.day.isoformat()} {s.reason.name}" for s in result.skipped],
        "personal_holiday_next": after_break.isoformat(),
    }


def _check_icalendar() -> dict[str, Any]:
    from .services.ics_import import parse_ics

    result = parse_ics(SAMPLE_ICS)
    if len(result.holidays) != 1:
        raise AssertionError(f"ICS 일정 수: {len(result.holidays)}")
    h = result.holidays[0]
    if (h.start, h.end) != (date(2026, 12, 21), date(2026, 12, 31)):
        raise AssertionError(f"ICS 기간 해석 오류: {h.start}~{h.end}")
    return {"name": h.name, "start": h.start.isoformat(), "end": h.end.isoformat()}


def _check_audio() -> dict[str, Any]:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame

    driver = "default"
    try:
        pygame.mixer.init()
    except Exception as exc:  # CI 처럼 오디오 장치가 없으면 dummy 드라이버로 디코딩만 확인
        first_error = str(exc)
        os.environ["SDL_AUDIODRIVER"] = "dummy"
        pygame.mixer.init()
        driver = f"dummy (기본 장치 없음: {first_error})"
    mp3 = resource_path("sounds", "default_alarm.mp3")
    wav = resource_path("sounds", "fallback_beep.wav")
    mp3_length = pygame.mixer.Sound(str(mp3)).get_length()
    wav_length = pygame.mixer.Sound(str(wav)).get_length()
    if mp3_length < 1.0 or wav_length < 0.5:
        raise AssertionError(f"디코딩 길이 이상: mp3={mp3_length}, wav={wav_length}")

    from .services.audio import SOURCE_DEFAULT, AudioEngine, PygameMixerBackend

    class _NoSystem:
        def available(self) -> bool:
            return False

        def play_loop(self, wav: Path | None) -> None: ...

        def stop(self) -> None: ...

    engine = AudioEngine(mp3, wav, mixer=PygameMixerBackend(), system=_NoSystem())
    result = engine.play(Path("missing-file.mp3"), volume=0, loop=False, fade_in_seconds=2)
    engine.update()
    engine.shutdown()
    if result.source != SOURCE_DEFAULT or not result.warning:
        raise AssertionError(f"대체 재생 실패: {result}")
    return {
        "pygame": pygame.version.ver,
        "pygame_ce": bool(getattr(pygame, "IS_CE", False)),
        "sdl": ".".join(map(str, pygame.get_sdl_version())),
        "driver": driver,
        "mp3_seconds": round(mp3_length, 2),
        "wav_seconds": round(wav_length, 2),
        "missing_file_fallback": result.warning,
    }


def _check_storage() -> dict[str, Any]:
    from .core.models import Alarm
    from .services.storage import Storage

    with tempfile.TemporaryDirectory() as tmp:
        storage = Storage(Path(tmp))
        storage.save_alarms([Alarm(label="점검", repeat_days=[0, 1, 2, 3, 4], skip_public_holidays=True)])
        loaded = Storage(Path(tmp)).load_alarms()
        if len(loaded) != 1 or not loaded[0].skip_public_holidays:
            raise AssertionError("저장/복원 실패")
        (Path(tmp) / "alarms.json").write_text("{ broken", encoding="utf-8")
        broken = Storage(Path(tmp))
        if broken.load_alarms() != [] or not list(Path(tmp).glob("alarms.corrupt-*.json")):
            raise AssertionError("손상 파일 처리 실패")
    return {"round_trip": True, "corrupt_backup": True}


def _check_windows() -> dict[str, Any]:
    from .services import autostart, winapi

    info: dict[str, Any] = {"autostart_command": autostart.build_command(True)}
    if winapi.IS_WINDOWS:
        from datetime import timedelta

        timer = winapi.WakeTimer()
        ok = timer.set(datetime.now() + timedelta(hours=1))
        timer.close()
        info["wake_timer"] = ok
        if not ok:
            raise RuntimeError("대기 타이머 설정 실패")
        info["autostart_registered"] = autostart.is_enabled()
    return info


CHECKS: list[tuple[str, Callable[[], dict[str, Any]]]] = [
    ("resources", _check_resources),
    ("qt_resources", _check_qt_resources),
    ("holidays_kr", _check_holidays),
    ("holiday_skip_logic", _check_holiday_logic),
    ("icalendar", _check_icalendar),
    ("audio", _check_audio),
    ("storage", _check_storage),
    ("windows", _check_windows),
]


def run_selftest(output: str | None = None) -> int:
    import logging

    logging.getLogger().addHandler(logging.NullHandler())  # 의도적인 손상 파일 점검 로그는 숨김
    report: dict[str, Any] = {
        "app_version": __version__,
        "time": datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "frozen": is_frozen(),
        "meipass": getattr(sys, "_MEIPASS", None),
        "executable": sys.executable,
        "checks": {},
    }
    all_ok = True
    for name, check in CHECKS:
        try:
            detail = check()
            report["checks"][name] = {"ok": True, "detail": detail}
        except Exception as exc:
            all_ok = False
            report["checks"][name] = {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc(limit=4),
            }
    report["ok"] = all_ok
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if output:
        Path(output).write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        try:
            print(text)
        except UnicodeEncodeError:
            print(text.encode("ascii", "backslashreplace").decode())
    return 0 if all_ok else 1
