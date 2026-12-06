"""경로 유틸리티.

* 데이터 폴더: Windows 는 %APPDATA%/AlarmApp, 그 외 OS(개발용)는 ~/.config/AlarmApp
  환경 변수 ALARMAPP_DATA_DIR 로 바꿀 수 있다(테스트, 자체 점검용).
* 리소스 폴더: PyInstaller 단일 exe 로 실행되면 sys._MEIPASS(임시 압축 해제 폴더) 아래의
  assets, 소스로 실행되면 프로젝트 루트의 assets 를 사용한다.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME

DATA_DIR_ENV = "ALARMAPP_DATA_DIR"


def is_frozen() -> bool:
    """PyInstaller 등으로 빌드된 exe 에서 실행 중인지 여부."""
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """소스 실행 시 프로젝트 루트 (src/alarmapp/paths.py 기준 두 단계 위)."""
    return Path(__file__).resolve().parents[2]


def resource_root() -> Path:
    """번들 리소스의 기준 폴더. exe 에서는 sys._MEIPASS 를 사용한다."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return project_root()


def resource_path(*parts: str) -> Path:
    """assets 폴더 안의 리소스 경로. 예: resource_path("sounds", "default_alarm.mp3")"""
    return resource_root().joinpath("assets", *parts)


def main_script_path() -> Path:
    """소스 실행 시 진입점(src/main.py) 경로. 자동 실행 등록에 사용한다."""
    return project_root() / "src" / "main.py"


def app_data_dir(create: bool = True) -> Path:
    """사용자 데이터 폴더(알람 JSON, 복사된 mp3, 로그)."""
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        base = Path(appdata) / APP_NAME
    else:
        config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        base = Path(config_home) / APP_NAME
    if create:
        base.mkdir(parents=True, exist_ok=True)
    return base
