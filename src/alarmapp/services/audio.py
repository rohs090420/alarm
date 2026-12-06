"""알람음 재생 (pygame.mixer).

대체 순서
    1. 알람에 지정한 mp3
    2. 내장 기본 알람음 (assets/sounds/default_alarm.mp3)
    3. 내장 비프음 (assets/sounds/fallback_beep.wav)
    4. Windows 시스템 사운드 (winsound, pygame 출력이 안 될 때)
    5. 무음 (팝업만 표시)

어떤 단계에서 실패해도 예외를 밖으로 던지지 않는다. 오디오 장치가 없어도 프로그램은 계속
동작하며, 사용자에게 보여줄 경고 문구를 PlaybackResult.warning 으로 돌려준다.

페이드 인은 update() 를 주기적으로(약 100ms) 호출하면 볼륨을 0 → 목표값으로 올린다.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_NO_SIGNAL_HANDLERS", "1")  # SDL 이 SIGINT/SIGTERM 을 가로채지 않게

log = logging.getLogger(__name__)

SOURCE_FILE = "file"
SOURCE_DEFAULT = "default"
SOURCE_BEEP = "beep"
SOURCE_SYSTEM = "system"
SOURCE_NONE = "none"

WARN_FILE_MISSING = "알람 mp3 파일({name})을 찾을 수 없어 기본 알림음으로 재생합니다."
WARN_FILE_FAILED = "알람 mp3 파일({name})을 재생할 수 없어 기본 알림음으로 재생합니다."
WARN_SYSTEM_SOUND = "오디오 출력을 초기화하지 못해 Windows 기본 알림음으로 재생합니다."
WARN_NO_AUDIO = "사용할 수 있는 오디오 장치가 없어 소리 없이 알람을 표시합니다."


@dataclass(frozen=True)
class PlaybackResult:
    playing: bool
    source: str
    warning: str | None = None


class MixerBackend(Protocol):
    def init(self) -> None: ...
    def load(self, path: Path) -> None: ...
    def play(self, loops: int) -> None: ...
    def set_volume(self, volume: float) -> None: ...
    def stop(self) -> None: ...
    def is_busy(self) -> bool: ...
    def quit(self) -> None: ...


class SystemSoundBackend(Protocol):
    def available(self) -> bool: ...
    def play_loop(self, wav: Path | None) -> None: ...
    def stop(self) -> None: ...


class PygameMixerBackend:
    """pygame.mixer.music 래퍼 (mp3 를 스트리밍 재생)."""

    def __init__(self) -> None:
        self._pygame: Any = None

    def _module(self) -> Any:
        if self._pygame is None:
            import pygame  # noqa: PLC0415 - 필요할 때만 로드 (시작 속도)

            self._pygame = pygame
        return self._pygame

    def init(self) -> None:
        pygame = self._module()
        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=2048)

    def load(self, path: Path) -> None:
        self._module().mixer.music.load(str(path))

    def play(self, loops: int) -> None:
        self._module().mixer.music.play(loops=loops)

    def set_volume(self, volume: float) -> None:
        self._module().mixer.music.set_volume(max(0.0, min(1.0, volume)))

    def stop(self) -> None:
        pygame = self._module()
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            try:
                pygame.mixer.music.unload()
            except Exception:  # pygame 구버전
                pass

    def is_busy(self) -> bool:
        pygame = self._module()
        return bool(pygame.mixer.get_init()) and bool(pygame.mixer.music.get_busy())

    def quit(self) -> None:
        if self._pygame is not None and self._pygame.mixer.get_init():
            self._pygame.mixer.quit()


class WinsoundBackend:
    """pygame 출력이 실패했을 때 쓰는 Windows 기본 사운드 (winmm)."""

    def available(self) -> bool:
        return sys.platform == "win32"

    def play_loop(self, wav: Path | None) -> None:
        import winsound  # noqa: PLC0415

        flags = winsound.SND_ASYNC | winsound.SND_LOOP | winsound.SND_NODEFAULT
        if wav is not None and Path(wav).is_file():
            winsound.PlaySound(str(wav), flags | winsound.SND_FILENAME)
        else:
            winsound.PlaySound("SystemExclamation", flags | winsound.SND_ALIAS)

    def stop(self) -> None:
        if sys.platform == "win32":
            import winsound  # noqa: PLC0415

            winsound.PlaySound(None, 0)


class AudioEngine:
    def __init__(
        self,
        default_sound: Path | None = None,
        beep_sound: Path | None = None,
        *,
        mixer: MixerBackend | None = None,
        system: SystemSoundBackend | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.default_sound = default_sound
        self.beep_sound = beep_sound
        self.mixer: MixerBackend = mixer or PygameMixerBackend()
        self.system: SystemSoundBackend = system or WinsoundBackend()
        self._clock = clock
        self._active: str | None = None  # 재생 중인 백엔드 ("mixer" | "system")
        self._loop = False
        self._target = 1.0
        self._fade_seconds = 0.0
        self._started_at = 0.0
        self._volume = 0.0
        self.owner: str | None = None  # 재생을 시작한 쪽 ("ring" | "preview")
        self.last_result: PlaybackResult | None = None

    # ----- 상태 -----
    @property
    def is_playing(self) -> bool:
        if self._active == "system":
            return True
        if self._active == "mixer":
            try:
                return self.mixer.is_busy()
            except Exception:
                return False
        return False

    @property
    def current_volume(self) -> float:
        return self._volume

    @property
    def is_fading(self) -> bool:
        return self._active == "mixer" and self._fade_seconds > 0 and self._volume < self._target

    def mixer_available(self) -> bool:
        try:
            self.mixer.init()
            return True
        except Exception as exc:
            log.warning("오디오 믹서 초기화 실패: %s", exc)
            return False

    # ----- 재생 -----
    def play(
        self,
        path: Path | None,
        *,
        volume: int = 80,
        loop: bool = True,
        fade_in_seconds: float = 0.0,
        display_name: str | None = None,
        owner: str | None = None,
    ) -> PlaybackResult:
        self.stop()
        self.owner = owner
        target = max(0.0, min(1.0, volume / 100.0))
        name = display_name or (Path(path).name if path else "")
        warning: str | None = None

        candidates: list[tuple[str, Path]] = []
        if path is not None:
            if Path(path).is_file():
                candidates.append((SOURCE_FILE, Path(path)))
            else:
                warning = WARN_FILE_MISSING.format(name=name)
        for source, fallback in ((SOURCE_DEFAULT, self.default_sound), (SOURCE_BEEP, self.beep_sound)):
            if fallback is not None and Path(fallback).is_file():
                candidates.append((source, Path(fallback)))

        if candidates and self.mixer_available():
            for source, candidate in candidates:
                try:
                    self.mixer.load(candidate)
                    self.mixer.set_volume(0.0 if fade_in_seconds > 0 else target)
                    self.mixer.play(-1 if loop else 0)
                except Exception as exc:
                    log.warning("재생 실패 (%s): %s", candidate, exc)
                    if source == SOURCE_FILE:
                        warning = WARN_FILE_FAILED.format(name=name)
                    continue
                self._begin("mixer", target, fade_in_seconds, loop)
                return self._finish(PlaybackResult(True, source, warning))

        if self.system.available():
            try:
                self.system.play_loop(self.beep_sound)
                self._begin("system", target, 0.0, True)
                message = WARN_SYSTEM_SOUND if warning is None else f"{warning} {WARN_SYSTEM_SOUND}"
                return self._finish(PlaybackResult(True, SOURCE_SYSTEM, message))
            except Exception as exc:
                log.warning("시스템 사운드 재생 실패: %s", exc)

        return self._finish(PlaybackResult(False, SOURCE_NONE, WARN_NO_AUDIO))

    def preview(self, path: Path | None, volume: int, display_name: str | None = None) -> PlaybackResult:
        """미리듣기: 한 번 재생, 페이드 없음."""
        return self.play(path, volume=volume, loop=False, display_name=display_name, owner="preview")

    def stop_if_owner(self, owner: str) -> None:
        """다른 쪽(예: 울리는 알람)이 시작한 재생은 건드리지 않고 멈춘다."""
        if self.owner == owner:
            self.stop()

    def set_volume(self, volume: int) -> None:
        """재생 중 볼륨 변경 (미리듣기 중 슬라이더 조절)."""
        self._target = max(0.0, min(1.0, volume / 100.0))
        if self._active == "mixer" and not self.is_fading:
            self._apply_volume(self._target)

    def update(self) -> None:
        """페이드 인 진행. 주기적으로 호출한다."""
        if self._active != "mixer" or self._fade_seconds <= 0:
            return
        elapsed = self._clock() - self._started_at
        ratio = min(1.0, max(0.0, elapsed / self._fade_seconds))
        self._apply_volume(self._target * ratio)
        if ratio >= 1.0:
            self._fade_seconds = 0.0

    def finished(self) -> bool:
        """반복하지 않는 재생이 끝났는지."""
        return self._active == "mixer" and not self._loop and not self.is_playing

    def stop(self) -> None:
        active, self._active = self._active, None
        self._fade_seconds = 0.0
        self.owner = None
        if active == "mixer":
            try:
                self.mixer.stop()
            except Exception as exc:
                log.warning("재생 중지 실패: %s", exc)
        elif active == "system":
            try:
                self.system.stop()
            except Exception as exc:
                log.warning("시스템 사운드 중지 실패: %s", exc)

    def shutdown(self) -> None:
        self.stop()
        try:
            self.mixer.quit()
        except Exception:
            pass

    # ----- 내부 -----
    def _begin(self, backend: str, target: float, fade: float, loop: bool) -> None:
        self._active = backend
        self._target = target
        self._loop = loop
        self._fade_seconds = max(0.0, float(fade)) if backend == "mixer" else 0.0
        self._started_at = self._clock()
        self._volume = 0.0 if self._fade_seconds > 0 else target

    def _apply_volume(self, value: float) -> None:
        self._volume = value
        try:
            self.mixer.set_volume(value)
        except Exception as exc:
            log.warning("볼륨 설정 실패: %s", exc)

    def _finish(self, result: PlaybackResult) -> PlaybackResult:
        self.last_result = result
        return result
