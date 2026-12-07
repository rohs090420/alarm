"""Qt 계층 통합 테스트 (화면 없이 offscreen 으로 실행)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from alarmapp.controller import AlarmController  # noqa: E402
from alarmapp.core.models import Alarm, AppSettings, CustomHoliday  # noqa: E402
from alarmapp.core.scheduler import KIND_ALARM, FireEvent  # noqa: E402
from alarmapp.services import autostart  # noqa: E402
from alarmapp.services.audio import AudioEngine  # noqa: E402
from alarmapp.services.storage import Storage  # noqa: E402
from conftest import FixedHolidays  # noqa: E402
from test_audio import FakeMixer, FakeSystem  # noqa: E402

XMAS = date(2026, 12, 25)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    from alarmapp.ui import theme

    theme.apply(app)
    return app


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.now = moment

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 24, 6, 0))  # 목요일 06:00


@pytest.fixture
def controller(qapp, tmp_path, clock):
    storage = Storage(tmp_path)
    ctrl = AlarmController(storage, provider=FixedHolidays({XMAS: "기독탄신일"}), clock=clock)
    yield ctrl
    ctrl.service._timer.stop()


@pytest.fixture
def audio(tmp_path):
    default = tmp_path / "default.mp3"
    beep = tmp_path / "beep.wav"
    default.write_bytes(b"x")
    beep.write_bytes(b"x")
    return AudioEngine(default, beep, mixer=FakeMixer(), system=FakeSystem(available=False))


def weekday_alarm(**kw) -> Alarm:
    return Alarm(hour=7, minute=0, repeat_days=[0, 1, 2, 3, 4], label="기상", **kw)


# ---------------------------------------------------------------------------
# 컨트롤러
# ---------------------------------------------------------------------------

def test_controller_add_arms_and_persists(controller, tmp_path, clock):
    alarm = controller.add_alarm(weekday_alarm())
    assert alarm.armed_at == clock.now
    assert len(Storage(tmp_path).load_alarms()) == 1
    upcoming = controller.next_alarm()
    assert upcoming[1] == datetime(2026, 12, 24, 7, 0)


def test_controller_ring_signal_from_tick(controller, clock):
    controller.add_alarm(weekday_alarm())
    fired = []
    controller.ring.connect(fired.append)
    controller.scheduler.reset_clock(datetime(2026, 12, 24, 6, 59, 59, 800000))
    clock.now = datetime(2026, 12, 24, 7, 0, 0, 50000)
    controller.check_now()
    assert len(fired) == 1 and fired[0][0].kind == KIND_ALARM


def test_test_alarm_rings_one_minute_later(controller, clock):
    alarm = controller.create_test_alarm()
    assert alarm.is_test and alarm.date == clock.now.date()
    target = clock.now + timedelta(minutes=1)
    assert (alarm.hour, alarm.minute, alarm.second) == (target.hour, target.minute, target.second)
    controller.create_test_alarm()
    assert sum(a.is_test for a in controller.alarms) == 1  # 이전 테스트 알람은 교체
    fired = []
    controller.ring.connect(fired.append)
    controller.scheduler.reset_clock(clock.now + timedelta(seconds=59, milliseconds=900))
    clock.now = clock.now + timedelta(seconds=60, milliseconds=100)
    controller.check_now()
    assert len(fired) == 1
    assert not controller.alarms[0].enabled  # 일회성 → 자동 꺼짐


def test_toggle_and_duplicate(controller):
    alarm = controller.add_alarm(weekday_alarm())
    controller.set_enabled(alarm.id, False)
    assert not controller.alarm_by_id(alarm.id).enabled
    clone = controller.duplicate_alarm(alarm.id)
    assert clone.id != alarm.id and len(controller.alarms) == 2
    controller.delete_alarm(alarm.id)
    assert [a.id for a in controller.alarms] == [clone.id]


def test_holiday_changes_persist_separately(controller, tmp_path):
    controller.add_holiday(CustomHoliday("방학", date(2026, 12, 28), date(2027, 1, 2)))
    assert (tmp_path / "holidays_custom.json").exists()
    assert controller.calendar.is_personal_holiday(date(2026, 12, 30))
    added = controller.import_holidays([CustomHoliday("방학", date(2026, 12, 28), date(2027, 1, 2))])
    assert added == 0  # 중복은 건너뜀


def test_next_alarm_skips_holiday(controller, clock):
    clock.now = datetime(2026, 12, 24, 8, 0)
    controller.add_alarm(weekday_alarm(skip_public_holidays=True))
    assert controller.next_alarm()[1] == datetime(2026, 12, 28, 7, 0)


def test_settings_apply(controller, tmp_path):
    new = AppSettings(use_24h=True, missed_grace_minutes=3)
    controller.apply_settings(new)
    assert controller.scheduler.grace == timedelta(minutes=3)
    assert Storage(tmp_path).load_settings().use_24h


# ---------------------------------------------------------------------------
# 화면
# ---------------------------------------------------------------------------

def test_main_window_shows_cards_and_next_alarm(controller, audio):
    from alarmapp.ui.main_window import MainWindow

    controller.add_alarm(weekday_alarm())
    controller.add_alarm(Alarm(hour=9, minute=30, label="회의", date=date(2026, 12, 30)))
    window = MainWindow(controller, audio, tray_available=False)
    assert len(window.cards) == 2
    assert window.next_label.text() == "1시간 후에 알람이 울립니다"
    assert "기상" in window.next_detail.text()
    window.close()


def test_card_shows_today_skipped_by_holiday(controller, clock):
    from alarmapp.ui.alarm_card import alarm_status

    clock.now = datetime(2026, 12, 25, 6, 0)
    alarm = controller.add_alarm(weekday_alarm(skip_public_holidays=True))
    texts = [line.text for line in alarm_status(controller, alarm, clock.now)]
    assert any("오늘은 휴일이라 건너뜀" in t and "기독탄신일" in t for t in texts)
    assert any("12월 28일" in t for t in texts)


def test_card_warns_when_sound_file_missing(controller, clock):
    from alarmapp.ui.alarm_card import alarm_status

    alarm = controller.add_alarm(weekday_alarm(sound_file="gone.mp3", sound_name="gone.mp3"))
    texts = [line.text for line in alarm_status(controller, alarm, clock.now)]
    assert any("mp3 파일이 없어" in t for t in texts)


def test_calendar_counts_ringing_and_skipped(controller, clock):
    from alarmapp.ui.calendar_view import CalendarTab, alarms_on_day

    controller.add_alarm(weekday_alarm(skip_public_holidays=True))
    today = clock.now.date()
    assert len(alarms_on_day(controller, date(2026, 12, 24), today).ringing) == 1
    xmas = alarms_on_day(controller, XMAS, today)
    assert xmas.ringing == [] and len(xmas.skipped) == 1
    assert alarms_on_day(controller, date(2026, 12, 26), today).ringing == []  # 토요일
    tab = CalendarTab(controller)
    tab.resize(560, 600)
    tab.month_view.grab()  # 그리기 오류가 없는지
    assert "기독탄신일" in tab.month_view.tooltip_for(XMAS)


def test_editor_creates_alarm_with_copied_sound(controller, audio, tmp_path):
    from alarmapp.ui.alarm_editor import AlarmEditor

    song = tmp_path / "song.mp3"
    song.write_bytes(b"ID3data")
    editor = AlarmEditor(controller, audio)
    editor.time_picker.set_time(6, 45)
    editor.label_edit.setText("운동")
    editor.days.set_days([0, 2, 4])
    editor.skip_public.setChecked(True)
    editor._sound_source = song
    editor._save()
    assert editor.result() == 1
    alarm = controller.alarms[0]
    assert (alarm.hour, alarm.minute, alarm.label, alarm.repeat_days) == (6, 45, "운동", [0, 2, 4])
    assert alarm.skip_public_holidays
    song.unlink()  # 원본 삭제 후에도 복사본이 있음
    assert controller.sound_path(alarm).read_bytes() == b"ID3data"


def test_editor_disables_holiday_options_for_one_shot(controller, audio):
    from alarmapp.ui.alarm_editor import AlarmEditor

    editor = AlarmEditor(controller, audio)
    editor.days.set_days([])
    assert not editor.skip_public.isEnabled()
    editor.days.set_days([0, 1])
    assert editor.skip_public.isEnabled()
    editor.date_check.setChecked(True)
    assert not editor.skip_public.isEnabled() and not editor.days.isEnabled()
    editor.reject()


def test_time_picker_12h_round_trip(qapp):
    from alarmapp.ui.widgets import TimePicker

    picker = TimePicker(use_24h=False)
    for hour in (0, 7, 11, 12, 13, 23):
        picker.set_time(hour, 5)
        assert picker.time() == (hour, 5)
    picker24 = TimePicker(use_24h=True)
    picker24.set_time(18, 30)
    assert picker24.time() == (18, 30)


# ---------------------------------------------------------------------------
# 알람 울림
# ---------------------------------------------------------------------------

def test_ring_groups_simultaneous_alarms_and_snoozes_all(controller, audio, clock):
    from alarmapp.ui.ring_controller import RingController

    a = controller.add_alarm(weekday_alarm(snooze_minutes=5))
    b = controller.add_alarm(Alarm(hour=7, minute=0, label="약", snooze_minutes=10))
    notes = []
    ring = RingController(controller, audio, lambda t, m: notes.append((t, m)))
    moment = datetime(2026, 12, 24, 7, 0)
    ring.start([FireEvent(a.id, KIND_ALARM, moment, False), FireEvent(b.id, KIND_ALARM, moment, False)])
    assert ring.window is not None and ring.window.isVisible()
    assert ring.window.items_box.count() == 2
    assert audio.owner == "ring" and audio.is_playing
    clock.now = moment + timedelta(seconds=30)
    ring.snooze()
    assert ring.window is None and not audio.is_playing
    assert a.snooze_until == clock.now + timedelta(minutes=5)
    assert b.snooze_until == clock.now + timedelta(minutes=10)
    assert any(t == "스누즈" for t, _ in notes)


def test_ring_merges_late_alarm_into_same_popup(controller, audio):
    from alarmapp.ui.ring_controller import RingController

    a = controller.add_alarm(weekday_alarm())
    b = controller.add_alarm(Alarm(hour=7, minute=1, label="두 번째"))
    ring = RingController(controller, audio)
    ring.start([FireEvent(a.id, KIND_ALARM, datetime(2026, 12, 24, 7, 0), False)])
    window = ring.window
    ring.start([FireEvent(b.id, KIND_ALARM, datetime(2026, 12, 24, 7, 1), False)])
    assert ring.window is window and len(ring.events) == 2
    ring.dismiss()
    assert not ring.active


def test_ring_snooze_limit_disables_button(controller, audio):
    from alarmapp.ui.ring_controller import RingController

    a = controller.add_alarm(weekday_alarm(snooze_max=1))
    a.snooze_count = 1
    ring = RingController(controller, audio)
    ring.start([FireEvent(a.id, "snooze", datetime(2026, 12, 24, 7, 5), False)])
    assert not ring.window.snooze_btn.isEnabled()
    assert "초과" in ring.window.snooze_btn.text()
    ring.dismiss()
    assert a.snooze_count == 0


def test_ring_auto_stop(controller, audio):
    from alarmapp.ui.ring_controller import RingController

    a = controller.add_alarm(weekday_alarm(auto_stop_minutes=1))
    notes = []
    ring = RingController(controller, audio, lambda t, m: notes.append(t))
    ring.start([FireEvent(a.id, KIND_ALARM, datetime(2026, 12, 24, 7, 0), False)])
    assert ring._deadline is not None
    ring._deadline = 0  # 1분이 지난 것으로
    ring._on_timer()
    assert not ring.active and "알람 자동 정지" in notes


def test_ring_shows_warning_when_mp3_missing(controller, audio):
    from alarmapp.ui.ring_controller import RingController

    a = controller.add_alarm(weekday_alarm(sound_file="deleted.mp3", sound_name="내노래.mp3"))
    ring = RingController(controller, audio)
    ring.start([FireEvent(a.id, KIND_ALARM, datetime(2026, 12, 24, 7, 0), False)])
    assert ring.window.warning_label.isVisibleTo(ring.window)
    assert "내노래.mp3" in ring.window.warning_label.text()
    ring.dismiss()


# ---------------------------------------------------------------------------
# 자동 실행 / 단일 인스턴스
# ---------------------------------------------------------------------------

class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.values: dict[str, str] = {}

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def OpenKey(self, *_a):  # noqa: N802
        return self._Key()

    def CreateKeyEx(self, *_a):  # noqa: N802
        return self._Key()

    def QueryValueEx(self, _key, name):  # noqa: N802
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, _key, name, _r, _t, value):  # noqa: N802
        self.values[name] = value

    def DeleteValue(self, _key, name):  # noqa: N802
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


def test_autostart_registry_round_trip():
    reg = FakeWinreg()
    assert not autostart.is_enabled(reg)
    autostart.set_enabled(True, minimized=True, winreg=reg)
    command = reg.values[autostart.VALUE_NAME]
    assert command.endswith("--minimized") and "main.py" in command
    assert autostart.is_enabled(reg)
    reg.values[autostart.VALUE_NAME] = '"C:\\old\\AlarmApp.exe" --minimized'
    autostart.sync(True, True, reg)  # 경로가 바뀌었으면 갱신
    assert reg.values[autostart.VALUE_NAME] == command
    autostart.set_enabled(False, winreg=reg)
    assert not autostart.is_enabled(reg)
    autostart.set_enabled(False, winreg=reg)  # 이미 없어도 오류 없음


SECOND_INSTANCE_SCRIPT = """
import sys
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])
from alarmapp.services.single_instance import SingleInstance
print("primary" if SingleInstance(sys.argv[1]).acquire() else "secondary", flush=True)
"""


def _pump_until(qapp, done, timeout=20.0):
    from PySide6.QtCore import QEventLoop

    deadline = time.monotonic() + timeout
    while not done() and time.monotonic() < deadline:
        qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.01)
    return done()


def test_single_instance_blocks_second_and_signals_first(qapp, tmp_path):
    """두 번째 "프로세스"는 주 인스턴스가 되지 못하고, 첫 번째 인스턴스에 창 표시 요청을 보낸다."""
    from alarmapp.services.single_instance import SingleInstance

    first = SingleInstance(tmp_path)
    assert first.acquire()
    activated = []
    first.activated.connect(lambda: activated.append(True))

    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    proc = subprocess.Popen(
        [sys.executable, "-c", SECOND_INSTANCE_SCRIPT, str(tmp_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert _pump_until(qapp, lambda: proc.poll() is not None and activated)
        out, err = proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, err
    assert out.strip() == "secondary"
    assert activated

    first.release()
    third = SingleInstance(tmp_path)
    assert third.acquire()
    third.release()


def test_single_instance_same_process(qapp, tmp_path):
    from alarmapp.services import single_instance
    from alarmapp.services.single_instance import SingleInstance

    first = SingleInstance(tmp_path)
    assert first.acquire()
    activated = []
    first.activated.connect(lambda: activated.append(True))
    # 같은 스레드에서는 응답을 기다리는 동안 서버가 돌 수 없으므로 기다리지 않게 한다.
    old = single_instance.ACK_TIMEOUT_MS
    single_instance.ACK_TIMEOUT_MS = 0
    try:
        assert not SingleInstance(tmp_path).acquire()
    finally:
        single_instance.ACK_TIMEOUT_MS = old
    assert _pump_until(qapp, lambda: bool(activated), timeout=10)
    first.release()


def test_ics_import(tmp_path):
    from alarmapp.services.ics_import import load_ics_file

    ics = tmp_path / "cal.ics"
    ics.write_bytes(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:a\r\nSUMMARY:겨울 방학\r\nDTSTART;VALUE=DATE:20261221\r\nDTEND;VALUE=DATE:20270302\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:b\r\nSUMMARY:결혼기념일\r\nDTSTART;VALUE=DATE:20260510\r\nDTEND;VALUE=DATE:20260511\r\n"
        "RRULE:FREQ=YEARLY\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:c\r\nSUMMARY:시험\r\nDTSTART:20261215T090000\r\nDTEND:20261217T180000\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:d\r\nSUMMARY:하루\r\nDTSTART;VALUE=DATE:20261009\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n".encode("utf-8")
    )
    result = load_ics_file(ics)
    by_name = {h.name: h for h in result.holidays}
    assert (by_name["겨울 방학"].start, by_name["겨울 방학"].end) == (date(2026, 12, 21), date(2027, 3, 1))
    assert by_name["결혼기념일"].yearly and by_name["결혼기념일"].start == by_name["결혼기념일"].end
    assert (by_name["시험"].start, by_name["시험"].end) == (date(2026, 12, 15), date(2026, 12, 17))
    assert by_name["하루"].start == by_name["하루"].end == date(2026, 10, 9)


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\r\n"])
def test_ics_import_tolerates_odd_newlines(newline):
    """메모장 등에서 저장되어 줄바꿈이 CRLF 가 아니거나 BOM 이 붙은 파일도 읽는다."""
    from alarmapp.services.ics_import import parse_ics

    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0",
        "BEGIN:VEVENT", "UID:a", "SUMMARY:겨울 방학",
        "DTSTART;VALUE=DATE:20261221", "DTEND;VALUE=DATE:20270302", "END:VEVENT",
        "END:VCALENDAR", "",
    ]
    data = b"\xef\xbb\xbf" + newline.join(lines).encode("utf-8")
    (holiday,) = parse_ics(data).holidays
    assert (holiday.name, holiday.start, holiday.end) == ("겨울 방학", date(2026, 12, 21), date(2027, 3, 1))


def test_ics_import_rejects_garbage(tmp_path):
    from alarmapp.services.ics_import import load_ics_file

    bad = tmp_path / "bad.ics"
    bad.write_text("this is not a calendar", encoding="utf-8")
    with pytest.raises(ValueError):
        load_ics_file(bad)


def test_resource_path_uses_meipass(monkeypatch, tmp_path):
    import sys

    from alarmapp import paths

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert paths.resource_path("sounds", "x.mp3") == Path(tmp_path) / "assets" / "sounds" / "x.mp3"
    monkeypatch.delattr(sys, "_MEIPASS")
    assert paths.resource_path("icon.png") == paths.project_root() / "assets" / "icon.png"


def test_data_dir_override(monkeypatch, tmp_path):
    from alarmapp import paths

    monkeypatch.setenv(paths.DATA_DIR_ENV, str(tmp_path / "custom"))
    assert paths.app_data_dir() == tmp_path / "custom"
    assert (tmp_path / "custom").is_dir()


def test_windows_appdata_location(monkeypatch, tmp_path):
    import sys

    from alarmapp import paths

    monkeypatch.delenv(paths.DATA_DIR_ENV, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert paths.app_data_dir() == tmp_path / "AlarmApp"
