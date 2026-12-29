"""Qt styling and small reusable widget helpers."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy

APP_QSS = """
QWidget {
    font-family: "Segoe UI", "Segoe UI Variable", Arial, sans-serif;
    font-size: 13px;
    color: #1E293B;
}
QMainWindow, QDialog { background: #F4F6FB; }

/* Sidebar */
QFrame#sidebar { background: #0B1B33; border: none; }
QLabel#brandTitle { color: #FFFFFF; font-size: 16px; font-weight: 700; }
QLabel#brandSub { color: #93A9C9; font-size: 10px; font-weight: 600; letter-spacing: .6px; }
QLabel#sideSection { color: #7E90AC; font-size: 10px; font-weight: 800; letter-spacing: 1.2px; padding: 12px 12px 4px; }
QFrame#sideDivider { background: #1E3556; max-height: 1px; }
QLabel#userChipName { color: #F8FAFC; font-weight: 600; font-size: 12px; }
QLabel#userChipRole { color: #8FA1BC; font-size: 10.5px; }
QLabel#adminBadge {
    background: #C99036; color: #2B1A04; font-size: 10px; font-weight: 800;
    padding: 3px 8px; border-radius: 7px;
}
QPushButton[side="true"] {
    background: transparent; color: #B9C6D8; border: none; border-radius: 9px;
    text-align: left; padding: 8px 12px; font-size: 13px;
}
QPushButton[side="true"]:hover { background: #1B3152; color: #FFFFFF; }
QPushButton[side="true"][selected="true"] { background: #1D4ED8; color: #FFFFFF; font-weight: 600; }
QPushButton[sideAction="true"] {
    background: #152B49; color: #DCE4F0; border: none; border-radius: 9px;
    padding: 9px 12px; text-align: left; font-size: 12px; font-weight: 600;
}
QPushButton[sideAction="true"]:hover { background: #203B60; }
QPushButton[sideAction="true"][selected="true"] { background: #1D4ED8; color: #FFFFFF; }
QPushButton[sideAdd="true"] {
    background: transparent; color: #F5D78E; border: none; font-size: 16px; font-weight: 700;
    max-width: 26px; max-height: 26px;
}

/* Main area */
QFrame#header { background: #FFFFFF; border-bottom: 1px solid #E2E8F0; }
QLabel#headerTitle { font-size: 17px; font-weight: 700; color: #0F172A; }
QLabel#headerSub { font-size: 11px; color: #64748B; }
QLabel#pill {
    background: #EEF2FF; color: #4338CA; border-radius: 9px; padding: 3px 9px; font-size: 11px; font-weight: 600;
}
QLabel#emptyHint { color: #94A3B8; font-size: 13px; }
QScrollArea#chatScroll { background: #F8FAFC; border: none; }
QWidget#chatContainer { background: transparent; }

/* Message bubbles */
QFrame#bubbleMine { background: #4F46E5; border-radius: 12px; border: none; }
QFrame#bubbleOther { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; }
QFrame#bubbleAnnounce { background: #FFFBEB; border: 1px solid #FCD34D; border-radius: 12px; }
QLabel#bubbleSender { font-size: 11px; font-weight: 700; color: #475569; }
QLabel#bubbleSenderMine { font-size: 11px; font-weight: 700; color: #C7D2FE; }
QLabel#bubbleTime { font-size: 10px; color: #94A3B8; }
QLabel#bubbleTimeMine { font-size: 10px; color: #C7D2FE; }
QLabel#bubbleText { font-size: 13px; color: #1E293B; }
QLabel#bubbleTextMine { font-size: 13px; color: #FFFFFF; }
QLabel#pinFlag { color: #B45309; font-size: 10px; font-weight: 700; }

/* Composer */
QFrame#composer { background: #FFFFFF; border-top: 1px solid #E2E8F0; }
QTextEdit#messageInput {
    background: #F4F6FB; border: 1px solid #CBD5E1; border-radius: 10px;
    padding: 9px 11px; selection-background-color: #BFDBFE;
}
QTextEdit#messageInput:focus { border: 1px solid #1D4ED8; background: #FFFFFF; }

/* Buttons */
QPushButton {
    background: #FFFFFF; color: #334155; border: 1px solid #CBD5E1;
    border-radius: 9px; padding: 8px 14px;
}
QPushButton:hover { background: #F8FAFC; border-color: #94A3B8; }
QPushButton:disabled { background: #E2E8F0; color: #94A3B8; border-color: #E2E8F0; }
QPushButton[accent="true"] { background: #1D4ED8; color: #FFFFFF; border: 1px solid #1D4ED8; font-weight: 600; }
QPushButton[accent="true"]:hover { background: #1E3A8A; }
QPushButton[danger="true"] { background: #FEF2F2; color: #B91C1C; border: 1px solid #FECACA; }
QPushButton[danger="true"]:hover { background: #FEE2E2; }
QPushButton[flat="true"] { background: transparent; border: none; color: #1D4ED8; }
QPushButton[flat="true"]:hover { background: #EFF6FF; }

/* Forms, tables, tabs */
QLabel#formLabel { font-size: 12px; font-weight: 600; color: #334155; }
QLineEdit, QComboBox, QSpinBox { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 7px; padding: 7px 9px; }
QLineEdit:focus, QComboBox:focus { border: 1px solid #1D4ED8; }
QTabWidget::pane { border: 1px solid #E2E8F0; border-radius: 8px; background: #FFFFFF; }
QTabBar::tab { padding: 9px 16px; background: #F1F5F9; color: #475569; border-top-left-radius: 8px; border-top-right-radius: 8px; margin-right: 2px; }
QTabBar::tab:selected { background: #FFFFFF; color: #1D4ED8; font-weight: 700; }
QTableWidget { background: #FFFFFF; gridline-color: #E2E8F0; border: 1px solid #E2E8F0; border-radius: 8px; }
QHeaderView::section { background: #F8FAFC; color: #475569; font-weight: 600; border: none; border-bottom: 1px solid #E2E8F0; padding: 8px; }
QTableWidget::item { padding: 6px; }
QListWidget { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 8px; border-radius: 6px; }
QListWidget::item:selected { background: #EFF6FF; color: #1E3A8A; }
QCheckBox { spacing: 8px; }
QGroupBox { border: 1px solid #E2E8F0; border-radius: 8px; margin-top: 14px; padding: 14px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #475569; font-weight: 600; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 4px 2px; }
QScrollBar::handle:vertical { background: #CBD5E1; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #94A3B8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def make_button(text: str = "", parent=None, **props) -> QPushButton:
    btn = QPushButton(text, parent)
    for key, value in props.items():
        btn.setProperty(key, value)
    return btn


def make_label(text: str = "", object_name: str = "", parent=None, word_wrap: bool = False) -> QLabel:
    label = QLabel(text, parent)
    if object_name:
        label.setObjectName(object_name)
    label.setWordWrap(word_wrap)
    return label


def make_card(parent=None, object_name: str = "") -> QFrame:
    frame = QFrame(parent)
    if object_name:
        frame.setObjectName(object_name)
    frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return frame


def dept_color(color: str | None, fallback: str = "#4F46E5") -> QColor:
    try:
        return QColor(color or fallback)
    except Exception:
        return QColor(fallback)


def side_button_style(text: str, color: str) -> str:
    return f'<span style="color:{color};font-weight:700;">&#9679;</span>&nbsp;&nbsp;{text}'


def align_center(widget):
    widget.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    return widget
