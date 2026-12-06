"""Windows 전용 기능 (ctypes). 다른 OS 에서는 아무 일도 하지 않는다.

* 창을 최상위(topmost)로 고정하고 앞으로 가져오기 (전체화면 프로그램 위에 알람 팝업 표시)
* 작업 표시줄 깜빡임
* 절전 모드 진입/복귀 메시지(WM_POWERBROADCAST) 해석
* 알람이 울리는 동안 화면 켜짐 유지, 절전 방지 (SetThreadExecutionState)
* 알람 시각에 절전 모드에서 깨우기 (대기 타이머, 전원 옵션에서 "절전 모드 해제 타이머 허용" 필요)
"""

from __future__ import annotations

import ctypes
import logging
import sys
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
SW_RESTORE = 9
ASFW_ANY = 0xFFFFFFFF
FLASHW_ALL = 0x3
FLASHW_TIMERNOFG = 0xC
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

_user32: Any = None
_kernel32: Any = None


def _dlls() -> tuple[Any, Any]:
    """user32/kernel32 를 한 번만 불러와 함수 시그니처를 지정한다."""
    global _user32, _kernel32
    if _user32 is None:
        from ctypes import wintypes as wt

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
        user32.SetWindowPos.restype = wt.BOOL
        user32.SetForegroundWindow.argtypes = [wt.HWND]
        user32.SetForegroundWindow.restype = wt.BOOL
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wt.HWND
        user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user32.GetWindowThreadProcessId.restype = wt.DWORD
        user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
        user32.AttachThreadInput.restype = wt.BOOL
        user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wt.BOOL
        user32.BringWindowToTop.argtypes = [wt.HWND]
        user32.BringWindowToTop.restype = wt.BOOL
        user32.IsIconic.argtypes = [wt.HWND]
        user32.IsIconic.restype = wt.BOOL
        user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
        user32.AllowSetForegroundWindow.restype = wt.BOOL
        user32.FlashWindowEx.argtypes = [ctypes.POINTER(FLASHWINFO)]
        user32.FlashWindowEx.restype = wt.BOOL

        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wt.DWORD
        kernel32.SetThreadExecutionState.argtypes = [wt.DWORD]
        kernel32.SetThreadExecutionState.restype = wt.DWORD
        kernel32.CreateWaitableTimerW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
        kernel32.CreateWaitableTimerW.restype = wt.HANDLE
        kernel32.SetWaitableTimer.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(ctypes.c_longlong),
            wt.LONG,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wt.BOOL,
        ]
        kernel32.SetWaitableTimer.restype = wt.BOOL
        kernel32.CancelWaitableTimer.argtypes = [wt.HANDLE]
        kernel32.CancelWaitableTimer.restype = wt.BOOL
        kernel32.CloseHandle.argtypes = [wt.HANDLE]
        kernel32.CloseHandle.restype = wt.BOOL
        _user32, _kernel32 = user32, kernel32
    return _user32, _kernel32


if IS_WINDOWS:
    from ctypes import wintypes as _wt

    class FLASHWINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", _wt.UINT),
            ("hwnd", _wt.HWND),
            ("dwFlags", _wt.DWORD),
            ("uCount", _wt.UINT),
            ("dwTimeout", _wt.DWORD),
        ]
else:  # pragma: no cover - 타입 자리표시자
    FLASHWINFO = None  # type: ignore[assignment,misc]


def _hwnd(widget: Any) -> int:
    return int(widget.winId())


def set_topmost(widget: Any) -> None:
    if not IS_WINDOWS:
        return
    try:
        user32, _ = _dlls()
        user32.SetWindowPos(_hwnd(widget), HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    except Exception:
        log.exception("최상위 창 설정 실패")


def bring_to_front(widget: Any) -> None:
    """포커스 제한을 우회해 창을 앞으로 가져온다."""
    if not IS_WINDOWS:
        return
    try:
        user32, kernel32 = _dlls()
        hwnd = _hwnd(widget)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        foreground = user32.GetForegroundWindow()
        fg_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        my_thread = kernel32.GetCurrentThreadId()
        attached = False
        if fg_thread and fg_thread != my_thread:
            attached = bool(user32.AttachThreadInput(fg_thread, my_thread, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(fg_thread, my_thread, False)
    except Exception:
        log.exception("창 앞으로 가져오기 실패")


def flash(widget: Any, count: int = 10) -> None:
    if not IS_WINDOWS:
        return
    try:
        user32, _ = _dlls()
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), _hwnd(widget), FLASHW_ALL | FLASHW_TIMERNOFG, count, 0)
        user32.FlashWindowEx(ctypes.byref(info))
    except Exception:
        log.exception("작업 표시줄 깜빡임 실패")


def allow_set_foreground_any() -> None:
    """두 번째 실행된 프로세스가 기존 인스턴스에 포커스를 넘겨줄 수 있게 허용."""
    if not IS_WINDOWS:
        return
    try:
        user32, _ = _dlls()
        user32.AllowSetForegroundWindow(ASFW_ANY)
    except Exception:
        log.exception("AllowSetForegroundWindow 실패")


def keep_awake(enabled: bool) -> None:
    """알람이 울리는 동안 화면을 켜고 절전 진입을 막는다."""
    if not IS_WINDOWS:
        return
    try:
        _, kernel32 = _dlls()
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if enabled else ES_CONTINUOUS
        kernel32.SetThreadExecutionState(flags)
    except Exception:
        log.exception("SetThreadExecutionState 실패")


def power_event(event_type: Any, message: Any) -> str | None:
    """네이티브 이벤트에서 절전/복귀를 판별한다. 'suspend' | 'resume' | None"""
    if not IS_WINDOWS:
        return None
    try:
        kind = bytes(event_type) if not isinstance(event_type, str) else event_type.encode()
        if kind != b"windows_generic_MSG":
            return None
        from ctypes import wintypes as wt

        msg = wt.MSG.from_address(int(message))
        if msg.message != WM_POWERBROADCAST:
            return None
        if msg.wParam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
            return "resume"
        if msg.wParam == PBT_APMSUSPEND:
            return "suspend"
    except Exception:
        log.debug("네이티브 이벤트 해석 실패", exc_info=True)
    return None


def to_filetime(moment: datetime) -> int:
    """로컬(naive) 또는 시간대가 있는 시각 → UTC FILETIME (1601-01-01 부터 100ns 단위)."""
    utc = moment.astimezone(timezone.utc)
    delta = utc - datetime(1601, 1, 1, tzinfo=timezone.utc)
    return (delta.days * 86400 + delta.seconds) * 10_000_000 + delta.microseconds * 10


class WakeTimer:
    """지정한 시각에 컴퓨터를 절전 모드에서 깨우는 대기 타이머."""

    def __init__(self) -> None:
        self._handle: int | None = None
        self.armed_for: datetime | None = None

    @property
    def supported(self) -> bool:
        return IS_WINDOWS

    def set(self, moment: datetime) -> bool:
        if not IS_WINDOWS:
            return False
        try:
            _, kernel32 = _dlls()
            if not self._handle:
                self._handle = kernel32.CreateWaitableTimerW(None, True, None)
                if not self._handle:
                    return False
            due = ctypes.c_longlong(to_filetime(moment))  # 양수 = 절대 시각
            ok = bool(kernel32.SetWaitableTimer(self._handle, ctypes.byref(due), 0, None, None, True))
            self.armed_for = moment if ok else None
            return ok
        except Exception:
            log.exception("절전 해제 타이머 설정 실패")
            return False

    def cancel(self) -> None:
        if IS_WINDOWS and self._handle:
            try:
                _, kernel32 = _dlls()
                kernel32.CancelWaitableTimer(self._handle)
            except Exception:
                log.exception("절전 해제 타이머 취소 실패")
        self.armed_for = None

    def close(self) -> None:
        self.cancel()
        if IS_WINDOWS and self._handle:
            try:
                _, kernel32 = _dlls()
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
        self._handle = None


def set_app_user_model_id(app_id: str) -> None:
    """작업 표시줄에서 python.exe 대신 이 앱의 아이콘으로 묶이게 한다."""
    if not IS_WINDOWS:
        return
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        log.debug("AppUserModelID 설정 실패", exc_info=True)


def set_dark_title_bar(widget: Any) -> None:
    """Windows 10/11 제목 표시줄을 어둡게 (다크 테마와 맞춤)."""
    if not IS_WINDOWS:
        return
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (구버전 Windows 10 은 19)
            if dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(_hwnd(widget)), attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                break
    except Exception:
        log.debug("다크 제목 표시줄 설정 실패", exc_info=True)
