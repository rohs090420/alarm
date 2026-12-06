"""알람이 울릴 때 뜨는 팝업 (항상 맨 위, 전체화면 프로그램 위에도 표시)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.timefmt import format_clock, weekday_name
from ..paths import resource_path
from ..services import winapi
from .theme import C
from .widgets import make_button, make_label


@dataclass(frozen=True)
class RingItem:
    title: str
    detail: str


class PulseIcon(QWidget):
    """알람 아이콘 주위로 퍼지는 원 애니메이션."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(150, 150)
        self._phase = 0.0
        self._pixmap = QPixmap(str(resource_path("icon.png")))
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def _step(self) -> None:
        self._phase = (self._phase + 0.02) % 1.0
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        center = self.rect().center()
        for k in range(2):
            t = (self._phase + k * 0.5) % 1.0
            radius = 40 + 34 * t
            color = QColor(C["accent"])
            color.setAlphaF(0.35 * (1 - t))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2))
        wobble = math.sin(self._phase * math.pi * 8) * 6
        p.translate(center)
        p.rotate(wobble)
        size = 84
        p.drawPixmap(QRectF(-size / 2, -size / 2, size, size).toRect(), self._pixmap)


class RingWindow(QWidget):
    snooze_clicked = Signal()
    dismiss_clicked = Signal()

    def __init__(self, use_24h: bool) -> None:
        super().__init__(
            None,
            Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.use_24h = use_24h
        self._allow_close = False
        self.setWindowTitle("알람")
        self.setObjectName("RingWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(460, 600)

        frame = QFrame(self)
        frame.setObjectName("RingFrame")
        frame.setStyleSheet(
            """
            QFrame#RingFrame {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1d2433, stop:1 #121419);
                border: 1px solid #39435a; border-radius: 24px;
            }
            """
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

        layout = QVBoxLayout(frame)
        layout.setContentsMargins(32, 22, 32, 28)
        layout.setSpacing(6)
        layout.addWidget(PulseIcon(), 0, Qt.AlignmentFlag.AlignHCenter)

        self.clock_label = QLabel()
        self.clock_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_label.setStyleSheet("font-size: 40pt; font-weight: 300; background: transparent;")
        layout.addWidget(self.clock_label)
        self.date_label = make_label("", "dim")
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.date_label)
        layout.addSpacing(10)

        self.items_box = QVBoxLayout()
        self.items_box.setSpacing(8)
        layout.addLayout(self.items_box)

        self.warning_label = make_label("", "warning", wrap=True)
        self.warning_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.warning_label.setStyleSheet(
            f"color: {C['warning']}; background: #2b2416; border: 1px solid #5a4620; border-radius: 10px; padding: 8px;"
        )
        self.warning_label.hide()
        layout.addWidget(self.warning_label)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        self.snooze_btn = make_button("스누즈")
        self.dismiss_btn = make_button("해제", "primary")
        for btn in (self.snooze_btn, self.dismiss_btn):
            btn.setMinimumHeight(56)
            btn.setStyleSheet("font-size: 14pt; border-radius: 16px;")
        self.snooze_btn.clicked.connect(self.snooze_clicked)
        self.dismiss_btn.clicked.connect(self.dismiss_clicked)
        buttons.addWidget(self.snooze_btn, 1)
        buttons.addWidget(self.dismiss_btn, 1)
        layout.addLayout(buttons)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(500)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()
        # 다른 최상위 창에 가려지지 않도록 주기적으로 다시 맨 위로
        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(2000)
        self._topmost_timer.timeout.connect(self._keep_on_top)
        self._update_clock()

    # ----- 내용 -----
    def set_items(self, items: list[RingItem]) -> None:
        while self.items_box.count():
            widget = self.items_box.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        for item in items:
            box = QFrame()
            box.setStyleSheet("QFrame { background: rgba(255,255,255,0.05); border-radius: 12px; }")
            col = QVBoxLayout(box)
            col.setContentsMargins(14, 8, 14, 8)
            col.setSpacing(0)
            title = QLabel(item.title)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setWordWrap(True)
            title.setStyleSheet("font-size: 15pt; font-weight: 700; background: transparent;")
            col.addWidget(title)
            if item.detail:
                detail = make_label(item.detail, "dim")
                detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
                detail.setStyleSheet(f"color: {C['text_dim']}; background: transparent;")
                col.addWidget(detail)
            self.items_box.addWidget(box)

    def set_warning(self, text: str | None) -> None:
        self.warning_label.setText(text or "")
        self.warning_label.setVisible(bool(text))

    def set_snooze(self, text: str, enabled: bool) -> None:
        self.snooze_btn.setText(text)
        self.snooze_btn.setEnabled(enabled)

    def _update_clock(self) -> None:
        now = datetime.now()
        self.clock_label.setText(format_clock(now, self.use_24h))
        self.date_label.setText(f"{now.month}월 {now.day}일 {weekday_name(now.date())}요일")

    # ----- 표시 -----
    def show_ring(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)
        self.show()
        self.raise_()
        self.activateWindow()
        self._keep_on_top()
        winapi.bring_to_front(self)
        winapi.flash(self)
        self._topmost_timer.start()

    def _keep_on_top(self) -> None:
        if self.isVisible():
            winapi.set_topmost(self)
            self.raise_()

    def close_ring(self) -> None:
        self._allow_close = True
        self._topmost_timer.stop()
        self._clock_timer.stop()
        self.close()
        self.deleteLater()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._allow_close:
            event.accept()
        else:
            event.ignore()  # Alt+F4 등으로 실수로 닫히지 않게 (해제/스누즈 버튼 사용)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            return
        super().keyPressEvent(event)
