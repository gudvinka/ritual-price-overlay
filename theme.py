"""Тема окон «железо и золото» (BACKLOG п. 23) и шрифт Montserrat.

Итоговый дизайн — design/mockups/final-design.png (п. 24).
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
ASSETS = ROOT / "assets"

T = dict(
    bg0="#24211f", bg1="#1a1817", panel="#2c2926", inset="#141211", border="#575246",
    accent="#c9a45c", accent_hi="#f0d58e", accent_lo="#715229", text="#e2d8c3", muted="#9b8c6d",
    btn0="#45403a", btn1="#2a2724", btn_border="#8a7346", btn_text="#f0e2bc",
    title="#d8b56a", sel="#5a4a2c", ok="#6f8a3a",
    warn="#e8a33c", warn_text="#ffd9a0", err="#d04a3a", err_text="#ffc9bf", dbg="#e07a5f", dbg_border="#8a3a2c",
)

FONT = "Montserrat"

# рамка, верх градиента, низ градиента, цвет текста — для подсказки сверху
HINT = {
    "ok": (T["accent"], "#3a3020", "#241e15", T["text"]),
    "warn": (T["warn"], "#4a3412", "#2a1e0c", T["warn_text"]),
    "err": (T["err"], "#4a1712", "#2a0c09", T["err_text"]),
}


def register_fonts() -> None:
    """Montserrat лежит в assets/fonts (лицензия OFL) — игроку ставить не нужно."""
    for f in sorted((ASSETS / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def dark_titlebar(widget) -> None:
    """Тёмная полоса заголовка окна Windows (DWM), чтобы не выбивалась из темы."""
    try:
        hwnd = int(widget.winId())
        on = ctypes.c_int(1)
        for attr in (20, 19):   # DWMWA_USE_IMMERSIVE_DARK_MODE (новые и старые сборки Windows 10)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(on), ctypes.sizeof(on)) == 0:
                break
    except Exception:
        pass


def zone_ok_style() -> str:
    t = T
    return (f"QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['ok']}, stop:1 #2b3315);"
            f" border:1px solid {t['accent']}; color:#f5f2ae; font-weight:bold; font-size:11pt; padding:9px 14px; }}"
            f" QPushButton:hover {{ border-color: {t['accent_hi']}; }}")


def zone_bad_style() -> str:
    t = T
    return ("QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #a3402c, stop:1 #5a1f14);"
            f" border:1px solid {t['accent_hi']}; color:#fff3d6; font-weight:bold; font-size:11pt; padding:9px 14px; }}")


def qss() -> str:
    t = T
    return f"""
* {{ font-family: {FONT}; font-size: 9.5pt; color: {t['text']}; }}
QWidget {{ background: {t['bg1']}; }}
#App, QDialog {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['bg0']}, stop:1 {t['bg1']}); }}
#App QWidget#body, #App QWidget#morebox {{ background: transparent; }}
QLabel, QCheckBox {{ background: transparent; }}
QGroupBox {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 3px;
             margin-top: 22px; padding: 16px 10px 8px 10px; font-size: 11pt;
             font-weight: bold; color: {t['title']}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 6px; color: {t['title']};
                    background: transparent; }}
QGroupBox QLabel, QGroupBox QCheckBox {{ font-size: 9.5pt; font-weight: normal; }}
QGroupBox QWidget {{ background: transparent; }}
QGroupBox#dbg {{ border-color: {t['dbg_border']}; }}
QGroupBox#dbg::title {{ color: {t['dbg']}; }}
QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['btn0']}, stop:1 {t['btn1']});
               border: 1px solid {t['btn_border']}; border-radius: 2px; padding: 5px 12px;
               color: {t['btn_text']}; font-weight: 600; }}
QPushButton:hover {{ border-color: {t['accent_hi']}; }}
QPushButton:pressed {{ background: {t['btn1']}; }}
QPushButton:disabled {{ color: {t['muted']}; border-color: {t['border']}; }}
QPushButton#big {{ font-size: 11pt; padding: 9px 14px; }}
QPushButton#big[stale="true"] {{ border: 2px solid {t['warn']}; color: {t['warn_text']}; }}
QPushButton#testbtn {{ border-color: {t['dbg_border']}; color: {t['dbg']}; }}
QLineEdit, QComboBox, QSpinBox {{ background: {t['inset']}; border: 1px solid {t['border']};
               border-radius: 2px; padding: 3px 6px; selection-background-color: {t['sel']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {t['accent']}; }}
QLineEdit#keyfield[capturing="true"] {{ border-color: {t['accent_hi']}; color: {t['accent_hi']}; }}
QComboBox QAbstractItemView {{ background: {t['inset']}; border: 1px solid {t['accent_lo']};
               selection-background-color: {t['sel']}; }}
QCheckBox::indicator {{ width: 13px; height: 13px; border: 1px solid {t['btn_border']};
               background: {t['inset']}; border-radius: 2px; }}
QCheckBox::indicator:checked {{ background: {t['accent']}; border: 1px solid {t['accent_hi']}; }}
QSlider {{ min-height: 24px; background: transparent; border: none; }}
QSlider::groove:horizontal {{ height: 6px; background: transparent; border: none; margin: 0 6px; }}
QSlider::sub-page:horizontal {{ height: 6px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
               stop:0 {t['accent_lo']}, stop:1 {t['accent']}); border: none; }}
QSlider::add-page:horizontal {{ height: 4px; background: {t['inset']}; border: 1px solid {t['border']}; }}
QSlider::handle:horizontal {{ width: 10px; height: 18px; margin: -7px -5px; background: {t['btn0']};
               border: 1px solid {t['accent_hi']}; border-radius: 2px; }}
QProgressBar {{ background: {t['inset']}; border: 1px solid {t['border']}; border-radius: 2px;
               text-align: center; color: {t['text']}; min-height: 18px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {t['accent']}, stop:1 {t['accent_lo']}); }}
QTabWidget::pane {{ border: 1px solid {t['border']}; background: {t['panel']}; top: -1px; }}
QTabWidget QWidget {{ background: transparent; }}
QTabBar::tab {{ background: {t['btn1']}; border: 1px solid {t['border']}; padding: 6px 14px;
               margin-right: 2px; color: {t['muted']}; font-size: 10.5pt; }}
QTabBar::tab:selected {{ background: {t['panel']}; color: {t['title']}; border-bottom-color: {t['panel']}; }}
QTableWidget {{ background: {t['inset']}; alternate-background-color: {t['panel']};
               gridline-color: {t['bg0']}; border: 1px solid {t['border']}; selection-background-color: {t['sel']}; }}
QTableWidget QWidget {{ background: transparent; }}
/* таблицы базы: ID сильнее правила «всё во вкладках прозрачное» — иначе пропадает чередование строк */
QTableWidget#basetbl {{ background: {t['inset']}; alternate-background-color: #221f1c; }}
QTableWidget#basetbl::item {{ border-right: 1px solid #3a3530; padding-left: 4px; }}
QTableWidget#basetbl::item:selected {{ background: {t['sel']}; }}
QTableWidget#basetbl QHeaderView::section {{ border-right: 1px solid {t['border']}; }}
QTableWidget#basetbl QHeaderView::section:last {{ border-right: none; }}
QHeaderView::section {{ background: {t['btn1']}; color: {t['title']}; border: none;
               border-bottom: 1px solid {t['accent_lo']}; padding: 4px 6px; font-weight: 600; }}
QPushButton#xbtn {{ padding: 0; font-size: 8pt; border: 1px solid {t['border']}; background: {t['btn1']}; }}
QPushButton#xbtn:hover {{ border-color: {t['accent']}; }}
QPushButton#seg {{ min-width: 52px; background: {t['inset']}; border: 1px solid {t['border']}; padding: 3px 12px;
               color: {t['muted']}; font-weight: normal; border-radius: 0; }}
QPushButton#seg:checked {{ background: {t['accent_lo']}; color: {t['accent_hi']}; border-color: {t['accent']};
               font-weight: 600; }}
QToolButton#rst {{ background: {t['btn1']}; border: 1px solid {t['btn_border']}; color: {t['accent_hi']};
               font-size: 11pt; padding: 0; border-radius: 2px; }}
QToolButton#rst:hover {{ border-color: {t['accent_hi']}; }}
QToolButton#more {{ background: transparent; border: none; color: {t['title']}; font-size: 11pt;
               font-weight: bold; padding: 4px 0; }}
QFrame#statusbar {{ background: {t['inset']}; border-top: 1px solid {t['border']}; }}
QFrame#statusbar QLabel {{ background: transparent; color: {t['muted']}; font-size: 8.5pt; }}
QToolButton#langbtn {{ background: {t['inset']}; border: 1px solid {t['border']}; color: {t['accent_hi']};
               font-size: 8pt; font-weight: 600; padding: 1px 6px; }}
QToolButton#langbtn:hover, QToolButton#ghbtn:hover {{ border: 1px solid {t['accent']}; }}
QToolButton#ghbtn {{ background: transparent; border: 1px solid transparent; padding: 1px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['accent']}; padding: 1px; }}
QMenu::item {{ padding: 4px 14px 4px 10px; background: transparent; }}
QMenu::item:selected {{ background: {t['accent_lo']}; color: {t['accent_hi']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 3px 6px; }}
QFrame#palette {{ background: {t['panel']}; border: 1px solid {t['accent']}; border-radius: 3px; }}
QScrollBar:vertical {{ background: {t['inset']}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; min-height: 24px; border-radius: 3px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QToolTip {{ background: {t['inset']}; border: 1px solid {t['accent']}; color: {t['text']}; }}
"""
