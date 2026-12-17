"""Dark theme: colors, fonts, icon glyphs, stylesheet."""
from __future__ import annotations

import ctypes
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase

ARROW = (Path(__file__).resolve().parents[2] / "assets" / "down.png").as_posix()

BG = "#0e1014"
SURFACE = "#161920"
SURFACE2 = "#1d212a"
SURFACE3 = "#262b36"
BORDER = "#2b303c"
TEXT = "#e9ecf2"
MUTED = "#98a1b3"
OK = "#3ddc84"
WARN = "#ffb020"
ERR = "#ff5d5d"

ACCENTS = {"Violet": "#7c5cff", "Blue": "#3d8bff", "Teal": "#14c8b4", "Orange": "#ff8a3d", "Pink": "#ff4d8d"}

ACCENT = "#7c5cff"          # the chosen accent color; stylesheet() keeps it up to date

ICON_FONT = "Segoe Fluent Icons"
# Segoe Fluent Icons glyphs
I_HOME, I_EFFECTS, I_DEVICES, I_AUTO, I_SETTINGS = "", "", "", "", ""
I_POWER, I_SUN, I_INFO, I_RESET, I_SAVE, I_REFRESH = "", "", "", "", "", ""
I_AI = ""
I_KEYBOARD, I_STRIP, I_EYE, I_MOUSE = "\ue765", "\ue781", "\ue7b3", "\ue962"
I_LAMP, I_PANELS, I_PC, I_HUB, I_MORE = "\uea80", "\uf0e2", "\ue977", "\ue968", "\ue712"


def ui_font(size: int = 10, weight=QFont.Normal) -> QFont:
    fams = set(QFontDatabase.families())
    fam = "Segoe UI Variable Text" if "Segoe UI Variable Text" in fams else "Segoe UI"
    f = QFont(fam, size)
    f.setWeight(QFont.Weight(weight) if isinstance(weight, int) else weight)
    return f


def icon_font(size: int = 14) -> QFont:
    fams = set(QFontDatabase.families())
    f = QFont(ICON_FONT if ICON_FONT in fams else "Segoe MDL2 Assets", size)
    return f


def mix(a: str, b: str, t: float) -> str:
    ca, cb = QColor(a), QColor(b)
    return QColor(int(ca.red() + (cb.red() - ca.red()) * t), int(ca.green() + (cb.green() - ca.green()) * t),
                  int(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def stylesheet(accent: str) -> str:
    global ACCENT
    ACCENT = accent
    acc_hover = mix(accent, "#ffffff", 0.15)
    acc_dim = mix(accent, BG, 0.75)
    return f"""
* {{ color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ background: transparent; }}
QToolTip {{ background: {SURFACE3}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}

QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#banner {{ background: {mix(WARN, BG, 0.82)}; border: 1px solid {mix(WARN, BG, 0.5)}; border-radius: 10px; }}
QLabel#h1 {{ font-size: 20pt; font-weight: 600; }}
QLabel#h2 {{ font-size: 13pt; font-weight: 600; }}
QLabel#h3 {{ font-size: 10.5pt; font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#chip {{ background: {acc_dim}; color: {TEXT}; border-radius: 10px; padding: 3px 10px; }}

/* sidebar */
QFrame#sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QPushButton#nav {{ text-align: left; padding: 10px 14px; border: none; border-radius: 8px; color: {MUTED};
                   font-size: 10.5pt; }}
QPushButton#nav:hover {{ background: {SURFACE2}; color: {TEXT}; }}
QPushButton#nav:checked {{ background: {acc_dim}; color: {TEXT}; }}

/* buttons */
QPushButton {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: {SURFACE3}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:checked {{ background: {acc_dim}; border-color: {accent}; }}
QPushButton#primary {{ background: {accent}; border: none; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: {acc_hover}; }}
QPushButton#seg {{ border-radius: 0; padding: 6px 16px; background: {SURFACE2}; }}
QPushButton#seg:checked {{ background: {accent}; color: white; border-color: {accent}; }}
QPushButton#segL {{ border-radius: 0; border-top-left-radius: 8px; border-bottom-left-radius: 8px;
                    padding: 6px 16px; background: {SURFACE2}; }}
QPushButton#segR {{ border-radius: 0; border-top-right-radius: 8px; border-bottom-right-radius: 8px;
                    padding: 6px 16px; background: {SURFACE2}; }}
QPushButton#segL:checked, QPushButton#segR:checked {{ background: {accent}; color: white; border-color: {accent}; }}
QPushButton#chipbtn {{ border-radius: 14px; padding: 5px 12px; }}
QToolButton#info {{ color: {accent}; border: none; font-size: 12pt; padding: 0 2px; }}
QToolButton#info:hover {{ color: {acc_hover}; }}

QFrame#row {{ background: {SURFACE2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QProgressBar {{ background: {SURFACE3}; border: none; border-radius: 2px; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 2px; }}

/* inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit {{ background: {SURFACE2}; border: 1px solid {BORDER};
    border-radius: 8px; padding: 5px 8px; selection-background-color: {accent}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus {{ border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{ARROW}"); width: 11px; height: 11px; }}
QComboBox QAbstractItemView {{ background: {SURFACE2}; border: 1px solid {BORDER}; selection-background-color: {acc_dim}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button,
QTimeEdit::up-button, QTimeEdit::down-button {{ width: 0; border: none; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {BORDER}; background: {SURFACE2}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}

QSlider::groove:horizontal {{ height: 6px; background: {SURFACE3}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -7px 0; border-radius: 9px; background: white; }}
QSlider::handle:horizontal:hover {{ background: {acc_hover}; }}

QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SURFACE3}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {SURFACE3}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border-radius: 10px; padding: 4px; }}
QListWidget::item:hover {{ background: {SURFACE2}; }}
QListWidget::item:selected {{ background: {acc_dim}; border: 1px solid {accent}; }}
QMenu {{ background: {SURFACE2}; border: 1px solid {BORDER}; padding: 4px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {acc_dim}; }}
QMessageBox, QDialog#shortcut, QDialog#add, QInputDialog {{ background: {SURFACE}; }}
QPushButton:disabled {{ color: {mix(MUTED, BG, 0.45)}; }}
QPushButton#primary:disabled {{ background: {SURFACE3}; color: {mix(MUTED, BG, 0.3)}; }}
QLabel#keyfield {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 12px; font-size: 17pt;
                   font-weight: 600; }}
QLabel#keyfield:focus {{ border: 2px solid {accent}; }}
"""


def dark_title_bar(hwnd: int) -> None:
    """Windows 10/11: make the native title bar dark to match the app."""
    try:
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(val), 4)
    except Exception:
        pass
