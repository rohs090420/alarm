"""윈도우 시작 시 자동 실행 (레지스트리 HKCU\\...\\Run 키)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from .. import APP_NAME
from ..paths import is_frozen, main_script_path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = APP_NAME
MINIMIZED_ARG = "--minimized"


class AutostartError(RuntimeError):
    pass


def is_supported() -> bool:
    return sys.platform == "win32"


def _winreg() -> Any:
    import winreg  # noqa: PLC0415 - Windows 전용

    return winreg


def build_command(minimized: bool = True) -> str:
    """레지스트리에 등록할 실행 명령."""
    if is_frozen():
        parts = [f'"{sys.executable}"']
    else:
        python = Path(sys.executable)
        pythonw = python.with_name("pythonw.exe")
        interpreter = pythonw if pythonw.exists() else python
        parts = [f'"{interpreter}"', f'"{main_script_path()}"']
    if minimized:
        parts.append(MINIMIZED_ARG)
    return " ".join(parts)


def get_registered_command(winreg: Any = None) -> str | None:
    if winreg is None:
        if not is_supported():
            return None
        winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return str(value)
    except FileNotFoundError:
        return None
    except OSError as exc:
        log.warning("자동 실행 상태 확인 실패: %s", exc)
        return None


def is_enabled(winreg: Any = None) -> bool:
    return get_registered_command(winreg) is not None


def set_enabled(enabled: bool, minimized: bool = True, winreg: Any = None) -> None:
    if winreg is None:
        if not is_supported():
            raise AutostartError("자동 실행은 Windows 에서만 지원됩니다.")
        winreg = _winreg()
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, build_command(minimized))
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        raise AutostartError(f"레지스트리를 변경하지 못했습니다: {exc}") from exc


def sync(enabled: bool, minimized: bool = True, winreg: Any = None) -> None:
    """설정값과 레지스트리를 맞춘다 (exe 위치가 바뀌었으면 경로 갱신)."""
    if winreg is None and not is_supported():
        return
    current = get_registered_command(winreg)
    wanted = build_command(minimized) if enabled else None
    if current != wanted:
        set_enabled(enabled, minimized, winreg)
