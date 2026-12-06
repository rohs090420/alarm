"""공용 위젯: 켜기/끄기 스위치, 요일 선택, 시간 선택기 등."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.models import WEEKDAY_NAMES
from ..core.recurrence import EVERYDAY, WEEKDAYS, WEEKEND
from ..paths import resource_path
from .theme import C


def ui_icon(name: str) -> QIcon:
    return QIcon(str(resource_path("ui", name)))


def make_label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    return lbl


def make_button(text: str, variant: str | None = None, tooltip: str | None = None) -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def fill_combo(combo: "QComboBox", values, current: int, text) -> None:
    values = list(values)
    if current not in values:
        values.append(current)
        values.sort(key=lambda v: (v == 0, v))
    for value in values:
        combo.addItem(text(value), value)
    combo.setCurrentIndex(combo.findData(current))


def separator() -> QFrame:
    line = QFrame()
    line.setObjectName("Separator")
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


class ToggleSwitch(QAbstractButton):
    """스마트폰 스타일 켜기/끄기 스위치."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(52, 30)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(52, 30)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = value
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def set_checked_silently(self, checked: bool) -> None:
        """시그널 없이, 애니메이션 없이 상태만 맞춘다 (화면 갱신용)."""
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self._anim.stop()
        self._offset = 1.0 if checked else 0.0
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        rect = QRectF(1, 3, self.width() - 2, self.height() - 6)
        off, on = QColor("#3a404d"), QColor(C["accent"])
        t = self._offset
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        d = rect.height() - 6
        x = rect.left() + 3 + t * (rect.width() - d - 6)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, rect.top() + 3, d, d))


class DaySelector(QWidget):
    """월~일 개별 선택 + 매일/평일/주말 빠른 선택."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(6)
        self._buttons: list[QPushButton] = []
        for index, name in enumerate(WEEKDAY_NAMES):
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.setProperty("dayButton", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if index == 5:
                btn.setStyleSheet(f"QPushButton:!checked:enabled {{ color: {C['saturday']}; }}")
            elif index == 6:
                btn.setStyleSheet(f"QPushButton:!checked:enabled {{ color: {C['sunday']}; }}")
            btn.toggled.connect(self.changed)
            self._buttons.append(btn)
            row.addWidget(btn)
        row.addStretch(1)
        root.addLayout(row)

        quick = QHBoxLayout()
        quick.setSpacing(6)
        for text, days in (("매일", EVERYDAY), ("평일", WEEKDAYS), ("주말", WEEKEND), ("선택 해제", ())):
            btn = make_button(text, "chip")
            btn.clicked.connect(lambda _=False, d=days: self.set_days(list(d)))
            quick.addWidget(btn)
        quick.addStretch(1)
        root.addLayout(quick)

    def days(self) -> list[int]:
        return [i for i, b in enumerate(self._buttons) if b.isChecked()]

    def set_days(self, days: list[int]) -> None:
        wanted = set(days)
        for i, btn in enumerate(self._buttons):
            btn.blockSignals(True)
            btn.setChecked(i in wanted)
            btn.blockSignals(False)
        self.changed.emit()


class _PaddedSpin(QSpinBox):
    def __init__(self, pad: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pad = pad

    def set_pad(self, pad: int) -> None:
        self._pad = pad
        self.setValue(self.value())
        self.lineEdit().setText(self.textFromValue(self.value()))

    def textFromValue(self, value: int) -> str:  # noqa: N802
        return f"{value:0{self._pad}d}" if self._pad else str(value)


class TimePicker(QWidget):
    """큰 글씨의 시:분 선택기. 12시간제면 오전/오후 선택이 함께 보인다."""

    changed = Signal()

    def __init__(self, use_24h: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._use_24h = use_24h
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addStretch(1)

        self._meridiem = QWidget()
        mer = QVBoxLayout(self._meridiem)
        mer.setContentsMargins(0, 0, 8, 0)
        mer.setSpacing(4)
        self._am = QPushButton("오전")
        self._pm = QPushButton("오후")
        group = QButtonGroup(self)
        for btn in (self._am, self._pm):
            btn.setCheckable(True)
            btn.setProperty("segment", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(btn)
            mer.addWidget(btn)
            btn.toggled.connect(lambda _c: self.changed.emit())
        group.setExclusive(True)
        layout.addWidget(self._meridiem)

        self._hour = _PaddedSpin(2 if use_24h else 0)
        self._minute = _PaddedSpin(2)
        for spin, maximum in ((self._hour, 23), (self._minute, 59)):
            spin.setProperty("bigTime", True)
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            spin.setWrapping(True)
            spin.setRange(0, maximum)
            spin.valueChanged.connect(lambda _v: self.changed.emit())
        layout.addLayout(self._spin_column(self._hour))
        colon = QLabel(":")
        colon.setStyleSheet("font-size: 30pt; font-weight: 300; padding-bottom: 6px;")
        layout.addWidget(colon)
        layout.addLayout(self._spin_column(self._minute))
        layout.addStretch(1)
        self._apply_mode()

    def _spin_column(self, spin: QSpinBox) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(0)
        up, down = QToolButton(), QToolButton()
        up.setIcon(ui_icon("chevron-up@2x.png"))
        down.setIcon(ui_icon("chevron-down@2x.png"))
        for btn in (up, down):
            btn.setIconSize(QSize(18, 18))
            btn.setAutoRepeat(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        up.clicked.connect(spin.stepUp)
        down.clicked.connect(spin.stepDown)
        col.addWidget(up, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(spin, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(down, 0, Qt.AlignmentFlag.AlignHCenter)
        return col

    def _apply_mode(self) -> None:
        self._meridiem.setVisible(not self._use_24h)
        if self._use_24h:
            self._hour.setRange(0, 23)
            self._hour.set_pad(2)
        else:
            self._hour.setRange(1, 12)
            self._hour.set_pad(0)

    def set_time(self, hour: int, minute: int) -> None:
        if self._use_24h:
            self._hour.setValue(hour)
        else:
            (self._pm if hour >= 12 else self._am).setChecked(True)
            self._hour.setValue(hour % 12 or 12)
        self._minute.setValue(minute)

    def time(self) -> tuple[int, int]:
        if self._use_24h:
            hour = self._hour.value()
        else:
            hour = self._hour.value() % 12 + (12 if self._pm.isChecked() else 0)
        return hour, self._minute.value()
