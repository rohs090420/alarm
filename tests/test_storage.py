"""JSON 저장소: 저장/복원, 손상 파일 처리, 이전 버전 호환, mp3 복사."""

import json
from datetime import date, datetime

from alarmapp.core.models import (
    HOLIDAY_KIND_PUBLIC,
    Alarm,
    AppSettings,
    CustomHoliday,
    HolidayData,
)
from alarmapp.services.storage import Storage


def test_alarms_round_trip(tmp_path):
    storage = Storage(tmp_path)
    alarm = Alarm(
        hour=6,
        minute=45,
        label="기상",
        repeat_days=[0, 1, 2, 3, 4],
        volume=55,
        fade_in=True,
        fade_in_seconds=20,
        loop_sound=False,
        auto_stop_minutes=5,
        snooze_minutes=10,
        snooze_max=0,
        skip_public_holidays=True,
        skip_custom_holidays=True,
    )
    alarm.snooze_until = datetime(2026, 12, 7, 6, 55)
    alarm.snooze_count = 2
    dated = Alarm(hour=9, date=date(2026, 12, 25), enabled=False)
    storage.save_alarms([alarm, dated])

    loaded = Storage(tmp_path).load_alarms()
    assert [a.to_dict() for a in loaded] == [alarm.to_dict(), dated.to_dict()]
    assert loaded[0].skip_public_holidays and loaded[0].skip_custom_holidays
    assert loaded[0].snooze_until == datetime(2026, 12, 7, 6, 55)
    assert loaded[1].date == date(2026, 12, 25)


def test_file_is_written_as_utf8_json_with_version(tmp_path):
    storage = Storage(tmp_path)
    storage.save_alarms([Alarm(label="한글 라벨")])
    raw = json.loads((tmp_path / "alarms.json").read_text(encoding="utf-8"))
    assert raw["version"] == 2
    assert raw["alarms"][0]["label"] == "한글 라벨"
    assert not list(tmp_path.glob("*.tmp"))


def test_missing_files_give_empty_state(tmp_path):
    storage = Storage(tmp_path)
    assert storage.load_alarms() == []
    assert storage.load_settings() == AppSettings()
    assert storage.load_holidays().holidays == []
    assert storage.warnings == []


def test_corrupt_alarms_file_is_backed_up_and_starts_empty(tmp_path):
    path = tmp_path / "alarms.json"
    path.write_text('{"alarms": [ {"hour": 7, ', encoding="utf-8")
    storage = Storage(tmp_path)
    assert storage.load_alarms() == []
    backups = list(tmp_path.glob("alarms.corrupt-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == '{"alarms": [ {"hour": 7, '
    assert storage.warnings and "손상" in storage.warnings[0]
    # 다음 저장은 정상 파일로 덮어씀
    storage.save_alarms([Alarm()])
    assert len(Storage(tmp_path).load_alarms()) == 1


def test_binary_garbage_and_wrong_structure_are_handled(tmp_path):
    (tmp_path / "alarms.json").write_bytes(b"\xff\xfe\x00garbage")
    (tmp_path / "settings.json").write_text("[1, 2, 3]", encoding="utf-8")
    (tmp_path / "holidays_custom.json").write_text('"text"', encoding="utf-8")
    storage = Storage(tmp_path)
    assert storage.load_alarms() == []
    assert storage.load_settings() == AppSettings()
    assert storage.load_holidays().holidays == []
    assert len(storage.warnings) == 3
    assert len(list(tmp_path.glob("*.corrupt-*.json"))) == 3


def test_invalid_alarm_entries_are_skipped_not_fatal(tmp_path):
    data = {"version": 2, "alarms": [{"hour": 8, "minute": 15}, "nonsense", 42]}
    (tmp_path / "alarms.json").write_text(json.dumps(data), encoding="utf-8")
    alarms = Storage(tmp_path).load_alarms()
    assert len(alarms) == 1
    assert (alarms[0].hour, alarms[0].minute) == (8, 15)


def test_legacy_alarm_without_holiday_fields_defaults_to_false(tmp_path):
    legacy = {
        "version": 1,
        "alarms": [
            {
                "id": "abc",
                "hour": 7,
                "minute": 30,
                "label": "예전 알람",
                "enabled": True,
                "repeat_days": [0, 1, 2, 3, 4],
                "volume": 70,
            }
        ],
    }
    (tmp_path / "alarms.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    alarm = Storage(tmp_path).load_alarms()[0]
    assert alarm.skip_public_holidays is False
    assert alarm.skip_custom_holidays is False
    assert alarm.label == "예전 알람"
    assert alarm.snooze_enabled is True  # 없는 값은 기본값


def test_legacy_plain_list_format(tmp_path):
    (tmp_path / "alarms.json").write_text('[{"hour": 5, "minute": 0}]', encoding="utf-8")
    assert Storage(tmp_path).load_alarms()[0].hour == 5


def test_out_of_range_values_are_clamped():
    alarm = Alarm.from_dict({"hour": 30, "minute": -5, "volume": 500, "repeat_days": [0, 7, 3]})
    assert (alarm.hour, alarm.minute, alarm.volume) == (23, 0, 100)
    assert alarm.repeat_days == [0, 3]


def test_settings_round_trip(tmp_path):
    storage = Storage(tmp_path)
    settings = AppSettings(use_24h=True, default_volume=40, close_to_tray=False, missed_grace_minutes=3)
    storage.save_settings(settings)
    assert Storage(tmp_path).load_settings() == settings


def test_custom_holidays_saved_in_separate_file(tmp_path):
    storage = Storage(tmp_path)
    data = HolidayData(
        [
            CustomHoliday("방학", date(2026, 12, 20), date(2027, 2, 28)),
            CustomHoliday("임시공휴일", date(2026, 10, 2), date(2026, 10, 2), kind=HOLIDAY_KIND_PUBLIC),
            CustomHoliday("생일", date(2026, 5, 1), date(2026, 5, 1), yearly=True),
        ],
        {date(2026, 5, 5)},
    )
    storage.save_holidays(data)
    assert (tmp_path / "holidays_custom.json").exists()
    assert not (tmp_path / "alarms.json").exists()
    loaded = Storage(tmp_path).load_holidays()
    assert [h.to_dict() for h in loaded.holidays] == [h.to_dict() for h in data.holidays]
    assert loaded.ignored_public == {date(2026, 5, 5)}


def test_import_sound_copies_file_so_original_can_be_deleted(tmp_path):
    storage = Storage(tmp_path / "data")
    original = tmp_path / "내 알람음.mp3"
    original.write_bytes(b"ID3fake-mp3-data")
    stored, display = storage.import_sound(original)
    original.unlink()
    alarm = Alarm(sound_file=stored, sound_name=display)
    path = storage.sound_path(alarm)
    assert path.is_file() and path.read_bytes() == b"ID3fake-mp3-data"
    assert path.parent == storage.sounds_dir
    assert display == "내 알람음.mp3"
    assert not storage.sound_missing(alarm)


def test_import_same_sound_twice_is_deduplicated(tmp_path):
    storage = Storage(tmp_path / "data")
    src = tmp_path / "a.mp3"
    src.write_bytes(b"same")
    assert storage.import_sound(src)[0] == storage.import_sound(src)[0]
    assert len(list(storage.sounds_dir.iterdir())) == 1


def test_cleanup_removes_unused_sounds(tmp_path):
    storage = Storage(tmp_path / "data")
    a, b = tmp_path / "a.mp3", tmp_path / "b.mp3"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    keep, _ = storage.import_sound(a)
    storage.import_sound(b)
    assert storage.cleanup_sounds([Alarm(sound_file=keep)]) == 1
    assert [p.name for p in storage.sounds_dir.iterdir()] == [keep]


def test_sound_path_cannot_escape_sounds_dir(tmp_path):
    storage = Storage(tmp_path)
    alarm = Alarm(sound_file="../../etc/passwd")
    assert storage.sound_path(alarm).parent == storage.sounds_dir


def test_last_alive_state(tmp_path):
    storage = Storage(tmp_path)
    assert storage.load_last_alive() is None
    storage.save_last_alive(datetime(2026, 12, 7, 6, 30, 15))
    assert storage.load_last_alive() == datetime(2026, 12, 7, 6, 30, 15)
    (tmp_path / "state.json").write_text("{broken", encoding="utf-8")
    assert storage.load_last_alive() is None


def test_duplicate_alarm_gets_new_id_and_clean_state():
    alarm = Alarm(label="기상", repeat_days=[0], skip_public_holidays=True)
    alarm.snooze_count = 2
    alarm.snooze_until = datetime(2026, 1, 1)
    clone = alarm.duplicate()
    assert clone.id != alarm.id
    assert clone.label == "기상 (복사본)"
    assert clone.repeat_days == [0] and clone.skip_public_holidays
    assert clone.snooze_count == 0 and clone.snooze_until is None
