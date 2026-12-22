"""Ritual Price Overlay — оверлей цен для окна ритуала PoE2.

Запуск:  pythonw app.py   (или run.bat);  режим отладки — run-debug.bat (ключ --debug)

- Окно настроек: выбор зоны, клавиша, цвета, обновление цен (итоговый дизайн — BACKLOG п. 24).
- Клавиша (по умолчанию удержание F7): снимок зоны -> распознавание -> цены поверх игры.
- Оверлей прозрачен для мыши, скрыт от захвата экрана. Программа не читает память игры
  и не нажимает клавиши — только снимок экрана.
"""
from __future__ import annotations

import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # иначе numpy резервирует ~750 МБ буферов под все ядра
import ctypes
import ctypes.wintypes as wt
import getpass
import hashlib
import json
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import cv2
import mss
import numpy as np
import psutil
from PySide6.QtCore import (QAbstractNativeEventFilter, QByteArray, QObject, QPoint, QRect, QRectF, QSize, Qt,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QImage, QPainter, QPen,
                           QPixmap, QRegion)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QCompleter, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QLayout, QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QSlider,
                               QSpinBox, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

import lang
from lang import plural, tr
import theme
from theme import T

APP_NAME = "Ritual Price Overlay"
APP_VERSION = "0.1.0"           # X.Y.Z; на GitHub релиз с меткой v0.1.0 (п. 27). Меняется только здесь
APP_ID = "ritual-price-overlay"
GITHUB_URL = "https://github.com/gudvinka/ritual-price-overlay"


def app_title() -> str:
    """Заголовок окна и подсказка трея: «Ritual Price Overlay v0.1.0 [отладка]»."""
    return f"{APP_NAME} v{APP_VERSION}" + (" [" + tr("отладка") + "]" if DEBUG else "")

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent   # в exe — папка рядом с exe
CONFIG = ROOT / "config.json"
LIVE = ROOT / "debug" / "captures"
LIVE_KEEP_DAYS = 7                   # снимки старше — удаляются (BACKLOG п. 26)
SHOTS = ROOT / "debug" / "shots"      # «Снимок с ценами» (отладка): пара чистый + с оверлеем, не чистится
DEBUG = "--debug" in sys.argv        # режим отладки: run-debug.bat (BACKLOG п. 22)
WIDTH = 570                          # ширина окна настроек (п. 24)

DEFAULTS = {
    "zone": None,                    # [left, top, width, height] в физических пикселях
    "mode": "hold",                  # hold — пока зажата клавиша, toggle — нажатие вкл/выкл
    "hotkey": "F7",                  # клавиша режима «нажатие»
    "hold_key": "F7",                # клавиша режима «удержание»
    "colors": {"hero": "#ffffff", "divine": "#ff6e32", "chaos_hi": "#ffd73c", "cheap": "#a5a5a5",
               "unsure": "#ffffff"},
    "hero_div": 50,                  # супердорогие (только уники): от N div
    "tier_hi": [1, "div"],           # дорогие: цена ≥ этого
    "tier_lo": [4, "chaos"],         # дешёвые: цена < этого
    "show_cheap": True,
    "opacity": 100,                  # прозрачность оверлея, %
    "hover_pct": 100,                # прозрачность, пока курсор над предметом: 100 — без изменений, 0 — спрятать
    "small_unit": "chaos",           # в чём показывать цены меньше 1 div: chaos | ex
    "league": None,                  # None — текущая торговая лига poe.ninja (не хардкор)
    "lang": None,                    # None — по языку Windows
    "settings_open": False,          # раскрыт ли блок «Настройки»
    "grid": None,                    # найденная сетка [px, ox, py, oy, W, H] — чтобы не искать заново
    # только в режиме отладки (п. 22)
    "debug_grid": False,
    "debug_time": False,
    "save_captures": False,
    "perf_log": False,               # лог ресурсов в debug/logs/ (только пока запущена игра)
}
COLOR_KEYS = ("hero", "divine", "chaos_hi", "cheap", "unsure")
PALETTE = ["#ff6e32", "#ffd73c", "#a5a5a5", "#ffffff", "#ff1e1e", "#c8102e", "#ffe27a", "#d4a017",
           "#3fc8ff", "#4f7dff", "#b04dff", "#ff4fd8", "#3ddc84", "#a8e05f", "#00d1b2", "#7a5cff"]
STALE_H = 24                         # цены старше — предупреждение «Цены устарели»
LOGS = ROOT / "debug" / "logs"
LOG_KEEP_DAYS = 7
MANY_UNIQUES = 80                    # больше — подсказка «скан может замедлиться» (п. 20)

user32 = ctypes.windll.user32
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11
WM_HOTKEY = 0x0312
MOD = {"alt": 1, "ctrl": 2, "shift": 4}
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0xB0B

# знак GitHub (octicon mark-github, MIT) — одноцветный, перекрашивается под тему
GITHUB_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path fill="{c}" d="M8 0C3.58 0 0 3.58 0 8'
              'c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23'
              '-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51'
              '-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18'
              ' 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15'
              ' 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0'
              ' 0016 8c0-4.42-3.58-8-8-8z"/></svg>')


# ---------------- конфиг ----------------
def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    if CONFIG.exists():
        try:
            user = json.loads(CONFIG.read_text(encoding="utf-8"))
            cfg.update({k: v for k, v in user.items() if k not in ("colors", "hover", "hover_opacity")})
            cfg["colors"].update({k: v for k, v in user.get("colors", {}).items() if k in COLOR_KEYS})
            if "hover_pct" not in user and "hover" in user:   # старый формат: режим наведения по режимам
                how = user["hover"].get(cfg["mode"], "none")
                cfg["hover_pct"] = 100 if how == "none" else 0 if how == "hide" else int(user.get("hover_opacity", 25))
            if "chaos_hi_threshold" in user and "tier_lo" not in user:   # совсем старый формат
                cfg["tier_lo"] = [user["chaos_hi_threshold"], "chaos"]
            cfg.pop("chaos_hi_threshold", None)
        except Exception:
            pass
    for k in ("tier_hi", "tier_lo"):                 # пороги — только целые (п. 24)
        cfg[k] = [max(1, int(round(float(cfg[k][0])))), cfg[k][1]]
    cfg["hero_div"] = max(1, int(round(float(cfg.get("hero_div", 50)))))
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def dbg(cfg: dict, key: str) -> bool:
    """Отладочная настройка: действует только в режиме --debug."""
    return DEBUG and bool(cfg.get(key))


def cleanup_live() -> None:
    """Удалить снимки debug/captures старше LIVE_KEEP_DAYS дней."""
    cut = time.time() - LIVE_KEEP_DAYS * 86400
    for f in LIVE.glob("live-*.png") if LIVE.exists() else []:
        try:
            if f.stat().st_mtime < cut:
                f.unlink()
        except OSError:
            pass


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'F7', 'Ctrl+Shift+P' -> (mods, vk)."""
    mods, vk = 0, None
    for part in [p.strip().lower() for p in text.split("+") if p.strip()]:
        if part in MOD:
            mods |= MOD[part]
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            return None
    return (mods, vk) if vk else None


HOLD_VK = {"alt": 0x12, "ctrl": 0x11, "shift": 0x10}
GAME_EXE = ("pathofexile",)   # PathOfExile.exe, PathOfExileSteam.exe, PathOfExile_x64*.exe


def hold_vk(text: str) -> int | None:
    t = text.strip().lower()
    if t in HOLD_VK:
        return HOLD_VK[t]
    p = parse_hotkey(text)
    return p[1] if p and p[0] == 0 else None


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


_fg_cache: dict[int, bool] = {}


def game_in_foreground() -> bool:
    hwnd = user32.GetForegroundWindow()
    if hwnd in _fg_cache:
        return _fg_cache[hwnd]
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        name = psutil.Process(pid.value).name().lower()
    except Exception:
        name = ""
    ok = any(g in name for g in GAME_EXE)
    if len(_fg_cache) > 50:
        _fg_cache.clear()
    _fg_cache[hwnd] = ok
    return ok


def make_click_through(widget: QWidget) -> None:
    hwnd = int(widget.winId())
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                          ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(str(path))


def load_prices_meta() -> dict | None:
    try:
        return json.loads((ROOT / "data" / "prices.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def ago_text(age_s: float) -> str:
    if age_s < 3600:
        return tr("{n} мин назад", n=int(age_s // 60))
    if age_s < 86400:
        return tr("{n} ч назад", n=int(age_s // 3600))
    return tr("{n} дн назад", n=int(age_s // 86400))


# ---------------- глобальная клавиша ----------------
class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wt.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


# ---------------- выбор зоны ----------------
class ZoneSelector(QWidget):
    chosen = Signal(list)   # физические пиксели [l, t, w, h]
    cancelled = Signal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        scr = QGuiApplication.primaryScreen()
        self.dpr = scr.devicePixelRatio()
        self.setGeometry(scr.geometry())
        self.p0 = self.p1 = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        p.setPen(QColor(255, 255, 255))
        p.setFont(QFont(theme.FONT, 14, QFont.Bold))
        p.drawText(self.rect().adjusted(0, 40, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                   tr("Выделите всю сетку ритуала — точно по краю или чуть шире. "
                      "Главное — не обрезать крайние клетки.") + "\n" + tr("Esc — отмена"))
        if self.p0 and self.p1:
            r = QRect(self.p0, self.p1).normalized()
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(80, 200, 255), 2))
            p.drawRect(r)

    def mousePressEvent(self, e):
        self.p0 = self.p1 = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e):
        if self.p0:
            self.p1 = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if not self.p0:
            return
        r = QRect(self.p0, e.position().toPoint()).normalized()
        self.close()
        if r.width() > 50 and r.height() > 50:
            g = self.geometry()
            d = self.dpr
            self.chosen.emit([int((g.x() + r.x()) * d), int((g.y() + r.y()) * d),
                              int(r.width() * d), int(r.height() * d)])
        else:
            self.cancelled.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            self.cancelled.emit()


class ZoneFrame(QWidget):
    """Рамка вокруг сохранённой зоны на пару секунд (режим отладки)."""
    def __init__(self, zone):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        d = QGuiApplication.primaryScreen().devicePixelRatio()
        l, t, w, h = zone
        self.setGeometry(int(l / d) - 4, int(t / d) - 4, int(w / d) + 8, int(h / d) + 8)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(QPen(QColor(80, 200, 255), 4))
        p.drawRect(self.rect().adjusted(2, 2, -2, -2))


# ---------------- оверлей ----------------
class Overlay(QWidget):
    def __init__(self, app_ref: "App"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.app_ref = app_ref
        self.result = None
        self.dpr = 1.0
        self._styled = False

    def show_result(self, zone, result):
        self.result = result
        self.dpr = QGuiApplication.primaryScreen().devicePixelRatio()
        l, t, w, h = zone
        self.setGeometry(int(l / self.dpr), int(t / self.dpr), int(w / self.dpr), int(h / self.dpr))
        self.setWindowOpacity(self.app_ref.cfg.get("opacity", 100) / 100)
        self.show()
        if not self._styled:
            make_click_through(self)
            self._styled = True
        self.raise_()
        self.update()

    def _r(self, rect):
        x, y, w, h = rect
        d = self.dpr
        return QRect(int(x / d), int(y / d), int(w / d), int(h / d))

    def paintEvent(self, _):
        if not self.result:
            return
        cfg = self.app_ref.cfg
        eng = self.app_ref.engine
        col = {k: QColor(v) for k, v in cfg["colors"].items()}
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        res = self.result

        if dbg(cfg, "debug_grid") and res.grid:
            px, ox, py, oy = res.grid
            p.setPen(QPen(QColor(80, 200, 255, 160), 1))
            k = 0
            while ox + k * px <= self.width() * self.dpr:
                x = int((ox + k * px) / self.dpr)
                p.drawLine(x, 0, x, self.height())
                k += 1
            k = 0
            while oy + k * py <= self.height() * self.dpr:
                y = int((oy + k * py) / self.dpr)
                p.drawLine(0, y, self.width(), y)
                k += 1

        dark = QColor(15, 15, 15)

        def plate(rect_right, top, text, bg, fs):
            """Цветная плашка с тёмным текстом, прижатая к правому краю."""
            f = QFont(theme.FONT, -1, QFont.Bold)
            f.setPixelSize(fs)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(text) + 8
            box = QRect(rect_right - tw - 2, top, tw, fs + 5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg.red(), bg.green(), bg.blue(), 235))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(dark)
            p.drawText(box, Qt.AlignCenter, text)

        order = ["unsure", "cheap", "chaos_hi", "divine"]
        # --- омены и идолы: цветная плашка в правом верхнем углу ---
        for cell in res.cells:
            r = self._r(cell.rect)
            if cell.status == "unsure":
                text, c = "??", col["unsure"]          # омен не опознан (п. 24)
            else:
                it = cell.item
                tier = eng.tier(it)
                if tier == "cheap" and not cfg.get("show_cheap", True):
                    continue
                text = eng.price_text(it)
                if cell.status == "family" and cell.alt:
                    a, b = sorted([eng.price_text(it), eng.price_text(cell.alt)])
                    text = a if a == b else f"{a}–{b}"
                    tier = max(tier, eng.tier(cell.alt), key=order.index)
                c = col[tier]
            # правый верхний угол клетки свободен (цифра стака слева, значок отложенного снизу)
            plate(r.right(), r.top() + 2, text, c, max(8, int(r.height() * 0.20)))

        # --- свистульки: тонировка + рамка + цена; от hero_div — имя и тройная рамка поверх всего ---
        cell_h = self._r((0, 0, 0, 70)).height()
        hero_div = float(cfg.get("hero_div", 50))
        for ch in sorted(res.chase, key=lambda ch: ch.item.get("div") or 0):
            r = self._r(ch.rect)
            tier = eng.tier(ch.item)                   # «unsure» — цены у poe.ninja нет: «??» на белом
            div = ch.item.get("div")
            hero = div is not None and div >= hero_div
            if tier == "cheap" and not hero and not cfg.get("show_cheap", True):
                continue
            c = col[tier]
            p.setPen(QPen(c, 3))
            p.setBrush(QColor(c.red(), c.green(), c.blue(), 45))
            p.drawRect(r)
            plate(r.right() - 2, r.top() + 4, eng.price_text(ch.item), c, max(10, int(cell_h * 0.25)))
            if hero:
                hc = col["hero"]
                f = QFont(theme.FONT, -1, QFont.Bold)
                fs = max(10, int(cell_h * 0.24))
                f.setPixelSize(fs)
                p.setFont(f)
                name = ch.item["name"]
                while p.fontMetrics().horizontalAdvance(name) > r.width() - 12 and fs > 8:
                    fs -= 1
                    f.setPixelSize(fs)
                    p.setFont(f)
                bh = fs + 10
                box = QRect(r.left() + 3, r.bottom() - bh - 3, r.width() - 6, bh)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 215))
                p.drawRect(box)
                p.setPen(hc)
                p.drawText(box, Qt.AlignCenter, name)
                p.setBrush(Qt.NoBrush)
                # тройная рамка: внешние полосы — цвет супердорогих, средняя — цвет дорогих (п. 24)
                for k, cc in enumerate((hc, col["divine"], hc)):
                    p.setPen(QPen(cc, 3))
                    a = -7 + k * 3
                    p.drawRect(r.adjusted(a, a, -a, -a))

        if dbg(cfg, "debug_time"):
            f = QFont(theme.FONT, -1, QFont.Bold)
            f.setPixelSize(18)
            p.setFont(f)
            text = f"{res.ms:.0f} ms · {len(res.cells)} omens · {len(res.chase)} uniques"
            tw = p.fontMetrics().horizontalAdvance(text) + 16
            box = QRect(self.width() - tw - 4, self.height() - 30, tw, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 210))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QColor(120, 240, 120))
            p.drawText(box, Qt.AlignCenter, text)


# ---------------- иконки ----------------
def message(parent, text: str, title: str = APP_NAME, kind: str = "info", ask: bool = False) -> bool:
    """Сообщение в теме программы: тёмный заголовок, кнопки «Да/Нет» / «OK» на языке интерфейса
    (стандартные кнопки Qt не переводятся). ask=True — вопрос, возвращает «Да»."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setWindowIcon(app_icon())
    box.setText(text)
    box.setIcon({"info": QMessageBox.Information, "warn": QMessageBox.Warning,
                 "ask": QMessageBox.Question}[("ask" if ask else kind)])
    if ask:
        yes = box.addButton(tr("Да"), QMessageBox.YesRole)
        no = box.addButton(tr("Нет"), QMessageBox.NoRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
    else:
        yes = box.addButton("OK", QMessageBox.AcceptRole)
    theme.dark_titlebar(box)
    box.exec()
    return box.clickedButton() is yes


def app_icon() -> QIcon:
    """Иконка окна, трея и панели задач: assets/app.ico (мелкие размеры — голова, крупные — с кольцом)."""
    f = ROOT / "assets" / "app.ico"
    if f.exists():
        return QIcon(str(f))
    pm = QPixmap(64, 64)
    pm.fill(QColor(T["accent"]))
    return QIcon(pm)


def github_pixmap(size: int = 16, color: str | None = None) -> QPixmap:
    scr = QGuiApplication.primaryScreen()
    dpr = scr.devicePixelRatio() if scr else 1.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(GITHUB_SVG.format(c=color or T["muted"]).encode()))
    p = QPainter(pm)
    r.render(p, QRectF(0, 0, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


# ---------------- лог ресурсов ----------------
class PerfLog:
    """Раз в минуту, пока запущена игра: память, процессор, потоки, дескрипторы, GDI/USER, сканы.
    debug/logs/perf-YYYY-MM-DD.csv и debug/logs/perf-scans-YYYY-MM-DD.csv; файлы старше LOG_KEEP_DAYS удаляются."""
    HEAD = "time,rss_mb,private_mb,peak_mb,cpu_pct,threads,handles,gdi,user,scans,scan_avg_ms,scan_max_ms\n"
    HEAD_SCAN = "time,ms,ritual,omens,uniques\n"

    def __init__(self, app: "App"):
        self.app = app
        self.proc = psutil.Process()
        self.proc.cpu_percent(None)
        self.timer = QTimer(app)
        self.timer.timeout.connect(self.tick)
        self.scans: list[float] = []
        self.last_cpu = None
        self._game_pid = None

    def enabled(self) -> bool:
        return dbg(self.app.cfg, "perf_log")

    def apply(self):
        if self.enabled():
            self._cleanup()
            self.proc.cpu_percent(None)
            self.timer.start(60_000)
        else:
            self.timer.stop()

    def stop(self):
        self.timer.stop()

    def _cleanup(self):
        try:
            LOGS.mkdir(parents=True, exist_ok=True)
            cutoff = time.time() - LOG_KEEP_DAYS * 86400
            for f in LOGS.glob("perf-*.csv"):
                if f.stat().st_mtime < cutoff:
                    f.unlink()
        except Exception:
            pass

    def game_running(self) -> bool:
        try:
            if self._game_pid and psutil.pid_exists(self._game_pid):
                return True
            for pr in psutil.process_iter(["name"]):
                n = (pr.info.get("name") or "").lower()
                if any(g in n for g in GAME_EXE):
                    self._game_pid = pr.pid
                    return True
        except Exception:
            pass
        self._game_pid = None
        return False

    def _stats(self) -> dict:
        mi = self.proc.memory_info()
        h = ctypes.windll.kernel32.GetCurrentProcess()
        return {"rss": mi.rss / 2**20, "private": getattr(mi, "private", 0) / 2**20,
                "peak": getattr(mi, "peak_wset", 0) / 2**20, "threads": self.proc.num_threads(),
                "handles": self.proc.num_handles(),
                "gdi": user32.GetGuiResources(h, 0), "user": user32.GetGuiResources(h, 1)}

    def _write(self, name: str, head: str, line: str):
        LOGS.mkdir(parents=True, exist_ok=True)
        f = LOGS / f"{name}-{datetime.now():%Y-%m-%d}.csv"
        new = not f.exists()
        with f.open("a", encoding="utf-8") as fh:
            if new:
                fh.write(head)
            fh.write(line)

    def tick(self):
        cpu = self.proc.cpu_percent(None) / (psutil.cpu_count() or 1)
        self.last_cpu = cpu
        if not self.enabled() or not self.game_running():
            self.scans.clear()
            return
        st = self._stats()
        sc = self.scans
        self._write("perf", self.HEAD,
                    f"{datetime.now():%H:%M:%S},{st['rss']:.1f},{st['private']:.1f},{st['peak']:.1f},{cpu:.2f},"
                    f"{st['threads']},{st['handles']},{st['gdi']},{st['user']},{len(sc)},"
                    f"{(sum(sc) / len(sc)) if sc else 0:.0f},{max(sc) if sc else 0:.0f}\n")
        self.scans = []
        self.app.refresh()

    def scan(self, res):
        if not self.enabled():
            return
        self.scans.append(res.ms)
        try:
            self._write("perf-scans", self.HEAD_SCAN,
                        f"{datetime.now():%H:%M:%S},{res.ms:.0f},{int(res.present)},{len(res.cells)},{len(res.chase)}\n")
        except Exception:
            pass

    def summary(self) -> str:
        try:
            st = self._stats()
            cpu = tr(", процессор {p}%", p=f"{self.last_cpu:.1f}") if self.last_cpu is not None else ""
            return tr("сейчас {n} МБ", n=f"{st['rss']:.0f}") + cpu
        except Exception:
            return ""


# ---------------- мелкие виджеты ----------------
def muted(text: str = "") -> QLabel:
    lb = QLabel(text)
    lb.setStyleSheet(f"color:{T['muted']}")
    return lb


def int_spin(value: int, width: int = 52, lo: int = 1, hi: int = 100000) -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(value))
    s.setFixedWidth(width)
    s.setButtonSymbols(QSpinBox.NoButtons)
    s.setAlignment(Qt.AlignRight)
    s.setKeyboardTracking(False)          # применяем, когда число набрано, а не на каждую цифру
    return s


class KeyField(QLineEdit):
    """Поле клавиши: клик → «Нажмите клавишу…» → нажатая клавиша записывается и сразу применяется."""
    chosen = Signal(str)
    started = Signal()
    finished = Signal()

    NAMES = {Qt.Key_Alt: "Alt", Qt.Key_Control: "Ctrl", Qt.Key_Shift: "Shift"}

    def __init__(self, text: str):
        super().__init__(text)
        self.setObjectName("keyfield")
        self.setReadOnly(True)
        self.setFixedWidth(110)
        self.setCursor(Qt.PointingHandCursor)
        self._old = text
        self.capturing = False
        self.allow_combo = False           # режим «нажатие»: можно Ctrl+F7; «удержание»: одна клавиша

    def _set_capturing(self, on: bool):
        self.capturing = on
        self.setProperty("capturing", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        if self.capturing:
            return
        self._old = self.text()
        self._set_capturing(True)
        self.setText(tr("Нажмите клавишу…"))
        self.setFocus()
        self.grabKeyboard()
        self.started.emit()

    def _stop(self, text: str | None):
        self.releaseKeyboard()
        self._set_capturing(False)
        self.setText(text or self._old)
        self.finished.emit()
        if text:
            self.chosen.emit(text)

    def focusOutEvent(self, e):
        if self.capturing:
            self._stop(None)
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if not self.capturing:
            return
        k = e.key()
        if k == Qt.Key_Escape:
            self._stop(None)
            return
        if k in self.NAMES:
            if not self.allow_combo:
                self._stop(self.NAMES[k])      # в удержании Alt/Ctrl/Shift — сама клавиша
            return                              # в нажатии одиночный модификатор не подходит — ждём основную
        name = None
        if Qt.Key_F1 <= k <= Qt.Key_F24:
            name = f"F{k - Qt.Key_F1 + 1}"
        elif Qt.Key_A <= k <= Qt.Key_Z or Qt.Key_0 <= k <= Qt.Key_9:
            name = chr(k)
        if not name:
            return
        if self.allow_combo:
            mods = e.modifiers()
            pre = [n for m, n in ((Qt.ControlModifier, "Ctrl"), (Qt.AltModifier, "Alt"), (Qt.ShiftModifier, "Shift"))
                   if mods & m]
            name = "+".join(pre + [name])
        self._stop(name)


class Swatch(QPushButton):
    def __init__(self, color: str):
        super().__init__()
        self.setFixedSize(34, 20)
        self.set_color(color)
        self.setCursor(Qt.PointingHandCursor)

    def set_color(self, c: str):
        self.setStyleSheet(f"QPushButton {{ background:{c}; border:1px solid #555; padding:0; }}"
                           f" QPushButton:hover {{ border:1px solid {T['accent_hi']}; }}")


class PalettePopup(QFrame):
    """Палитра под квадратиком цвета (вариант Б, п. 24): 16 цветов + «Другой цвет…»."""
    picked = Signal(str)

    def __init__(self, current: str, parent=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("palette")
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        g = QGridLayout()
        g.setSpacing(5)
        for i, c in enumerate(PALETTE):
            b = QPushButton()
            b.setFixedSize(26, 22)
            sel = c.lower() == current.lower()
            b.setStyleSheet(f"QPushButton {{ background:{c}; padding:0; border:"
                            f"{'2px solid ' + T['accent_hi'] if sel else '1px solid #555'}; }}"
                            f" QPushButton:hover {{ border:2px solid {T['accent_hi']}; }}")
            b.clicked.connect(lambda _=False, col=c: self._pick(col))
            g.addWidget(b, i // 8, i % 8)
        v.addLayout(g)
        other = QPushButton(tr("Другой цвет…"))
        other.clicked.connect(lambda: self._pick(""))
        v.addWidget(other)
        self.current = current

    def _pick(self, c: str):
        self.close()
        if not c:
            dlg = QColorDialog(QColor(self.current), self.parentWidget())
            dlg.setOption(QColorDialog.DontUseNativeDialog, True)
            dlg.setWindowTitle(tr("Цвет"))
            if dlg.exec() == QDialog.Accepted and dlg.selectedColor().isValid():
                c = dlg.selectedColor().name()
            else:
                return
        self.picked.emit(c)


class HintBox(QFrame):
    """Подсказка сверху (п. 24): шаги первого запуска / «готово» / предупреждение / ошибка / загрузка."""
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 9)
        lay.setSpacing(5)
        self.top = QLabel()
        self.top.setTextFormat(Qt.RichText)
        self.text = QLabel()
        self.text.setTextFormat(Qt.RichText)
        self.text.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.hide()
        lay.addWidget(self.top)
        lay.addWidget(self.text)
        lay.addWidget(self.bar)
        self.kind = None

    def set(self, kind: str, top: str, text: str):
        if kind != self.kind:
            self.kind = kind
            bd, b0, b1, tc = theme.HINT[kind]
            self.setStyleSheet(
                f"HintBox {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {b0}, stop:1 {b1});"
                f" border: 1px solid {bd}; border-radius: 3px; }}"
                f" HintBox QLabel {{ background: transparent; border: none; }}")
            self.text.setStyleSheet(f"color:{tc}; font-size:10pt")
        self.top.setText(top)
        self.text.setText(text)


# ---------------- окно «База свистулек» ----------------
class _NumItem(QTableWidgetItem):
    """Ячейка, которая сортируется по числу (цена в div), а показывает текст."""
    def __init__(self, text: str, value: float):
        super().__init__(text)
        self.value = value

    def __lt__(self, other):
        return self.value < getattr(other, "value", 0)


class BaseEditor(QDialog):
    SRC = {"test": "тест", "pinned": "вручную", "auto": "авто",
           "user": "вручную", "default": "не из ритуала", "wiki": "по вики"}

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.setWindowIcon(app_icon())
        self.setFixedSize(660 if DEBUG else 600, 660)
        self.setWindowTitle(tr("База свистулек") + " — " + APP_NAME)
        self.items, self.base = {}, {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)

        thr = QGroupBox(tr("Какие уники искать"))
        tl = QVBoxLayout(thr)
        self.thr = int_spin(10, 60)
        self._want_thr = None              # порог, который ещё применяется (ввод не затирается reload)
        self._thr_timer = QTimer(self)
        self._thr_timer.setSingleShot(True)
        self._thr_timer.setInterval(700)   # применить само через 0.7 с после последнего изменения
        self._thr_timer.timeout.connect(self._on_threshold)
        self.thr.valueChanged.connect(lambda _v: self._thr_timer.start())
        self.thr.editingFinished.connect(self._on_threshold)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Дороже:")))
        row.addWidget(self.thr)
        row.addWidget(QLabel("chaos"))
        row.addSpacing(10)
        self.count_lbl = muted()
        row.addWidget(self.count_lbl, 1)
        tl.addLayout(row)
        self.warn_lbl = QLabel("⚠ " + tr("Много уников — скан может замедлиться"))
        self.warn_lbl.setWordWrap(True)
        self.warn_lbl.setStyleSheet(f"color:{T['warn']}")
        self.warn_lbl.hide()
        tl.addWidget(self.warn_lbl)
        lay.addWidget(thr)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        w1 = QWidget()
        l1 = QVBoxLayout(w1)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Поиск по названию…"))
        self.search.textChanged.connect(self._filter)
        l1.addWidget(self.search)
        self.tbl = self._table([tr("Название"), tr("Тип"), tr("Цена"), tr("Откуда"), ""], 40)
        l1.addWidget(self.tbl)
        arow = QHBoxLayout()
        self.add_edit = QLineEdit()
        self.add_edit.setPlaceholderText(tr("Добавить уник: начните вводить название…"))
        self.add_edit.textChanged.connect(self._add_hint)
        self.add_edit.returnPressed.connect(lambda: self._add("pin"))
        arow.addWidget(self.add_edit, 1)
        b = QPushButton(tr("Добавить"))
        b.clicked.connect(lambda: self._add("pin"))
        arow.addWidget(b)
        if DEBUG:
            bt = QPushButton(tr("Добавить как тест"))
            bt.setObjectName("testbtn")
            bt.clicked.connect(lambda: self._add("test"))
            arow.addWidget(bt)
        l1.addLayout(arow)
        self.add_info = muted()
        l1.addWidget(self.add_info)
        self.tabs.addTab(w1, "")

        w2 = QWidget()
        l2 = QVBoxLayout(w2)
        l2.addWidget(muted(tr("Эти уники не ищутся и сами в базу не возвращаются.")))
        self.search_ex = QLineEdit()
        self.search_ex.setPlaceholderText(tr("Поиск по названию…"))
        self.search_ex.textChanged.connect(lambda t: self._filter_tbl(self.tbl_ex, t))
        l2.addWidget(self.search_ex)
        self.tbl_ex = self._table([tr("Название"), tr("Тип"), tr("Цена"), tr("Откуда"), ""], 116)
        l2.addWidget(self.tbl_ex)
        self.tabs.addTab(w2, "")

        bot = QHBoxLayout()
        self.date_lbl = muted()
        bot.addWidget(self.date_lbl)
        bot.addStretch(1)
        self.msg = QLabel()
        self.msg.setStyleSheet(f"color:{T['accent_hi']}")
        bot.addWidget(self.msg)
        lay.addLayout(bot)

    def _table(self, heads, last_w):
        t = QTableWidget(0, len(heads))
        t.setObjectName("basetbl")
        t.setHorizontalHeaderLabels(heads)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.setSortingEnabled(True)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for k in range(1, len(heads) - 1):
            hh.setSectionResizeMode(k, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(len(heads) - 1, QHeaderView.Fixed)   # колонка кнопки — фиксированная (баг ✕)
        t.setColumnWidth(len(heads) - 1, last_w)
        return t

    def _price(self, it: dict | None) -> tuple[str, float]:
        if not it or it.get("div") is None:
            return "—", -1
        eng = self.app.engine
        return (eng.price_text(it) if eng else f"{it['div']:.2f}d"), float(it["div"])

    def reload(self):
        import snapshot
        meta = load_prices_meta()
        self.items = {it["name"]: it for it in (meta or {}).get("items", []) if it.get("kind") == "unique"}
        self.base = snapshot.load_base()
        thr = int(self.base.get("min_chaos", snapshot.BASE_MIN_CHAOS))
        if self._want_thr == thr:
            self._want_thr = None
        if self._want_thr is None and not self._thr_timer.isActive():
            self.thr.blockSignals(True)
            self.thr.setValue(thr)
            self.thr.blockSignals(False)
        src = snapshot.base_sources(self.base)
        ex = snapshot.excluded_view(self.base, self.items)
        n = len(src)
        self.count_lbl.setText(tr("сейчас в базе {n}", n=plural(n, "уник")))
        self.warn_lbl.setVisible(n > MANY_UNIQUES)
        self._fill(self.tbl, src, removable=True)
        self._fill(self.tbl_ex, ex, removable=False)
        self.tabs.setTabText(0, tr("Уники ({n})", n=n))
        self.tabs.setTabText(1, tr("Исключённые ({n})", n=len(ex)))
        known = set(src) | set(ex) | set(self.base["excluded"])
        comp = QCompleter(sorted(nm for nm in self.items if nm not in known), self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setFilterMode(Qt.MatchContains)
        self.add_edit.setCompleter(comp)
        self._filter_tbl(self.tbl, self.search.text())
        self._filter_tbl(self.tbl_ex, self.search_ex.text())
        if meta:
            fa = datetime.fromisoformat(meta["fetched_at"]).astimezone()
            age = (datetime.now().astimezone() - fa).total_seconds()
            self.date_lbl.setText(tr("Цены: {d} ({ago})", d=f"{fa:%d.%m %H:%M}", ago=ago_text(age)))

    def _fill(self, t: QTableWidget, src: dict, removable: bool):
        t.setSortingEnabled(False)
        t.clearContents()
        t.setRowCount(len(src))
        for row, (n, s) in enumerate(src.items()):
            it = self.items.get(n)
            t.setItem(row, 0, QTableWidgetItem(n))
            t.setItem(row, 1, QTableWidgetItem((it or {}).get("cls") or (it or {}).get("base", "")))
            txt, val = self._price(it)
            pi = _NumItem(txt, val)
            pi.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(row, 2, pi)
            si = QTableWidgetItem(tr(self.SRC.get(s, s)))
            if s == "test":
                si.setForeground(QColor(T["dbg"]))
            t.setItem(row, 3, si)
            if removable:
                b = QPushButton("✕")
                b.setFixedSize(24, 18)
                b.setToolTip(tr("Убрать в исключённые"))
                b.clicked.connect(lambda _=False, name=n: self._edit("exclude", name, tr("«{x}» — в исключённых", x=name)))
            else:
                b = QPushButton(tr("Вернуть"))
                b.setFixedSize(74, 20)
                b.setToolTip(tr("Вернуть в базу"))
                b.clicked.connect(lambda _=False, name=n: self._edit("pin", name, tr("«{x}» — снова в базе", x=name)))
            b.setObjectName("xbtn")
            cw = QWidget()
            cl = QHBoxLayout(cw)
            cl.setContentsMargins(6, 0, 6, 0)
            cl.setSpacing(4)
            cl.addWidget(b)
            if not removable:
                if s == "user":                      # своё — можно удалить совсем; зашитые — нет
                    d = QPushButton("✕")
                    d.setObjectName("xbtn")
                    d.setFixedSize(24, 18)
                    d.setToolTip(tr("Удалить совсем, как будто не добавляли.\nЕсли уник дороже порога — вернётся в базу как «авто»."))
                    d.clicked.connect(lambda _=False, name=n: self._edit("forget", name, tr("«{x}» удалён", x=name)))
                    cl.addWidget(d)
                else:
                    cl.addStretch(1)
            t.setCellWidget(row, 4, cw)
            t.setRowHeight(row, 26)
        t.setSortingEnabled(True)
        t.sortItems(2, Qt.DescendingOrder)

    def _filter(self, text):
        self._filter_tbl(self.tbl, text)

    @staticmethod
    def _filter_tbl(t: QTableWidget, text: str):
        q = text.strip().lower()
        for row in range(t.rowCount()):
            it = t.item(row, 0)
            t.setRowHidden(row, bool(q) and (not it or q not in it.text().lower()))

    def _add_hint(self, text):
        it = self.items.get(text.strip())
        if it:
            txt, _ = self._price(it)
            self.add_info.setText(f"{it['name']} · {it.get('cls') or it.get('base', '')} · {txt}")
        else:
            self.add_info.setText("")

    def _add(self, how: str):
        name = self.add_edit.text().strip()
        match = next((n for n in self.items if n.lower() == name.lower()), None)
        if not match:
            self.msg.setText(tr("Такого уника нет у poe.ninja — выберите из подсказок"))
            return
        self.add_edit.clear()
        self._edit(how, match, tr("«{x}» добавлен (тест)", x=match) if how == "test"
                   else tr("«{x}» добавлен (вручную)", x=match))

    def _edit(self, action: str, name: str, done_text: str):
        import snapshot
        self.msg.setText(tr("Сохраняю…"))
        self._done_text = done_text
        fn = {"exclude": snapshot.exclude, "pin": snapshot.pin, "test": snapshot.add_test,
              "forget": snapshot.forget}[action]
        self.app.base_edit(fn, name)

    def _on_threshold(self):
        import snapshot
        self._thr_timer.stop()
        v = int(self.thr.value())
        cur = int(self.base.get("min_chaos", snapshot.BASE_MIN_CHAOS))
        if v == (self._want_thr if self._want_thr is not None else cur):
            return
        self._want_thr = v
        self.msg.setText(tr("Обновляю базу…"))
        self._done_text = ""
        # правки идут по очереди (App.base_edit); последняя применит самое свежее значение
        self.app.base_edit(lambda _x: snapshot.apply_threshold(self._want_thr if self._want_thr is not None else v), None)

    def icons_progress(self, k: int, n: int):
        self.msg.setText(tr("Скачиваю иконки… {k}/{n}", k=k, n=n))

    def done_edit(self):
        self.msg.setText(getattr(self, "_done_text", ""))


# ---------------- главное окно ----------------
class Bridge(QObject):
    done = Signal(object, object, bool)  # zone, result, проверка сразу после выбора зоны
    failed = Signal(str)
    engine_ready = Signal()
    prices_done = Signal(str, bool, bool)  # сообщение, ошибка?, ручное обновление
    leagues_done = Signal(str)
    progress = Signal(int, int, str)     # шаг, всего, этап
    base_changed = Signal(str)
    base_progress = Signal(int, int)     # скачивание иконок новых уников: k, n
    hotkey = Signal()


class App(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("App")
        self.cfg = load_config()
        lang.set_lang(self.cfg.get("lang"))
        self.engine = None
        self.busy = False
        self._quitting = False
        self.bridge = Bridge()
        self._base_lock = threading.Lock()   # правки базы — по очереди (окно «База свистулек»)
        self.bridge.done.connect(self._on_done)
        self.bridge.failed.connect(lambda m: self._set_alert(tr("Ошибка"), m))
        self.bridge.engine_ready.connect(self._on_engine)
        self.bridge.prices_done.connect(self._on_prices)
        self.bridge.leagues_done.connect(self._on_leagues)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.base_changed.connect(self._on_base_changed)
        self.bridge.base_progress.connect(lambda k, n: self.base_dlg and self.base_dlg.icons_progress(k, n))
        self.bridge.hotkey.connect(self.toggle)
        self._prices_busy = False
        self._progress = None
        self._t_load = 0.0
        self.alert = None                    # (заголовок, текст) — красная ошибка в подсказке
        self.zone_err = None                 # None | "cut" | "notfound" (п. 30, п. 24)
        self.last_scan = None                # строка результата для режима отладки
        self.overlay = Overlay(self)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._poll_hold)
        self._hold_vk, self._held = None, False
        self.shown = False                   # оверлей «включён» (может быть временно скрыт наведением)
        self.hover = QTimer(self)
        self.hover.timeout.connect(self._poll_hover)
        self._show_pos, self._moved, self._hover_state = None, False, None
        self._zone_shown = None
        self.base_dlg = None
        self.perf = PerfLog(self)
        self.setWindowIcon(app_icon())
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.setSizeConstraint(QLayout.SetFixedSize)    # окно растёт и сжимается по содержимому
        self._root = root
        self._build_ui()
        self._build_tray()
        self._register_hotkey()
        self.perf.apply()
        cleanup_live()
        threading.Thread(target=self._load_engine, daemon=True).start()
        self.info_timer = QTimer(self)                 # «N мин назад» и сводка ресурсов
        self.info_timer.timeout.connect(self.refresh)
        self.info_timer.start(30_000)
        QTimer.singleShot(1500, self._first_run_prices)

    # ================= интерфейс =================
    def _build_ui(self):
        self.setWindowTitle(app_title())
        self.body = QWidget()
        self.body.setObjectName("body")
        self.body.setFixedWidth(WIDTH)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)
        self._root.addWidget(self.body)

        self.hint = HintBox()
        lay.addWidget(self.hint)

        row = QHBoxLayout()
        self.zone_btn = QPushButton()
        self.zone_btn.clicked.connect(self.pick_zone)
        row.addWidget(self.zone_btn, 1)
        self.prices_btn = QPushButton(tr("Обновить цены"))
        self.prices_btn.setObjectName("big")
        self.prices_btn.clicked.connect(lambda: self.update_prices(manual=True))
        row.addWidget(self.prices_btn, 1)
        lay.addLayout(row)

        # --- горячая клавиша ---
        g = QGroupBox(tr("Горячая клавиша"))
        gl = QGridLayout(g)
        gl.setHorizontalSpacing(8)
        gl.addWidget(QLabel(tr("Режим:")), 0, 0)
        self.mode = QComboBox()
        self.mode.addItems([tr("Удержание: пока зажата клавиша"), tr("Нажатие: вкл/выкл")])
        self.mode.setCurrentIndex(0 if self.cfg["mode"] == "hold" else 1)
        self.mode.currentIndexChanged.connect(self._on_mode)
        gl.addWidget(self.mode, 0, 1)
        gl.addWidget(QLabel(tr("Клавиша:")), 1, 0)
        kr = QHBoxLayout()
        self.key = KeyField(self._cur_key())
        self.key.allow_combo = self.cfg["mode"] == "toggle"
        self.key.chosen.connect(self._on_key)
        self.key.started.connect(self._key_capture_start)
        self.key.finished.connect(self._key_capture_end)
        kr.addWidget(self.key)
        kr.addSpacing(8)
        kr.addWidget(muted(tr("нажмите нужную клавишу")))
        kr.addStretch(1)
        gl.addLayout(kr, 1, 1)
        gl.setColumnStretch(1, 1)
        lay.addWidget(g)
        lay.addSpacing(6)

        # --- предметы в ритуале ---
        g2 = QGroupBox(tr("Предметы в ритуале"))
        v2 = QVBoxLayout(g2)
        v2.setSpacing(8)
        self.base_btn = QPushButton()
        self.base_btn.setToolTip(tr("Уники, которые ищем в ритуале: посмотреть, добавить, убрать"))
        self.base_btn.clicked.connect(self.open_base_editor)
        v2.addWidget(self.base_btn)
        v2.addSpacing(4)
        gr = QGridLayout()
        gr.setHorizontalSpacing(8)
        gr.setVerticalSpacing(7)
        rst = QToolButton()
        rst.setObjectName("rst")
        rst.setText("↺")
        rst.setFixedSize(34, 20)
        rst.setToolTip(tr("Вернуть цвета по умолчанию"))
        rst.clicked.connect(self._reset_colors)
        gr.addWidget(rst, 0, 0)
        self.swatches = {}
        for i, (key, name) in enumerate([("hero", tr("Супердорогие")), ("divine", tr("Дорогие")),
                                         ("chaos_hi", tr("Обычные")), ("cheap", tr("Дешёвые")),
                                         ("unsure", tr("Омен не опознан (??)"))], start=1):
            sw = Swatch(self.cfg["colors"][key])
            sw.clicked.connect(lambda _=False, k=key: self._pick_color(k))
            self.swatches[key] = sw
            gr.addWidget(sw, i, 0)
            if key == "unsure":
                gr.addWidget(QLabel(name), i, 1, 1, 2)
                continue
            gr.addWidget(QLabel(name), i, 1)
            fr = QHBoxLayout()
            fr.setSpacing(6)
            if key == "hero":
                fr.addWidget(muted(tr("от")))
                self.hero_sp = int_spin(self.cfg["hero_div"])
                self.hero_sp.valueChanged.connect(lambda v: self._set("hero_div", int(v)))
                fr.addWidget(self.hero_sp)
                fr.addWidget(QLabel("div"))
            elif key == "chaos_hi":
                self.mid_lbl = muted()
                fr.addWidget(self.mid_lbl)
            else:
                cfgk = "tier_hi" if key == "divine" else "tier_lo"
                fr.addWidget(muted(tr("от") if key == "divine" else tr("меньше")))
                sp = int_spin(self.cfg[cfgk][0])
                un = QComboBox()
                un.addItems(["div", "chaos", "ex"])
                un.setCurrentText(self.cfg[cfgk][1])
                un.setFixedWidth(76)
                sp.valueChanged.connect(self._on_tiers)
                un.currentTextChanged.connect(self._on_tiers)
                fr.addWidget(sp)
                fr.addWidget(un)
                setattr(self, cfgk + "_w", (sp, un))
                if key == "cheap":
                    fr.addSpacing(8)
                    cb = QCheckBox(tr("показывать"))
                    cb.setChecked(bool(self.cfg.get("show_cheap", True)))
                    cb.toggled.connect(lambda v: self._set("show_cheap", v))
                    fr.addWidget(cb)
            fr.addStretch(1)
            gr.addLayout(fr, i, 2)
        gr.setColumnStretch(2, 1)
        v2.addLayout(gr)
        lay.addWidget(g2)

        # --- настройки (свёрнуты по умолчанию) ---
        self.more = QToolButton()
        self.more.setObjectName("more")
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.clicked.connect(self._toggle_settings)
        lay.addWidget(self.more)
        self.more_box = QWidget()
        self.more_box.setObjectName("morebox")
        mb = QVBoxLayout(self.more_box)
        mb.setContentsMargins(0, 0, 0, 0)
        mb.setSpacing(8)
        g4 = QGroupBox(tr("Прозрачность"))
        g4l = QGridLayout(g4)
        g4l.addWidget(QLabel(tr("Оверлей:")), 0, 0)
        self.op = QSlider(Qt.Horizontal)
        self.op.setRange(10, 100)
        self.op.setValue(int(self.cfg["opacity"]))
        self.op_lbl = QLabel(f"{self.cfg['opacity']}%")
        self.op.valueChanged.connect(self._on_opacity)
        g4l.addWidget(self.op, 0, 1)
        g4l.addWidget(self.op_lbl, 0, 2)
        g4l.addWidget(QLabel(tr("При наведении на предмет:")), 1, 0)
        self.hop = QSlider(Qt.Horizontal)
        self.hop.setRange(0, 100)
        self.hop.setValue(int(self.cfg["hover_pct"]))
        self.hop.setToolTip(tr("Прозрачность подписей, пока курсор над предметом: 100% — не меняется, 0% — прячутся"))
        self.hop_lbl = QLabel(f"{self.cfg['hover_pct']}%")
        self.hop.valueChanged.connect(self._on_hover_pct)
        g4l.addWidget(self.hop, 1, 1)
        g4l.addWidget(self.hop_lbl, 1, 2)
        for lb in (self.op_lbl, self.hop_lbl):
            lb.setFixedWidth(40)
        mb.addWidget(g4)
        g5 = QGroupBox(tr("Прочее"))
        g5l = QGridLayout(g5)
        g5l.setHorizontalSpacing(8)
        g5l.addWidget(QLabel(tr("Лига:")), 0, 0)
        self.league_cb = QComboBox()
        self.league_cb.currentIndexChanged.connect(self._on_league_pick)
        g5l.addWidget(self.league_cb, 0, 1)
        self.leagues_btn = QPushButton(tr("Обновить"))
        self.leagues_btn.setToolTip(tr("Обновить список лиг с poe.ninja"))
        self.leagues_btn.clicked.connect(self.update_leagues)
        g5l.addWidget(self.leagues_btn, 0, 2)
        g5l.addWidget(QLabel(tr("Цены меньше 1 div писать в:")), 1, 0, 1, 2)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.seg_group = QButtonGroup(g5)
        for unit in ("chaos", "ex"):
            b = QPushButton(unit)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(self.cfg.get("small_unit", "chaos") == unit)
            b.clicked.connect(lambda _=False, u=unit: self._on_small_unit(u))
            self.seg_group.addButton(b)
            seg.addWidget(b)
        g5l.addLayout(seg, 1, 2)
        g5l.setColumnStretch(1, 1)
        mb.addWidget(g5)
        lay.addWidget(self.more_box)
        self._fill_leagues()

        # --- отладка (только --debug) ---
        if DEBUG:
            gd = QGroupBox(tr("Отладка"))
            gd.setObjectName("dbg")
            gdl = QGridLayout(gd)
            gdl.setHorizontalSpacing(8)
            gdl.setVerticalSpacing(5)
            br = QGridLayout()
            br.setHorizontalSpacing(6)
            br.setVerticalSpacing(6)
            for k, (text, tip, fn) in enumerate((
                    (tr("Показать зону"), "", self.show_zone),
                    (tr("Снимок с ценами"), tr("Последний снимок зоны: чистый и с ценами поверх — в debug/shots.\n"
                                               "Оверлей скрыт от скриншотеров Windows, поэтому дорисовываем сами."),
                     self.save_price_shot),
                    (tr("Папка снимков"), tr("Открыть папку снимков"), lambda: open_folder(LIVE)),
                    (tr("Папка логов"), tr("Открыть папку логов"), lambda: open_folder(LOGS)))):
                b = QPushButton(text)
                if tip:
                    b.setToolTip(tip)
                b.clicked.connect(fn)
                br.addWidget(b, k // 2, k % 2)
            gdl.addLayout(br, 0, 0, 1, 2)
            for i, (key, label) in enumerate((("debug_grid", tr("Показывать сетку")),
                                              ("debug_time", tr("Показывать время скана")),
                                              ("save_captures", tr("Сохранять снимки с ритуалом в debug/captures ({n} дней)",
                                                                   n=LIVE_KEEP_DAYS)))):
                cb = QCheckBox(label)
                cb.setChecked(bool(self.cfg.get(key)))
                cb.toggled.connect(lambda v, k=key: self._set(k, v))
                gdl.addWidget(cb, i + 1, 0, 1, 2)
            cb = QCheckBox(tr("Писать лог ресурсов (debug/logs/)"))
            cb.setToolTip(tr("Раз в минуту, только пока запущена игра: память, процессор, объекты, сканы"))
            cb.setChecked(bool(self.cfg.get("perf_log")))
            cb.toggled.connect(self._on_perf_toggle)
            gdl.addWidget(cb, 4, 0)
            self.perf_lbl = muted()
            gdl.addWidget(self.perf_lbl, 4, 1, Qt.AlignRight)
            lay.addWidget(gd)

        # --- строка состояния ---
        st = QFrame()
        st.setObjectName("statusbar")
        sh = QHBoxLayout(st)
        sh.setContentsMargins(12, 6, 10, 7)
        sv = QVBoxLayout()
        sv.setSpacing(2)
        self.st_prices = QLabel()
        self.st_prices.setTextFormat(Qt.RichText)
        sv.addWidget(self.st_prices)
        self.st_scan = QLabel()
        if DEBUG:
            sv.addWidget(self.st_scan)
        sh.addLayout(sv, 1)
        gh = QToolButton()
        gh.setObjectName("ghbtn")
        gh.setIcon(QIcon(github_pixmap(16)))
        gh.setIconSize(QSize(16, 16))
        gh.setCursor(Qt.PointingHandCursor)
        gh.setToolTip(tr("Открыть страницу программы на GitHub"))
        gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_URL)))
        sh.addWidget(gh, 0, Qt.AlignVCenter)
        lb = QToolButton()
        lb.setObjectName("langbtn")
        lb.setText(lang.current().upper() + " ▾")
        lb.setToolTip("Язык / Language")
        lb.setCursor(Qt.PointingHandCursor)
        lb.clicked.connect(lambda: self._lang_menu(lb))
        sh.addWidget(lb, 0, Qt.AlignVCenter)
        self._root.addWidget(st)
        self.statusbar = st

        self._apply_settings_open()
        self.refresh()

    def _rebuild_ui(self):
        """Смена языка: окно собирается заново, настройки и состояние сохраняются."""
        for w in (self.body, self.statusbar):
            self._root.removeWidget(w)
            w.deleteLater()
        self._build_ui()
        self._build_tray_menu()
        self.tray.setToolTip(app_title())
        if self.base_dlg:
            was = self.base_dlg.isVisible()
            self.base_dlg.close()
            self.base_dlg.deleteLater()
            self.base_dlg = None
            if was:
                self.open_base_editor()

    def _lang_menu(self, btn: QToolButton):
        m = QMenu(self)
        for code, name in (("ru", "RU — Русский"), ("en", "EN — English")):
            a = m.addAction(("✓  " if code == lang.current() else "     ") + name)
            a.triggered.connect(lambda _=False, c=code: self._set_lang(c))
        sz = m.sizeHint()
        m.exec(btn.mapToGlobal(QPoint(btn.width() - sz.width(), -sz.height() - 2)))

    def _set_lang(self, code: str):
        if code == lang.current():
            return
        self.cfg["lang"] = code
        save_config(self.cfg)
        lang.set_lang(code)
        self._rebuild_ui()

    def _apply_settings_open(self):
        on = bool(self.cfg.get("settings_open"))
        self.more.setText(("▾ " if on else "▸ ") + tr("Настройки"))
        self.more_box.setVisible(on)

    def _toggle_settings(self):
        self.cfg["settings_open"] = not self.cfg.get("settings_open")
        save_config(self.cfg)
        self._apply_settings_open()

    # ================= состояние окна =================
    def refresh(self):
        """Перерисовать подсказку, кнопки и строку состояния по текущему состоянию."""
        meta = load_prices_meta()
        stale, when, age = False, "", 0.0
        if meta:
            fa = datetime.fromisoformat(meta["fetched_at"]).astimezone()
            age = (datetime.now().astimezone() - fa).total_seconds()
            stale = age > STALE_H * 3600
            when = f"{fa:%d.%m %H:%M}"
        self._refresh_hint(meta, stale, when, age)
        self._refresh_buttons(meta, stale)
        self._refresh_status(meta, stale, when, age)
        if DEBUG and hasattr(self, "perf_lbl"):
            self.perf_lbl.setText(self.perf.summary())

    def _refresh_hint(self, meta, stale, when, age):
        m, g = T["muted"], T["accent_hi"]
        zone = bool(self.cfg.get("zone"))
        key = f"<b>{self._cur_key()}</b>"
        how = (tr("Зажмите {k} в окне ритуала — цены появятся поверх предметов.", k=key) if self.cfg["mode"] == "hold"
               else tr("Нажмите {k} в окне ритуала — цены появятся поверх предметов; ещё раз — спрячутся.", k=key))
        h = self.hint
        busy = self._prices_busy
        if not zone or not meta:
            s1 = tr("1. Зона выбрана") if zone else tr("1. Выберите зону")
            s2 = (tr("2. Цены скачаны") if meta and not busy else
                  tr("2. Цены скачиваются…") if busy else tr("2. Скачайте цены"))
            cur = 1 if not zone else 2
            parts = []
            for i, s in enumerate((s1, s2, tr("3. Готово")), start=1):
                parts.append(f"<span style='color:{g}'><b>{s}</b></span>" if i == cur
                             else f"<span style='color:{m}'>{s}</span>")
            top = f"<span style='color:{m}'> — </span>".join(parts)
            if not zone:
                text = tr("Откройте окно ритуала в игре и нажмите <b>«Выбрать зону»</b> — выделите всю сетку ритуала, "
                          "не обрезая крайние клетки.")
            elif busy:
                text = tr("Скачиваю цены с poe.ninja, около 30 секунд.")
            else:
                text = tr("Нажмите <b>«Обновить цены»</b> — цены скачаются с poe.ninja, около 30 секунд.")
            h.set("ok", top, text)
        elif busy:
            h.set("ok", f"<span style='color:{g}'><b>" + tr("Обновляю цены…") + "</b></span>",
                  tr("Скачиваю цены с poe.ninja, около 30 секунд. Оверлей работает со старыми ценами."))
        elif self.zone_err or self.alert:
            c = T["err"]
            if self.zone_err == "cut":
                top = tr("✕ Зона обрезает край окна ритуала")
                text = tr("Крайние клетки срезаны — предметы в них могут не найтись. Нажмите "
                          "<b>«Выбрать зону заново»</b> и выделите сетку с запасом.")
            elif self.zone_err == "notfound":
                top = tr("✕ Окно ритуала не найдено в зоне")
                text = tr("Откройте окно ритуала в игре и нажмите <b>«Выбрать зону заново»</b>. "
                          "Выделите всю сетку ритуала.")
            else:
                top, text = "✕ " + self.alert[0], self.alert[1]
            h.set("err", f"<span style='color:{c}'><b>{top}</b></span>", text)
        elif stale:
            h.set("warn", f"<span style='color:{T['warn']}'><b>" + tr("⚠ Цены устарели") + "</b></span>",
                  tr("Цены от {d} ({ago}). Нажмите <b>«Обновить цены»</b>.", d=when, ago=ago_text(age)))
        else:
            top = (f"<span style='color:{m}'>" + tr("1. Зона выбрана") + " — " + tr("2. Цены скачаны") + " — </span>"
                   f"<span style='color:{g}'><b>" + tr("3. Готово") + "</b></span>")
            h.set("ok", top, how)
        if busy and self._progress:
            step, total, text = self._progress
            sec = time.perf_counter() - self._t_load
            h.bar.setRange(0, total)
            h.bar.setValue(step)
            h.bar.setFormat(tr("{t} — {a} из {b} · {s} с", t=tr(text), a=step, b=total, s=f"{sec:.0f}"))
        elif busy:
            h.bar.setRange(0, 0)
            h.bar.setFormat(tr("Цены с poe.ninja…"))
        h.bar.setVisible(busy)

    def _refresh_buttons(self, meta, stale):
        zone = bool(self.cfg.get("zone"))
        if not zone or self.zone_err:
            self.zone_btn.setText(tr("Выбрать зону заново") if self.zone_err else tr("Выбрать зону"))
            self.zone_btn.setStyleSheet(theme.zone_bad_style())
            self.zone_btn.setToolTip(tr("Выделите всю сетку окна ритуала"))
        else:
            self.zone_btn.setText("✓ " + tr("Зона выбрана"))
            self.zone_btn.setStyleSheet(theme.zone_ok_style())
            self.zone_btn.setToolTip(tr("Выбрать зону заново"))
        self.prices_btn.setEnabled(not self._prices_busy)
        st = "true" if stale and not self._prices_busy else "false"
        if self.prices_btn.property("stale") != st:
            self.prices_btn.setProperty("stale", st)
            self.prices_btn.style().unpolish(self.prices_btn)
            self.prices_btn.style().polish(self.prices_btn)
        for w in (self.leagues_btn, self.league_cb):
            w.setEnabled(not self._prices_busy)
        if meta:
            import snapshot
            b = snapshot.load_base()
            n = len(snapshot.base_names(b))
            thr = int(b.get("min_chaos", snapshot.BASE_MIN_CHAOS))
            self.base_btn.setText(tr("База свистулек") + "   " + tr("({n}, дороже {c} chaos)", n=plural(n, "уник"), c=thr))
            self.base_btn.setEnabled(True)
        else:
            self.base_btn.setText(tr("База свистулек") + "   " + tr("(появится после загрузки цен)"))
            self.base_btn.setEnabled(False)
        hi, lo = self.cfg["tier_hi"], self.cfg["tier_lo"]
        self.mid_lbl.setText(tr("от {a} {u1} до {b} {u2}", a=lo[0], u1=lo[1], b=hi[0], u2=hi[1]))

    def _refresh_status(self, meta, stale, when, age):
        if not meta:
            self.st_prices.setText(tr("Цен ещё нет"))
        else:
            ago = ago_text(age)
            if stale:
                ago = f"<span style='color:{T['warn']}'><b>" + ago + " — " + tr("обновите") + "</b></span>"
            rate = ""
            cpd, epd = meta.get("chaos_per_div"), meta.get("exalted_per_div")
            if cpd:
                rate = f" · 1 div = {cpd:.1f}c" + (f" = {epd:.0f}ex" if epd else "")
            self.st_prices.setText(tr("Цены: {d} ({ago})", d=when, ago=ago) + rate)
        self.st_scan.setText(self.last_scan or tr("Сканов ещё не было"))

    def _set_alert(self, title: str, text: str):
        self.alert = (title, text)
        self.refresh()

    def _clear_alert(self):
        if self.alert:
            self.alert = None
            self.refresh()

    def _set(self, k, v):
        self.cfg[k] = v
        save_config(self.cfg)
        self.overlay.update()

    # ================= пороги, цвета, прозрачность =================
    def _on_tiers(self, *_):
        for cfgk in ("tier_hi", "tier_lo"):
            sp, un = getattr(self, cfgk + "_w")
            self.cfg[cfgk] = [int(sp.value()), un.currentText()]
        save_config(self.cfg)
        self._apply_tiers()
        self.overlay.update()
        self.refresh()

    def _apply_tiers(self):
        if self.engine:
            hi, lo = self.cfg["tier_hi"], self.cfg["tier_lo"]
            self.engine.set_tiers(float(hi[0]), hi[1], float(lo[0]), lo[1])
            self.engine.small_unit = self.cfg.get("small_unit", "chaos")

    def _on_small_unit(self, unit):
        self.cfg["small_unit"] = unit
        save_config(self.cfg)
        self._apply_tiers()
        self.overlay.update()

    def _on_opacity(self, v):
        self.cfg["opacity"] = int(v)
        self.op_lbl.setText(f"{v}%")
        save_config(self.cfg)
        if self.overlay.isVisible() and self._hover_state is None:
            self.overlay.setWindowOpacity(v / 100)

    def _on_hover_pct(self, v):
        self.cfg["hover_pct"] = int(v)
        self.hop_lbl.setText(f"{v}%")
        save_config(self.cfg)

    def _pick_color(self, key):
        sw = self.swatches[key]
        pp = PalettePopup(self.cfg["colors"][key], self)
        pp.picked.connect(lambda c, k=key: self._set_color(k, c))
        pp.adjustSize()
        pp.move(sw.mapToGlobal(QPoint(0, sw.height() + 3)))
        pp.show()

    def _set_color(self, key, c):
        self.cfg["colors"][key] = c
        save_config(self.cfg)
        self.swatches[key].set_color(c)
        self.overlay.update()

    def _reset_colors(self):
        if not message(self, tr("Вернуть цвета по умолчанию?"), ask=True):
            return
        self.cfg["colors"] = dict(DEFAULTS["colors"])
        save_config(self.cfg)
        for k, sw in self.swatches.items():
            sw.set_color(self.cfg["colors"][k])
        self.overlay.update()

    # ================= клавиша =================
    def _cur_key(self) -> str:
        return self.cfg["hold_key"] if self.cfg["mode"] == "hold" else self.cfg["hotkey"]

    def _on_mode(self, idx):
        self.cfg["mode"] = "hold" if idx == 0 else "toggle"
        save_config(self.cfg)
        self.key.allow_combo = self.cfg["mode"] == "toggle"
        self.key.setText(self._cur_key())
        self.hide_overlay()
        self._register_hotkey()
        self.refresh()

    def _key_capture_start(self):
        # пока ждём клавишу, своя горячая клавиша не должна перехватывать нажатие
        user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID)
        self.poll.stop()

    def _key_capture_end(self):
        QTimer.singleShot(0, self._register_hotkey)

    def _on_key(self, text: str):
        if self.cfg["mode"] == "hold":
            if not hold_vk(text):
                return
            self.cfg["hold_key"] = text
        else:
            if not parse_hotkey(text):
                return
            self.cfg["hotkey"] = text
        save_config(self.cfg)
        self._register_hotkey()
        self.refresh()

    def _register_hotkey(self):
        hwnd = int(self.winId())
        user32.UnregisterHotKey(hwnd, HOTKEY_ID)
        bad = tr("Клавиша не подходит")
        if self.cfg["mode"] == "hold":
            self._hold_vk = hold_vk(self.cfg["hold_key"])
            self._held = False
            if not self._hold_vk:
                self._set_alert(bad, tr("Непонятная клавиша «{k}». Нажмите на поле клавиши и выберите другую.",
                                        k=self.cfg["hold_key"]))
            elif self.alert and self.alert[0] == bad:
                self._clear_alert()
            self.poll.start(30)
            return
        self.poll.stop()
        parsed = parse_hotkey(self.cfg["hotkey"])
        ok = parsed and user32.RegisterHotKey(hwnd, HOTKEY_ID, parsed[0] | MOD_NOREPEAT, parsed[1])
        if not ok:
            self._set_alert(bad, tr("Не удалось занять клавишу «{k}» — её уже использует другая программа. "
                                    "Нажмите на поле клавиши и выберите другую.", k=self.cfg["hotkey"]))
        elif self.alert and self.alert[0] == bad:
            self._clear_alert()

    # ================= зона =================
    def show_zone(self):
        if not self.cfg.get("zone"):
            return
        self._zone_shown = ZoneFrame(self.cfg["zone"])
        self._zone_shown.show()
        make_click_through(self._zone_shown)
        QTimer.singleShot(2000, self._zone_shown.close)

    def pick_zone(self):
        self.hide()
        self.hide_overlay()
        QTimer.singleShot(250, self._show_selector)

    def _show_selector(self):
        self.sel = ZoneSelector()
        self.sel.chosen.connect(self._zone_chosen)
        self.sel.cancelled.connect(self.show_settings)
        self.sel.setAttribute(Qt.WA_DeleteOnClose)
        self.sel.show()
        self.sel.activateWindow()

    def _zone_chosen(self, zone):
        self.cfg["zone"] = zone
        self.cfg["grid"] = None
        save_config(self.cfg)
        if self.engine:
            self.engine.grid = None
        self.zone_err = None
        # проверка сразу после выбора: виден ли ритуал и не срезан ли край (п. 24, п. 30).
        # Снимок — когда затемнение выбора зоны уже исчезло, а окно настроек ещё не показано.
        QTimer.singleShot(300, self._check_zone)

    def _check_zone(self):
        if self.engine and not self.busy:
            self.busy = True
            threading.Thread(target=self._scan, args=(list(self.cfg["zone"]), True), daemon=True).start()
        else:
            self.show_settings()
            self.refresh()

    # ================= движок =================
    def _load_engine(self):
        try:
            import snapshot
            from engine import Engine
            if (ROOT / "data" / "prices.json").exists():
                snapshot.sync_base()           # пометки «в базе» под режим: тестовые — только в отладке
            eng = Engine()
            g, z = self.cfg.get("grid"), self.cfg.get("zone")
            if g and z and tuple(g[4:6]) == (z[2], z[3]):
                eng.grid = tuple(g)            # сетка уже найдена раньше для этой зоны
                eng._prepare((g[0] + g[2]) / 2)
            else:
                eng._prepare(70.0)             # прогрев под типичный размер клетки
            self.engine = eng
            self._apply_tiers()
            self.bridge.engine_ready.emit()
        except FileNotFoundError:
            pass                               # цен ещё нет — движок создастся после загрузки
        except Exception as e:
            self.bridge.failed.emit(tr("движок: {e}", e=e))

    def _on_engine(self):
        self.refresh()

    # ================= лиги =================
    def _trade_league(self) -> str | None:
        import snapshot
        return snapshot.trade_league(snapshot.load_leagues())

    def _league(self) -> str | None:
        """Выбранная лига: явный выбор пользователя или текущая торговая."""
        return self.cfg.get("league") or self._trade_league()

    def _fill_leagues(self):
        import snapshot
        names = [l["name"] for l in snapshot.load_leagues()]
        cur = self._league()
        if not names:
            meta = load_prices_meta()
            cur = cur or (meta or {}).get("league")
            names = [cur] if cur else []
        if cur and cur not in names:
            names.insert(0, cur)
        trade = self._trade_league()
        self.league_cb.blockSignals(True)
        self.league_cb.clear()
        for n in names:
            self.league_cb.addItem(n + ("  " + tr("(текущая)") if n == trade else ""), n)
        if cur in names:
            self.league_cb.setCurrentIndex(names.index(cur))
        self.league_cb.blockSignals(False)

    def _on_league_pick(self, idx):
        name = self.league_cb.itemData(idx)
        cur = self._league()
        if not name or name == cur:
            return
        trade = self._trade_league()
        if name != trade:
            if not message(self, tr("Перекачать цены для лиги «{n}»?\n\nЭкономика там другая, чем в текущей торговой лиге. "
                                    "База уников при этом не меняется.", n=name), title=tr("Смена лиги"), ask=True):
                self._fill_leagues()          # откатываем выбор
                return
        self._set("league", None if name == trade else name)
        self._fill_leagues()
        self.update_prices()

    def update_leagues(self):
        self.leagues_btn.setEnabled(False)

        def work():
            try:
                import snapshot
                snapshot.fetch_leagues()
                self.bridge.leagues_done.emit("")
            except Exception as e:
                self.bridge.leagues_done.emit(tr("Не удалось скачать список лиг: {e}", e=e))
        threading.Thread(target=work, daemon=True).start()

    def _on_leagues(self, err):
        self.leagues_btn.setEnabled(True)
        if err:
            self._set_alert(tr("Список лиг"), err)
        self._fill_leagues()

    # ================= цены =================
    def _first_run_prices(self):
        """Цены сами качаем только при первом запуске, когда их нет совсем.
        Дальше — только кнопкой (устаревшие подсвечиваются в окне)."""
        if not (ROOT / "data" / "prices.json").exists():
            self.update_prices(manual=False)

    def update_prices(self, manual: bool = True):
        if self._prices_busy:
            return
        self._prices_busy = True
        self._progress = None
        self._t_load = time.perf_counter()
        league = self.cfg.get("league")      # None — текущая торговая, её определит snapshot
        self.refresh()

        def work():
            try:
                import snapshot
                snapshot.main(league, log=lambda m: None,
                              progress=lambda a, b, t: self.bridge.progress.emit(a, b, t))
                self._reload_engine()
                self.bridge.prices_done.emit("", False, manual)
            except Exception as e:
                self.bridge.prices_done.emit(tr("Не удалось обновить цены: {e}", e=e), True, manual)
        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, step, total, text):
        self._progress = (step, total, text)
        self.refresh()

    def _reload_engine(self):
        """Новый Engine по текущему prices.json (сетка сохраняется). Вызывать из рабочего потока."""
        from engine import Engine
        eng = Engine()
        if self.engine and self.engine.grid:
            eng.grid = self.engine.grid
            eng._prepare((eng.grid[0] + eng.grid[2]) / 2)
        else:
            eng._prepare(70.0)
        self.engine = eng
        self._apply_tiers()

    def _on_prices(self, msg, failed, manual):
        self._prices_busy = False
        self._progress = None
        if failed:
            self._set_alert(tr("Цены не обновились"), msg)
            if manual:
                message(self, msg, kind="warn")
        elif self.alert and self.alert[0] == tr("Цены не обновились"):
            self.alert = None
        self._fill_leagues()
        self.refresh()
        if self.base_dlg and self.base_dlg.isVisible():
            self.base_dlg.reload()

    # ================= база свистулек =================
    def open_base_editor(self):
        if not self.base_dlg:
            self.base_dlg = BaseEditor(self)
        self.base_dlg.reload()
        self.base_dlg.show()
        self.base_dlg.tbl.setFocus()
        theme.dark_titlebar(self.base_dlg)
        self.base_dlg.raise_()
        self.base_dlg.activateWindow()

    def base_edit(self, fn, arg):
        """Правка базы из редактора: в фоне (может понадобиться иконка), затем новый Engine."""
        def work():
            with self._base_lock:              # правки по очереди: два потока не пишут базу разом
                try:
                    import snapshot
                    fn(arg)
                    snapshot.sync_base(progress=lambda k, n: self.bridge.base_progress.emit(k, n))
                    self._reload_engine()
                    self.bridge.base_changed.emit("")
                except Exception as e:
                    self.bridge.base_changed.emit(tr("Ошибка: {e}", e=e))
        threading.Thread(target=work, daemon=True).start()

    def _on_base_changed(self, err):
        self.refresh()
        if self.base_dlg:
            self.base_dlg.reload()
            if err:
                self.base_dlg.msg.setText(err)
            else:
                self.base_dlg.done_edit()

    # ================= лог ресурсов =================
    def _on_perf_toggle(self, v):
        self._set("perf_log", v)
        self.perf.apply()
        self.refresh()

    # ================= трей =================
    def _build_tray(self):
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(app_title())
        self._build_tray_menu()
        self.tray.activated.connect(
            lambda reason: self.show_settings() if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
            else None)
        self.tray.show()
        self._tray_hint = False

    def _build_tray_menu(self):
        m = QMenu()
        a1 = QAction(tr("Настройки"), self)
        a1.triggered.connect(self.show_settings)
        a2 = QAction(tr("Обновить цены"), self)
        a2.triggered.connect(lambda: self.update_prices(manual=True))
        a3 = QAction(tr("Выход"), self)
        a3.triggered.connect(self.quit_app)
        for a in (a1, a2):
            m.addAction(a)
        m.addSeparator()
        m.addAction(a3)
        self._tray_menu = m
        if hasattr(self, "tray"):
            self.tray.setContextMenu(m)

    def show_settings(self):
        self.showNormal()
        theme.dark_titlebar(self)
        self.raise_()
        self.activateWindow()

    def _to_tray(self):
        self.hide()
        if not self._tray_hint:
            self._tray_hint = True
            self.tray.showMessage(APP_NAME, tr("Оверлей работает в трее. Выход — правый клик по значку."),
                                  QSystemTrayIcon.Information, 3000)

    def changeEvent(self, e):
        if e.type() == e.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self._to_tray)
        super().changeEvent(e)

    def quit_app(self):
        self._quitting = True
        self.close()

    # ================= скан =================
    def _poll_hold(self):
        if not self._hold_vk:
            return
        down = key_down(self._hold_vk) and not key_down(0x09)   # Alt+Tab не считаем
        if down and not self._held:
            self._held = True
            if game_in_foreground():
                self.start_scan()
        elif not down and self._held:
            self._held = False
            self.hide_overlay()

    def toggle(self):
        if self.shown:
            self.hide_overlay()
            return
        self.start_scan()

    def hide_overlay(self):
        self.shown = False
        self.hover.stop()
        self._hover_state = None
        self.overlay.hide()

    def _poll_hover(self):
        res, zone = self.overlay.result, self.cfg.get("zone")
        pct = int(self.cfg.get("hover_pct", 100))
        if not self.shown or not res or not zone or pct >= 100:
            return
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        pos = (pt.x, pt.y)
        if not self._moved:
            if pos == self._show_pos:
                return          # мышь не двигалась с момента показа — не трогаем
            self._moved = True
        x, y = pos[0] - zone[0], pos[1] - zone[1]
        rects = list(res.occupied) + [ch.rect for ch in res.chase]
        over = any(rx <= x < rx + rw and ry <= y < ry + rh for rx, ry, rw, rh in rects)
        want = ("hide" if pct <= 0 else "dim") if over else None
        if want == self._hover_state:
            return
        self._hover_state = want
        if want == "hide":
            self.overlay.hide()
        elif want == "dim":
            self.overlay.setWindowOpacity(pct / 100 * self.cfg["opacity"] / 100)
            self.overlay.show()
        else:
            self.overlay.setWindowOpacity(self.cfg["opacity"] / 100)
            self.overlay.show()

    def start_scan(self):
        if self.busy or not self.engine:
            return
        zone = self.cfg.get("zone")
        if not zone:
            self.show_settings()
            return
        self.busy = True
        threading.Thread(target=self._scan, args=(list(zone), False), daemon=True).start()

    def _scan(self, zone, check=False):
        try:
            l, t, w, h = zone
            with mss.mss() as sct:
                shot = sct.grab({"left": l, "top": t, "width": w, "height": h})
            img = np.ascontiguousarray(np.array(shot)[..., :3])
            res = self.engine.scan(img)
            if res.present:
                self._last_shot = (img, res)                       # для «Снимок с ценами» (отладка)
            if res.present and dbg(self.cfg, "save_captures"):    # только снимки с ритуалом
                LIVE.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(LIVE / f"live-{datetime.now():%Y-%m-%d-%H%M%S}.png"), img)
                cleanup_live()
            self.bridge.done.emit(zone, res, check)
        except Exception:
            self.bridge.failed.emit(traceback.format_exc(limit=2))
            if check:
                self.bridge.done.emit(zone, None, True)
        finally:
            self.busy = False

    def save_price_shot(self):
        """Отладка: последний снимок зоны — чистый и с ценами поверх (оверлей скрыт от скриншотеров
        Windows, WDA_EXCLUDEFROMCAPTURE, поэтому рисуем его на снимок сами тем же paintEvent)."""
        shot = getattr(self, "_last_shot", None)
        if not shot:
            message(self, tr("Снимка пока нет: откройте окно ритуала и зажмите клавишу — потом нажмите ещё раз."))
            return
        img, res = shot
        h, w = img.shape[:2]
        SHOTS.mkdir(parents=True, exist_ok=True)
        stem = SHOTS / f"shot-{datetime.now():%Y-%m-%d-%H%M%S}"
        cv2.imwrite(f"{stem}-clean.png", img)
        rgb = np.ascontiguousarray(img[..., ::-1])
        qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        ov = self.overlay
        old = (ov.result, ov.dpr, ov.size())
        ov.result, ov.dpr = res, 1.0
        ov.resize(w, h)
        p = QPainter(qimg)
        ov.render(p, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        p.end()
        ov.result, ov.dpr = old[0], old[1]
        ov.resize(old[2])
        qimg.save(f"{stem}-prices.png")
        open_folder(SHOTS)

    def _scan_line(self, res) -> str:
        t = f"{datetime.now():%H:%M}"
        if not res.present:
            return tr("{t} · ритуала в зоне нет · {ms} мс", t=t, ms=f"{res.ms:.0f}")
        unsure = sum(1 for c in res.cells if c.status == "unsure")
        s = tr("{t} · ритуал найден · {o}, {u}", t=t, o=plural(len(res.cells), "омен"),
               u=plural(len(res.chase), "свистулька"))
        if unsure:
            s += tr(", {n} под вопросом", n=unsure)
        if res.cut:
            s += tr(" · край срезан")
        return s + f" · {res.ms:.0f} " + tr("мс")

    def _on_done(self, zone, res, check):
        if res is None:                                    # проверка зоны упала
            self.show_settings()
            return
        self.perf.scan(res)
        self.last_scan = self._scan_line(res)
        if check:                                          # сразу после выбора зоны
            self.zone_err = "notfound" if not res.present else ("cut" if res.cut else None)
            if res.present and self.engine.grid:
                self.cfg["grid"] = [float(v) for v in self.engine.grid]
                save_config(self.cfg)
            self.show_settings()
            self.refresh()
            return
        if res.present:                                    # обычный скан без ритуала — молча (п. 24)
            self.zone_err = "cut" if res.cut else None
            if self.engine.grid and list(self.engine.grid) != self.cfg.get("grid"):
                self.cfg["grid"] = [float(v) for v in self.engine.grid]
                save_config(self.cfg)
        self.refresh()
        if self.cfg["mode"] == "hold" and not self._held:
            return   # клавишу уже отпустили, пока шёл скан
        if not res.present or (not res.cells and not res.chase):
            return
        self.overlay.show_result(zone, res)
        self.shown = True
        self._hover_state = None
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self._show_pos, self._moved = (pt.x, pt.y), False
        self.hover.start(30)

    def closeEvent(self, e):
        if not self._quitting:            # крестик окна — прячем в трей, оверлей работает
            e.ignore()
            self._to_tray()
            return
        user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID)
        self.perf.stop()
        self.tray.hide()
        self.overlay.close()
        if self.base_dlg:
            self.base_dlg.close()
        QApplication.quit()


# ---------------- одна копия программы (п. 31) ----------------
def _instance_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    return APP_ID + "-" + hashlib.sha1(user.encode("utf-8")).hexdigest()[:8]


def already_running() -> bool:
    """Вторая копия: попросить первую показать окно настроек и выйти.
    Отладка поверх обычной копии — сообщение (обе ловили бы одну клавишу)."""
    sock = QLocalSocket()
    sock.connectToServer(_instance_name())
    if not sock.waitForConnected(300):
        return False
    sock.write(b"show")
    sock.flush()
    mode = b""
    if sock.waitForReadyRead(1000):
        mode = bytes(sock.readAll())
    sock.disconnectFromServer()
    if DEBUG and mode != b"debug":
        message(None, tr("Программа уже запущена — закройте её через трей → Выход."))
    return True


def listen_instance(w: App) -> QLocalServer:
    name = _instance_name()
    QLocalServer.removeServer(name)          # «зависшее» имя после аварийного выхода
    srv = QLocalServer(w)
    srv.listen(name)

    def on_conn():
        c = srv.nextPendingConnection()
        if not c:
            return
        c.waitForReadyRead(500)
        c.readAll()
        c.write(b"debug" if DEBUG else b"normal")
        c.flush()
        c.disconnected.connect(c.deleteLater)
        w.show_settings()
    srv.newConnection.connect(on_conn)
    return srv


def main():
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)   # игра всегда главнее
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)   # своя иконка на панели задач
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)      # окно прячется в трей
    theme.register_fonts()
    app.setStyleSheet(theme.qss())
    lang.set_lang(load_config().get("lang"))
    if already_running():
        return
    import snapshot
    snapshot.INCLUDE_TEST = DEBUG             # тестовые уники ищутся только в отладке (п. 22)
    w = App()
    w._srv = listen_instance(w)
    filt = HotkeyFilter(lambda: w.bridge.hotkey.emit())
    app.installNativeEventFilter(filt)
    w.show()
    theme.dark_titlebar(w)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
