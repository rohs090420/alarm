"""메인 창: 다음 알람까지 남은 시간, 알람 카드 목록, 캘린더 탭, 알람 추가(+) 버튼."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..controller import AlarmController
from ..core.scheduler import KIND_SNOOZE, FireEvent
from ..core.timefmt import format_remaining, format_time, format_when
from ..services import winapi
from ..services.audio import AudioEngine
from .alarm_card import AlarmCard, alarm_status
from .alarm_editor import AlarmEditor
from .calendar_view import CalendarTab
from .settings_dialog import SettingsDialog
from .widgets import make_button, make_label


class MainWindow(QMainWindow):
    quit_requested = Signal()
    hidden_to_tray = Signal()

    def __init__(self, controller: AlarmController, audio: AudioEngine, tray_available: bool) -> None:
        super().__init__()
        self.controller = controller
        self.audio = audio
        self.tray_available = tray_available
        self.allow_close = False
        self._tray_hint_shown = False
        self.cards: dict[str, AlarmCard] = {}

        self.setWindowTitle("알람")
        self.resize(560, 780)
        self.setMinimumSize(480, 600)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ----- 머리글: 다음 알람 -----
        header = QWidget()
        head = QVBoxLayout(header)
        head.setContentsMargins(24, 18, 16, 6)
        head.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(make_label("알람", "title"))
        top.addStretch(1)
        self.test_btn = make_button("테스트 알람", "ghost", "개발용: 1분 뒤에 울리는 알람을 만듭니다")
        self.test_btn.clicked.connect(self._create_test_alarm)
        top.addWidget(self.test_btn)
        settings_btn = QToolButton()
        settings_btn.setText("⚙")
        settings_btn.setToolTip("설정")
        settings_btn.setStyleSheet("font-size: 16pt; padding: 2px 8px;")
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.clicked.connect(self.open_settings)
        top.addWidget(settings_btn)
        head.addLayout(top)
        self.next_label = make_label("", "next")
        self.next_detail = make_label("", "dim")
        head.addWidget(self.next_label)
        head.addWidget(self.next_detail)
        root.addWidget(header)

        # ----- 탭 -----
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        self.alarm_page = QWidget()
        page = QVBoxLayout(self.alarm_page)
        page.setContentsMargins(16, 10, 16, 0)
        page.setSpacing(10)

        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        banner_row = QHBoxLayout(self.banner)
        banner_row.setContentsMargins(14, 10, 10, 10)
        self.banner_label = make_label("", "warning", wrap=True)
        banner_row.addWidget(self.banner_label, 1)
        banner_ok = make_button("확인", "ghost")
        banner_ok.clicked.connect(self._clear_missed)
        banner_row.addWidget(banner_ok)
        self.banner.hide()
        page.addWidget(self.banner)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 4, 90)  # 아래쪽은 + 버튼 자리
        self.list_layout.setSpacing(10)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_host)
        page.addWidget(self.scroll, 1)

        self.empty_label = make_label(
            "등록된 알람이 없습니다.\n오른쪽 아래 + 버튼을 눌러 알람을 추가하세요.", "dim", wrap=True
        )
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setStyleSheet("font-size: 11pt; padding: 60px 20px;")
        page.addWidget(self.empty_label)

        self.tabs.addTab(self.alarm_page, "알람")
        self.calendar_tab = CalendarTab(controller)
        self.tabs.addTab(self.calendar_tab, "캘린더")

        # ----- 알람 추가(+) 버튼: 우측 하단에 떠 있음 -----
        self.fab = QPushButton("+", self.alarm_page)
        self.fab.setObjectName("Fab")
        self.fab.setFixedSize(56, 56)
        self.fab.setToolTip("알람 추가")
        self.fab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fab.clicked.connect(lambda: self.open_editor(None))
        self.alarm_page.installEventFilter(self)

        # ----- 연결 -----
        controller.alarms_changed.connect(self.rebuild)
        controller.settings_changed.connect(self.rebuild)
        controller.date_changed.connect(self.refresh)
        controller.missed.connect(self.show_missed)
        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self.refresh)
        self._ticker.start()
        self.rebuild()

    # ------------------------------------------------------------------
    # 목록 / 머리글
    # ------------------------------------------------------------------
    def rebuild(self) -> None:
        alarms = self.controller.sorted_alarms()
        wanted = [a.id for a in alarms]
        for alarm_id in list(self.cards):
            if alarm_id not in wanted:
                card = self.cards.pop(alarm_id)
                card.setParent(None)
                card.deleteLater()
        for index, alarm in enumerate(alarms):
            card = self.cards.get(alarm.id)
            if card is None:
                card = AlarmCard(alarm)
                card.toggled.connect(self.controller.set_enabled)
                card.edit_requested.connect(self.open_editor)
                card.duplicate_requested.connect(self.controller.duplicate_alarm)
                card.delete_requested.connect(self.confirm_delete)
                self.cards[alarm.id] = card
            self.list_layout.insertWidget(index, card)
        has_alarms = bool(alarms)
        self.scroll.setVisible(has_alarms)
        self.empty_label.setVisible(not has_alarms)
        self.test_btn.setVisible(self.controller.settings.show_test_button)
        self.refresh()

    def refresh(self) -> None:
        now = self.controller.clock()
        use_24h = self.controller.settings.use_24h
        for alarm in self.controller.alarms:
            card = self.cards.get(alarm.id)
            if card is not None:
                card.update_view(alarm, alarm_status(self.controller, alarm, now), use_24h)
        upcoming = self.controller.next_alarm(now)
        if upcoming is None:
            self.next_label.setText("예정된 알람이 없습니다")
            self.next_detail.setText("알람을 추가하거나 켜 주세요")
        else:
            alarm, when, kind = upcoming
            self.next_label.setText(f"{format_remaining(when - now)}에 알람이 울립니다")
            what = "스누즈" if kind == KIND_SNOOZE else alarm.display_label()
            self.next_detail.setText(f"{format_when(when, now, use_24h)} · {what}")

    def next_alarm_text(self) -> str:
        now = self.controller.clock()
        upcoming = self.controller.next_alarm(now)
        if upcoming is None:
            return "다음 알람 없음"
        alarm, when, _ = upcoming
        return f"다음 알람: {format_remaining(when - now)} ({format_when(when, now, self.controller.settings.use_24h)})"

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.alarm_page and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.fab.move(self.alarm_page.width() - self.fab.width() - 26, self.alarm_page.height() - self.fab.height() - 22)
            self.fab.raise_()
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    # 동작
    # ------------------------------------------------------------------
    def open_editor(self, alarm_id: str | None) -> None:
        alarm = self.controller.alarm_by_id(alarm_id) if alarm_id else None
        if alarm_id and alarm is None:
            return
        dialog = AlarmEditor(self.controller, self.audio, alarm, self)
        dialog.exec()

    def confirm_delete(self, alarm_id: str) -> None:
        alarm = self.controller.alarm_by_id(alarm_id)
        if alarm is None:
            return
        answer = QMessageBox.question(self, "알람 삭제", f"'{alarm.display_label()}' 알람을 삭제할까요?")
        if answer == QMessageBox.StandardButton.Yes:
            self.controller.delete_alarm(alarm_id)

    def open_settings(self) -> None:
        SettingsDialog(self.controller, self).exec()

    def _create_test_alarm(self) -> None:
        alarm = self.controller.create_test_alarm()
        self.tabs.setCurrentIndex(0)
        self.next_detail.setText(
            f"테스트 알람이 {alarm.hour:02d}:{alarm.minute:02d}:{alarm.second:02d} 에 울립니다 (1분 뒤)"
        )

    def show_missed(self, events: list[FireEvent]) -> None:
        use_24h = self.controller.settings.use_24h
        parts = []
        for event in self.controller.missed_events[-5:]:
            alarm = self.controller.alarm_by_id(event.alarm_id)
            name = alarm.display_label() if alarm else "삭제된 알람"
            when = event.scheduled
            parts.append(f"{when.month}/{when.day} {format_time(when.hour, when.minute, use_24h)} {name}")
        count = len(self.controller.missed_events)
        self.banner_label.setText(f"놓친 알람 {count}개 (절전 모드 또는 프로그램 종료 중): " + ", ".join(parts))
        self.banner.setVisible(count > 0)

    def _clear_missed(self) -> None:
        self.controller.clear_missed()
        self.banner.hide()

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        winapi.bring_to_front(self)

    # ------------------------------------------------------------------
    # 창 닫기 / 최소화 → 트레이
    # ------------------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        if self.allow_close:
            event.accept()
            return
        event.ignore()
        if self.controller.settings.close_to_tray and self.tray_available:
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.hidden_to_tray.emit()
        else:
            self.quit_requested.emit()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.controller.settings.minimize_to_tray
            and self.tray_available
        ):
            QTimer.singleShot(0, self.hide)
