"""오디오 재생: 대체 재생, 오디오 장치 없음, 페이드 인."""

from pathlib import Path

import pytest

from alarmapp.paths import resource_path
from alarmapp.services.audio import (
    SOURCE_BEEP,
    SOURCE_DEFAULT,
    SOURCE_FILE,
    SOURCE_NONE,
    SOURCE_SYSTEM,
    AudioEngine,
    PygameMixerBackend,
)


class FakeMixer:
    def __init__(self, *, init_error=None, bad_files=()):
        self.init_error = init_error
        self.bad_files = {Path(p).name for p in bad_files}
        self.loaded = None
        self.loops = None
        self.volumes = []
        self.busy = False

    def init(self):
        if self.init_error:
            raise self.init_error

    def load(self, path):
        if Path(path).name in self.bad_files:
            raise RuntimeError("Unrecognized audio format")
        self.loaded = Path(path)

    def play(self, loops):
        self.loops = loops
        self.busy = True

    def set_volume(self, volume):
        self.volumes.append(round(volume, 3))

    def stop(self):
        self.busy = False

    def is_busy(self):
        return self.busy

    def quit(self):
        pass


class FakeSystem:
    def __init__(self, available=True, error=None):
        self._available = available
        self.error = error
        self.playing = False

    def available(self):
        return self._available

    def play_loop(self, wav):
        if self.error:
            raise self.error
        self.playing = True

    def stop(self):
        self.playing = False


@pytest.fixture
def sounds(tmp_path):
    default = tmp_path / "default_alarm.mp3"
    beep = tmp_path / "fallback_beep.wav"
    user = tmp_path / "user.mp3"
    for p in (default, beep, user):
        p.write_bytes(b"x")
    return default, beep, user


def engine(sounds, mixer=None, system=None, clock=None):
    default, beep, _ = sounds
    kwargs = {"mixer": mixer or FakeMixer(), "system": system or FakeSystem(available=False)}
    if clock:
        kwargs["clock"] = clock
    return AudioEngine(default, beep, **kwargs)


def test_plays_user_file(sounds):
    mixer = FakeMixer()
    result = engine(sounds, mixer).play(sounds[2], volume=50, loop=True)
    assert result.playing and result.source == SOURCE_FILE and result.warning is None
    assert mixer.loaded == sounds[2]
    assert mixer.loops == -1
    assert mixer.volumes[-1] == 0.5


def test_no_loop_plays_once(sounds):
    mixer = FakeMixer()
    audio = engine(sounds, mixer)
    audio.play(sounds[2], volume=80, loop=False)
    assert mixer.loops == 0
    mixer.busy = False
    assert audio.finished()


def test_missing_file_falls_back_to_default_with_warning(sounds, tmp_path):
    mixer = FakeMixer()
    result = engine(sounds, mixer).play(tmp_path / "deleted.mp3", volume=80, display_name="deleted.mp3")
    assert result.playing and result.source == SOURCE_DEFAULT
    assert "찾을 수 없어" in result.warning and "deleted.mp3" in result.warning
    assert mixer.loaded == sounds[0]


def test_broken_file_falls_back_with_warning(sounds):
    mixer = FakeMixer(bad_files=[sounds[2]])
    result = engine(sounds, mixer).play(sounds[2], volume=80)
    assert result.source == SOURCE_DEFAULT
    assert "재생할 수 없어" in result.warning


def test_default_also_broken_uses_beep(sounds):
    mixer = FakeMixer(bad_files=[sounds[2], sounds[0]])
    result = engine(sounds, mixer).play(sounds[2], volume=80)
    assert result.source == SOURCE_BEEP and result.playing


def test_no_path_means_builtin_default(sounds):
    mixer = FakeMixer()
    result = engine(sounds, mixer).play(None, volume=80)
    assert result.source == SOURCE_DEFAULT and result.warning is None


def test_no_audio_device_uses_system_sound(sounds):
    system = FakeSystem(available=True)
    mixer = FakeMixer(init_error=RuntimeError("No available audio device"))
    audio = engine(sounds, mixer, system)
    result = audio.play(sounds[2], volume=80)
    assert result.playing and result.source == SOURCE_SYSTEM and result.warning
    assert system.playing
    audio.stop()
    assert not system.playing


def test_no_audio_at_all_does_not_crash(sounds):
    mixer = FakeMixer(init_error=RuntimeError("No available audio device"))
    system = FakeSystem(available=True, error=RuntimeError("Failed to play sound"))
    audio = engine(sounds, mixer, system)
    result = audio.play(sounds[2], volume=80)
    assert not result.playing and result.source == SOURCE_NONE
    assert "오디오 장치" in result.warning
    audio.update()
    audio.stop()
    audio.shutdown()
    assert not audio.is_playing


def test_fade_in_raises_volume_gradually(sounds):
    now = [100.0]
    mixer = FakeMixer()
    audio = engine(sounds, mixer, clock=lambda: now[0])
    audio.play(sounds[2], volume=80, fade_in_seconds=10)
    assert mixer.volumes[0] == 0.0
    assert audio.is_fading
    now[0] += 5
    audio.update()
    assert audio.current_volume == pytest.approx(0.4)
    now[0] += 5
    audio.update()
    assert audio.current_volume == pytest.approx(0.8)
    assert not audio.is_fading
    now[0] += 5
    audio.update()
    assert audio.current_volume == pytest.approx(0.8)


def test_volume_change_during_preview(sounds):
    mixer = FakeMixer()
    audio = engine(sounds, mixer)
    audio.preview(sounds[2], 30)
    audio.set_volume(90)
    assert mixer.volumes[-1] == 0.9


def test_real_pygame_loads_bundled_sounds():
    """실제 pygame 으로 번들 리소스(mp3, wav)를 불러올 수 있는지 (dummy 오디오 드라이버)."""
    pytest.importorskip("pygame")
    default = resource_path("sounds", "default_alarm.mp3")
    beep = resource_path("sounds", "fallback_beep.wav")
    assert default.is_file() and beep.is_file()
    audio = AudioEngine(default, beep, mixer=PygameMixerBackend(), system=FakeSystem(available=False))
    result = audio.play(None, volume=10, loop=False)
    assert result.source == SOURCE_DEFAULT, result
    result = audio.play(beep, volume=10, loop=False)
    assert result.source == SOURCE_FILE, result
    audio.shutdown()
