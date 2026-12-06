"""애플리케이션 조립: 단일 인스턴스, 트레이, 스케줄러, 알람 팝업, 절전 복귀 감지."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import APP_NAME, __version__
from .paths import DATA_DIR_ENV, app_data_dir, resource_path

log = logging.getLogger("alarmapp")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, add_help=True)
    parser.add_argument("--minimized", action="store_true", help="창 없이 트레이로 시작")
    parser.add_argument("--data-dir", help="데이터 폴더 지정 (기본: %%APPDATA%%/AlarmApp)")
    parser.add_argument(
        "--selftest",
        nargs="?",
        const="",
        default=None,
        metavar="REPORT.json",
        help="리소스/공휴일/오디오 점검 후 결과를 JSON 으로 저장하고 종료",
    )
    args, _unknown = parser.parse_known_args(argv)
    return args


def setup_logging(log_dir: Path) -> None:
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "alarmapp.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(fmt)
        root.addHandler(handler)
    except OSError:
        pass
    if sys.stderr is not None:  # --windowed exe 에서는 None
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)

    def excepthook(exc_type, exc, tb) -> None:
        log.error("처리되지 않은 예외:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = excepthook  # Qt 슬롯 안의 예외로 프로그램이 죽지 않게 기록만


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    if args.data_dir:
        os.environ[DATA_DIR_ENV] = args.data_dir
    if args.selftest is not None:
        from .selftest import run_selftest

        return run_selftest(args.selftest or None)

    data_dir = app_data_dir()
    setup_logging(data_dir / "logs")
    log.info("%s %s 시작 (데이터: %s)", APP_NAME, __version__, data_dir)

    from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QLocale, QObject, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .controller import AlarmController
    from .services import winapi
    from .services.audio import AudioEngine
    from .services.single_instance import SingleInstance
    from .services.storage import Storage
    from .ui import theme
    from .ui.main_window import MainWindow
    from .ui.ring_controller import RingController
    from .ui.tray import TrayIcon

    class PowerEventFilter(QAbstractNativeEventFilter):
        """WM_POWERBROADCAST(절전 복귀)를 받으면 즉시 알람을 다시 확인."""

        def __init__(self, on_resume) -> None:
            super().__init__()
            self.on_resume = on_resume

        def nativeEventFilter(self, event_type, message):  # noqa: N802
            if winapi.power_event(event_type, message) == "resume":
                QTimer.singleShot(0, self.on_resume)
            return False, 0

    class DarkTitleBarFilter(QObject):
        def eventFilter(self, obj, event):  # noqa: N802
            if event.type() == QEvent.Type.Show and getattr(obj, "isWindow", lambda: False)():
                winapi.set_dark_title_bar(obj)
            return False

    winapi.set_app_user_model_id(f"{APP_NAME}.Alarm")
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    QLocale.setDefault(QLocale(QLocale.Language.Korean, QLocale.Country.SouthKorea))
    icon = QIcon()
    for name in ("icon.ico", "icon.png"):
        path = resource_path(name)
        if path.is_file():
            icon.addFile(str(path))
    app.setWindowIcon(icon)
    theme.apply(app)
    dark_filter = DarkTitleBarFilter(app)
    if winapi.IS_WINDOWS:
        app.installEventFilter(dark_filter)

    single = SingleInstance(data_dir)
    if not single.acquire():
        log.info("이미 실행 중 → 기존 창을 앞으로")
        return 0

    storage = Storage(data_dir)
    audio = AudioEngine(resource_path("sounds", "default_alarm.mp3"), resource_path("sounds", "fallback_beep.wav"))
    controller = AlarmController(storage)
    tray = TrayIcon(icon) if TrayIcon.available() else None
    window = MainWindow(controller, audio, tray is not None)
    notify = tray.notify if tray is not None else None
    ring = RingController(controller, audio, notify)

    def quit_app(confirm: bool = True) -> None:
        if confirm and any(a.enabled for a in controller.alarms):
            parent = window if window.isVisible() else None
            answer = QMessageBox.question(
                parent,
                "완전 종료",
                "알람 프로그램을 완전히 종료할까요?\n종료하면 예약된 알람이 울리지 않습니다.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        window.allow_close = True
        app.quit()

    def on_missed(events) -> None:
        if tray is not None:
            tray.notify("놓친 알람", f"절전 모드 또는 종료 중에 알람 {len(events)}개를 놓쳤습니다.")

    def update_tray() -> None:
        if tray is not None:
            tray.set_next_alarm(window.next_alarm_text())

    def shutdown() -> None:
        log.info("종료")
        if ring.active:
            ring.dismiss()
        audio.shutdown()
        controller.shutdown()
        single.release()

    controller.ring.connect(ring.start)
    controller.missed.connect(on_missed)
    single.activated.connect(window.bring_to_front)
    window.quit_requested.connect(lambda: quit_app(confirm=False))
    window.hidden_to_tray.connect(
        lambda: notify and notify("알람", "창을 닫아도 트레이에서 계속 실행됩니다. 완전히 끄려면 트레이 아이콘 우클릭 → 완전 종료")
    )
    if tray is not None:
        tray.open_requested.connect(window.bring_to_front)
        tray.quit_requested.connect(quit_app)
        tray_timer = QTimer(app)
        tray_timer.setInterval(15_000)
        tray_timer.timeout.connect(update_tray)
        tray_timer.start()
        controller.alarms_changed.connect(update_tray)
    app.aboutToQuit.connect(shutdown)

    power_filter = PowerEventFilter(controller.on_system_resume)
    app.installNativeEventFilter(power_filter)
    window.winId()  # 숨긴 상태로 시작해도 창 핸들이 있어야 WM_POWERBROADCAST 를 받음

    start_hidden = args.minimized and tray is not None
    if tray is not None:
        tray.show()
    if not start_hidden:
        window.show()
    controller.start()
    update_tray()

    if storage.warnings:
        message = "\n\n".join(storage.warnings)
        if start_hidden and tray is not None:
            tray.notify("데이터 복구", message)
        else:
            QTimer.singleShot(300, lambda: QMessageBox.warning(window, "데이터 복구", message))
    holiday_error = getattr(controller.calendar.provider, "last_error", None)
    if holiday_error:
        log.error("공휴일 데이터 오류: %s", holiday_error)

    # 참조 유지 (가비지 컬렉션 방지)
    app._alarm_refs = (single, storage, audio, controller, tray, window, ring, power_filter, dark_filter)  # type: ignore[attr-defined]
    return app.exec()
