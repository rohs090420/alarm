"""JSON 저장소.

%APPDATA%/AlarmApp/
    alarms.json            알람 목록
    settings.json          앱 설정
    holidays_custom.json   사용자 휴일, 공휴일 예외 날짜
    state.json             마지막 동작 시각 (꺼져 있던 동안 놓친 알람 확인용)
    sounds/                알람마다 지정한 mp3 복사본
    logs/                  로그

* 저장은 임시 파일에 쓴 뒤 os.replace 로 교체한다 (쓰는 도중 꺼져도 파일이 깨지지 않음).
* 읽을 때 JSON 이 깨져 있으면 "<이름>.corrupt-<시각>.json" 으로 백업해 두고 빈 상태로
  시작한다. 프로그램은 죽지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypeVar

from ..core.models import Alarm, AppSettings, HolidayData, parse_datetime

log = logging.getLogger(__name__)

ALARMS_FILE = "alarms.json"
SETTINGS_FILE = "settings.json"
HOLIDAYS_FILE = "holidays_custom.json"
STATE_FILE = "state.json"
SOUNDS_DIR = "sounds"
ALARMS_FORMAT_VERSION = 2

T = TypeVar("T")


class CorruptFileError(ValueError):
    pass


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def read_json(path: Path) -> Any:
    """파일을 읽어 JSON 으로 해석한다. 해석 실패는 CorruptFileError."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise CorruptFileError(f"읽기 실패: {exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
        return json.loads(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise CorruptFileError(str(exc)) from exc


def backup_corrupt_file(path: Path) -> Path | None:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.stem}.corrupt-{stamp}{path.suffix}")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.stem}.corrupt-{stamp}-{counter}{path.suffix}")
        counter += 1
    try:
        shutil.copy2(path, backup)
        return backup
    except OSError:
        log.exception("손상된 파일 백업 실패: %s", path)
        return None


@dataclass
class Storage:
    data_dir: Path
    warnings: list[str] = field(default_factory=list)  # 시작 시 사용자에게 보여줄 경고

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sounds_dir.mkdir(parents=True, exist_ok=True)

    # ----- 경로 -----
    @property
    def alarms_path(self) -> Path:
        return self.data_dir / ALARMS_FILE

    @property
    def settings_path(self) -> Path:
        return self.data_dir / SETTINGS_FILE

    @property
    def holidays_path(self) -> Path:
        return self.data_dir / HOLIDAYS_FILE

    @property
    def state_path(self) -> Path:
        return self.data_dir / STATE_FILE

    @property
    def sounds_dir(self) -> Path:
        return self.data_dir / SOUNDS_DIR

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    # ----- 공통 로드 -----
    def _load(self, path: Path, label: str, parse: Callable[[Any], T], default: Callable[[], T]) -> T:
        if not path.exists():
            return default()
        try:
            data = read_json(path)
            return parse(data)
        except (CorruptFileError, ValueError, TypeError, AttributeError, KeyError) as exc:
            log.error("%s 파일이 손상되었습니다: %s (%s)", label, path, exc)
            backup = backup_corrupt_file(path)
            where = f" 손상된 파일은 '{backup.name}'(으)로 백업했습니다." if backup else ""
            self.warnings.append(f"{label} 파일이 손상되어 빈 상태로 시작합니다.{where}")
            return default()

    # ----- 알람 -----
    @staticmethod
    def _parse_alarms(data: Any) -> list[Alarm]:
        if isinstance(data, dict):
            items = data.get("alarms")
        else:
            items = data  # 아주 예전 형식: 목록만 저장
        if not isinstance(items, list):
            raise CorruptFileError("alarms 목록이 없습니다")
        alarms: list[Alarm] = []
        for item in items:
            try:
                alarms.append(Alarm.from_dict(item))
            except ValueError:
                log.warning("잘못된 알람 항목을 건너뜁니다: %r", item)
        return alarms

    def load_alarms(self) -> list[Alarm]:
        return self._load(self.alarms_path, "알람 목록", self._parse_alarms, list)

    def save_alarms(self, alarms: list[Alarm]) -> None:
        write_json_atomic(
            self.alarms_path,
            {"version": ALARMS_FORMAT_VERSION, "alarms": [a.to_dict() for a in alarms]},
        )

    # ----- 설정 -----
    @staticmethod
    def _parse_settings(data: Any) -> AppSettings:
        if not isinstance(data, dict):
            raise CorruptFileError("설정 형식이 올바르지 않습니다")
        return AppSettings.from_dict(data.get("settings", data))

    def load_settings(self) -> AppSettings:
        return self._load(self.settings_path, "설정", self._parse_settings, AppSettings)

    def save_settings(self, settings: AppSettings) -> None:
        write_json_atomic(self.settings_path, {"version": 1, "settings": settings.to_dict()})

    # ----- 사용자 휴일 -----
    @staticmethod
    def _parse_holidays(data: Any) -> HolidayData:
        if not isinstance(data, (dict, list)):
            raise CorruptFileError("휴일 형식이 올바르지 않습니다")
        return HolidayData.from_dict(data)

    def load_holidays(self) -> HolidayData:
        return self._load(self.holidays_path, "사용자 휴일", self._parse_holidays, HolidayData)

    def save_holidays(self, data: HolidayData) -> None:
        write_json_atomic(self.holidays_path, data.to_dict())

    # ----- 실행 상태 -----
    def load_last_alive(self) -> datetime | None:
        if not self.state_path.exists():
            return None
        try:
            data = read_json(self.state_path)
        except CorruptFileError:
            return None
        if not isinstance(data, dict):
            return None
        return parse_datetime(data.get("last_alive"))

    def save_last_alive(self, moment: datetime, clean_exit: bool = False) -> None:
        try:
            write_json_atomic(
                self.state_path,
                {"last_alive": moment.isoformat(timespec="seconds"), "clean_exit": clean_exit},
            )
        except OSError:
            log.exception("상태 파일 저장 실패")

    # ----- mp3 -----
    def import_sound(self, source: Path) -> tuple[str, str]:
        """mp3 를 데이터 폴더로 복사한다. (저장된 파일명, 원본 표시 이름) 반환.

        원본을 지우거나 옮겨도 알람이 계속 동작한다. 같은 내용의 파일은 한 번만 저장한다.
        """
        source = Path(source)
        data = source.read_bytes()
        digest = hashlib.sha1(data).hexdigest()[:12]
        stem = re.sub(r"[^\w.\- ]", "_", source.stem).strip(" .")[:40] or "sound"
        suffix = source.suffix.lower() if re.fullmatch(r"\.\w{1,5}", source.suffix) else ".mp3"
        name = f"{digest}_{stem}{suffix}"
        dest = self.sounds_dir / name
        if not dest.exists():
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
        return name, source.name

    def sound_path(self, alarm: Alarm) -> Path | None:
        """알람에 지정된 mp3 의 저장 경로 (지정하지 않았으면 None = 기본 알람음)."""
        if not alarm.sound_file:
            return None
        return self.sounds_dir / Path(alarm.sound_file).name

    def sound_missing(self, alarm: Alarm) -> bool:
        path = self.sound_path(alarm)
        return path is not None and not path.is_file()

    def cleanup_sounds(self, alarms: list[Alarm]) -> int:
        """어떤 알람도 쓰지 않는 mp3 복사본을 지운다."""
        used = {Path(a.sound_file).name for a in alarms if a.sound_file}
        removed = 0
        try:
            entries = list(self.sounds_dir.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if entry.is_file() and entry.name not in used:
                try:
                    entry.unlink()
                    removed += 1
                except OSError:
                    log.warning("사용하지 않는 사운드 파일 삭제 실패: %s", entry)
        return removed
