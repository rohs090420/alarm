"""다크 테마 (팔레트 + 스타일시트)."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from ..paths import resource_path

C = {
    "bg": "#121419",
    "surface": "#1a1d24",
    "card": "#20242d",
    "card_hover": "#262b35",
    "card_off": "#191c22",
    "input": "#1b1e26",
    "border": "#2c313c",
    "button": "#2a2f3a",
    "button_hover": "#343a47",
    "text": "#eceef3",
    "text_dim": "#9ba3b4",
    "text_faint": "#646c7c",
    "accent": "#5b8def",
    "accent_hover": "#77a0f5",
    "accent_press": "#4a78d6",
    "danger": "#ef5b5b",
    "warning": "#f2b84b",
    "success": "#3ecf8e",
    "public": "#ff5d5d",  # 공휴일
    "personal": "#3ecfb2",  # 내 휴일
    "sunday": "#ff6b6b",
    "saturday": "#6ea8ff",
}

FONT_FAMILIES = ["Malgun Gothic", "맑은 고딕", "Segoe UI", "Noto Sans CJK KR", "Noto Sans KR", "Apple SD Gothic Neo"]


def _img(name: str) -> str:
    return resource_path("ui", name).as_posix()


def stylesheet() -> str:
    c = C
    families = ", ".join(f'"{f}"' for f in FONT_FAMILIES)
    return f"""
* {{ font-family: {families}; }}
QWidget {{ background-color: {c['bg']}; color: {c['text']}; font-size: 10pt; }}
QDialog, QMainWindow {{ background-color: {c['bg']}; }}
QLabel {{ background: transparent; }}
QLabel[role="dim"] {{ color: {c['text_dim']}; }}
QLabel[role="faint"] {{ color: {c['text_faint']}; }}
QLabel[role="title"] {{ font-size: 16pt; font-weight: 700; }}
QLabel[role="section"] {{ color: {c['text_dim']}; font-size: 9pt; font-weight: 700; padding-top: 6px; }}
QLabel[role="hint"] {{ color: {c['text_faint']}; font-size: 9pt; }}
QLabel[role="warning"] {{ color: {c['warning']}; }}
QLabel[role="next"] {{ color: {c['accent_hover']}; font-size: 12pt; font-weight: 700; }}

QFrame#Card {{ background-color: {c['card']}; border: 1px solid {c['border']}; border-radius: 16px; }}
QFrame#Card[enabledAlarm="false"] {{ background-color: {c['card_off']}; }}
QFrame#Card:hover {{ border-color: #3a4150; }}
QFrame#Panel {{ background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 14px; }}
QFrame#Banner {{ background-color: #2b2416; border: 1px solid #5a4620; border-radius: 12px; }}
QFrame#Separator {{ background-color: {c['border']}; max-height: 1px; min-height: 1px; border: none; }}

QPushButton {{
    background-color: {c['button']}; color: {c['text']}; border: none; border-radius: 10px;
    padding: 8px 16px; font-weight: 600;
}}
QPushButton:hover {{ background-color: {c['button_hover']}; }}
QPushButton:pressed {{ background-color: #252a33; }}
QPushButton:disabled {{ color: {c['text_faint']}; background-color: #1d2027; }}
QPushButton[variant="primary"] {{ background-color: {c['accent']}; color: white; }}
QPushButton[variant="primary"]:hover {{ background-color: {c['accent_hover']}; }}
QPushButton[variant="primary"]:pressed {{ background-color: {c['accent_press']}; }}
QPushButton[variant="danger"] {{ background-color: transparent; color: {c['danger']}; }}
QPushButton[variant="danger"]:hover {{ background-color: #3a2226; }}
QPushButton[variant="ghost"] {{ background-color: transparent; color: {c['text_dim']}; padding: 6px 10px; }}
QPushButton[variant="ghost"]:hover {{ background-color: {c['button']}; color: {c['text']}; }}
QPushButton[variant="chip"] {{ background-color: {c['button']}; color: {c['text_dim']}; padding: 5px 12px; border-radius: 13px; font-size: 9pt; }}
QPushButton[variant="chip"]:hover {{ color: {c['text']}; }}
QPushButton#Fab {{
    background-color: {c['accent']}; color: white; border-radius: 28px; font-size: 24pt; font-weight: 400;
    padding: 0px 0px 4px 0px;
}}
QPushButton#Fab:hover {{ background-color: {c['accent_hover']}; }}
QPushButton[dayButton="true"] {{
    background-color: {c['button']}; color: {c['text_dim']}; border-radius: 19px; padding: 0px;
    min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px;
}}
QPushButton[dayButton="true"]:checked {{ background-color: {c['accent']}; color: white; }}
QPushButton[dayButton="true"]:disabled {{ background-color: #1d2027; color: {c['text_faint']}; }}
QPushButton[segment="true"] {{ background-color: transparent; color: {c['text_faint']}; padding: 4px 10px; font-size: 12pt; }}
QPushButton[segment="true"]:checked {{ color: {c['text']}; background-color: {c['button']}; }}
QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 4px; color: {c['text_dim']}; }}
QToolButton:hover {{ background-color: {c['button']}; color: {c['text']}; }}
QToolButton::menu-indicator {{ image: none; width: 0px; }}

QLineEdit, QSpinBox, QComboBox, QDateEdit, QTimeEdit {{
    background-color: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px;
    padding: 6px 10px; selection-background-color: {c['accent']}; min-height: 20px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus {{ border-color: {c['accent']}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QDateEdit:disabled {{ color: {c['text_faint']}; }}
QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url("{_img('chevron-down.png')}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px;
    selection-background-color: {c['accent']}; outline: none; padding: 4px;
}}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 18px; background: transparent; }}
QSpinBox::up-arrow {{ image: url("{_img('chevron-up.png')}"); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url("{_img('chevron-down.png')}"); width: 10px; height: 10px; }}
QSpinBox[bigTime="true"] {{
    font-size: 34pt; font-weight: 300; padding: 0px 4px; border: none; background: transparent;
    min-width: 76px; max-width: 86px;
}}
QSpinBox[bigTime="true"]:focus {{ background-color: {c['input']}; }}

QCheckBox, QRadioButton {{ spacing: 9px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: 2px solid #4b5262; background: transparent; }}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: 10px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {c['accent']}; }}
QCheckBox::indicator:checked {{ background-color: {c['accent']}; border-color: {c['accent']}; image: url("{_img('check.png')}"); }}
QRadioButton::indicator:checked {{
    border-color: {c['accent']};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                stop:0 {c['accent']}, stop:0.45 {c['accent']}, stop:0.55 transparent, stop:1 transparent);
}}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c['text_faint']}; }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: #2f3440; }}
QCheckBox::indicator:checked:disabled {{ background-color: #3a4150; border-color: #3a4150; }}

QSlider::groove:horizontal {{ height: 6px; background: {c['border']}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; width: 18px; height: 18px; margin: -6px 0; border-radius: 9px; }}
QSlider::handle:horizontal:disabled {{ background: {c['text_faint']}; }}
QSlider::sub-page:horizontal:disabled {{ background: #3a4150; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {c['border']}; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent; color: {c['text_dim']}; padding: 10px 20px; border: none;
    border-bottom: 2px solid transparent; font-size: 11pt; font-weight: 700;
}}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom: 2px solid {c['accent']}; }}
QTabBar::tab:hover {{ color: {c['text']}; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #353b48; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #434a59; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; width: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar:horizontal {{ height: 0px; }}

QListWidget {{
    background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 4px; outline: none;
}}
QListWidget::item {{ padding: 7px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background-color: #2b3242; color: {c['text']}; }}
QListWidget::item:hover {{ background-color: #232833; }}
QListWidget::indicator {{ width: 16px; height: 16px; border: 2px solid #4b5262; border-radius: 5px; }}
QListWidget::indicator:checked {{ background-color: {c['accent']}; border-color: {c['accent']}; image: url("{_img('check.png')}"); }}

QMenu {{ background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 8px 26px 8px 14px; border-radius: 6px; background: transparent; }}
QMenu::item:selected {{ background-color: #2b3242; }}
QMenu::item:disabled {{ color: {c['text_faint']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 8px; }}

QToolTip {{ background-color: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 6px 8px; border-radius: 6px; }}
QMessageBox {{ background-color: {c['bg']}; }}
QMessageBox QLabel {{ min-width: 260px; }}

QCalendarWidget QWidget {{ alternate-background-color: {c['surface']}; }}
QCalendarWidget QAbstractItemView {{ background-color: {c['surface']}; selection-background-color: {c['accent']}; selection-color: white; }}
QCalendarWidget QToolButton {{ color: {c['text']}; font-weight: 600; padding: 4px 8px; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background-color: {c['surface']}; }}
QCalendarWidget QToolButton#qt_calendar_prevmonth {{ qproperty-icon: url("{_img('chevron-left.png')}"); }}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{ qproperty-icon: url("{_img('chevron-right.png')}"); }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: C["bg"],
        QPalette.ColorRole.WindowText: C["text"],
        QPalette.ColorRole.Base: C["input"],
        QPalette.ColorRole.AlternateBase: C["surface"],
        QPalette.ColorRole.Text: C["text"],
        QPalette.ColorRole.Button: C["button"],
        QPalette.ColorRole.ButtonText: C["text"],
        QPalette.ColorRole.Highlight: C["accent"],
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: C["surface"],
        QPalette.ColorRole.ToolTipText: C["text"],
        QPalette.ColorRole.PlaceholderText: C["text_faint"],
        QPalette.ColorRole.Link: C["accent_hover"],
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(C["text_faint"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(C["text_faint"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(C["text_faint"]))
    app.setPalette(palette)
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSize(10)
    if sys.platform == "win32":
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    app.setFont(font)
    app.setStyleSheet(stylesheet())


def repolish(widget) -> None:
    """동적 속성을 바꾼 뒤 스타일을 다시 적용."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
