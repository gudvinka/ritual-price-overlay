"""Быстрое ядро распознавания для оверлея.

Та же логика, что в recognize_test.py (эталон для проверки), но:
- эталоны готовятся один раз при создании Engine;
- сравнение векторами (матричное умножение) на уменьшенных копиях;
- ищем только в клетках найденной сетки.

Использование:
    eng = Engine()                 # грузит data/prices.json и иконки
    res = eng.scan(bgr_image)      # bgr_image: numpy BGR снимок зоны
    res.cells / res.chase / res.grid / res.ms
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent   # в exe — папка рядом с exe
NAVY = (50, 18, 15)  # BGR фон ячейки с предметом

# --- параметры (подобраны на tests/screenshots/ritual-*.png, см. INSTRUCTIONS.md) ---
CELL_SCALE = 0.5          # омены/идолы сравниваем на половинном разрешении
INNER_FRAC = 0.70         # центральная часть ячейки
CELL_SHIFT = 3            # допуск сдвига ± (в уменьшенных пикселях)
CHASE_SCALE = 0.25        # уники — на четвертном разрешении
CHASE_SIZES = (0.92, 0.95, 0.98, 1.01, 1.04)
CHASE_SHIFT = 2
COARSE_PX = 12           # грубый отсев уников: пикселей на клетку (8 — плохо разделяет при 40 униках)
COARSE_THR = 0.65         # порог грубого отсева (настоящие ≥ 0.78 на тестовых скриншотах)
COARSE_THR_1x1 = 0.55     # для 1×1 ниже: «прозрачные» иконки амулетов в уменьшенном виде дают 0.60–0.66
EMPTY_V = 28              # средняя яркость пустой ячейки ниже этого
GRID_MIN = 3.0            # «чёткость сетки»: окно ритуала 4.3–13.8, обычная карта 1.2–1.8
GRID_COLS, GRID_ROWS = 12, 10   # сетка окна ритуала (на всех 17 скриншотах 12×10)
CUT_PX = 1.0              # сетка начинается левее/выше края зоны больше чем на столько — край срезан (п. 30)


@dataclass
class Cell:
    r: int
    c: int
    rect: tuple[int, int, int, int]   # x, y, w, h в пикселях снимка
    item: dict | None                 # распознанный предмет или None
    score: float
    status: str                       # "ok" | "family" | "unsure"
    alt: dict | None = None           # второй кандидат (для family/unsure)
    shape: float = 0.0                # оценка только по форме


@dataclass
class Chase:
    item: dict
    rect: tuple[int, int, int, int]
    score: float


@dataclass
class ScanResult:
    cells: list[Cell] = field(default_factory=list)
    chase: list[Chase] = field(default_factory=list)
    grid: tuple[float, float, float, float] | None = None  # pitch_x, off_x, pitch_y, off_y
    ms: float = 0.0
    present: bool = True          # видна ли сетка ритуала в зоне
    cut: bool = False             # зона обрезает край сетки ритуала (п. 30)
    strength: float = 0.0         # чёткость сетки
    occupied: list = field(default_factory=list)   # прямоугольники всех непустых клеток


# ---------------- вспомогательное ----------------
def _family(name: str) -> str | None:
    for side in ("Sinistral ", "Dextral "):
        if side in name:
            return name.replace(side, "")
    return None


EDGE_FRAC = 0.10          # полоса по краю эталона вне сравнения (рамка отложенных; замер 2026-12-22: +0.02 в среднем, Axe 0.83→0.93)
GREY_SAT_FRAC = 0.05      # серый предмет (не хватает трибьюта): доля насыщенных пикселей ниже этого.
                          # Замер 2026-12-22: серый Berek's Grip 0.0, цветные уники 0.24–0.35 (5-й процентиль)
GREY_MIN_BRIGHT = 0.15    # и в клетке есть рисунок: доля светлых пикселей не меньше этого.
                          # Замер: серый Berek's Grip 0.42, ложная почти пустая клетка (Blackflame 0.80) 0.009


def _edge(mk: np.ndarray) -> None:
    """Обнулить маску в полосе EDGE_FRAC по краям: у отложенных там золотая рамка игры."""
    h, w = mk.shape[:2]
    e = int(round(min(h, w) * EDGE_FRAC))
    if e > 0:
        mk[:e, :] = 0
        mk[-e:, :] = 0
        mk[:, :e] = 0
        mk[:, -e:] = 0


def _gray3(bgr: np.ndarray) -> np.ndarray:
    """Оттенки серого в трёх одинаковых каналах — чтобы сравнивать теми же векторами и масками."""
    g = cv2.cvtColor(np.ascontiguousarray(bgr, dtype=np.uint8), cv2.COLOR_BGR2GRAY)
    return np.repeat(g[..., None], 3, axis=2)


def region_grey(img: np.ndarray, x: int, y: int, w: int, h: int) -> bool:
    """Предмет нарисован серым: игра так рисует предметы, на которые не хватает трибьюта.
    Тогда цвет иконки не сравнить — сравниваем в оттенках серого."""
    H, W = img.shape[:2]
    m = int(min(w, h) * 0.15)
    reg = img[max(0, y + m):min(H, y + h - m), max(0, x + m):min(W, x + w - m)]
    if reg.size == 0:
        return False
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    bright = hsv[..., 2] > 50
    nb = int(bright.sum())
    if nb < GREY_MIN_BRIGHT * bright.size:
        return False                     # почти пустая тёмная клетка (линия, искра) — не серый предмет
    return float(((hsv[..., 1] > 70) & bright).sum()) / nb < GREY_SAT_FRAC


def _norm_rows(m: np.ndarray, mask_flat: np.ndarray) -> np.ndarray:
    """Строки -> (x - mean) по маске, нормированы на 1. Маскированные = 0."""
    m = m.astype(np.float32)
    k = mask_flat.astype(bool)
    mu = m[:, k].mean(axis=1, keepdims=True)
    m = (m - mu) * mask_flat[None, :]
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1
    return m / n


def _scores(P: np.ndarray, T: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Нормированная корреляция патчей P (n×D) с эталонами T (k×D, уже центрированы/нормированы
    и обнулены вне маски). Центрирование патча по маске не нужно для числителя:
    сумма эталона по маске = 0. Знаменатель — дисперсия патча по маске."""
    P = P.astype(np.float32, copy=False)
    n = float(mask.sum())
    s1 = P @ mask
    s2 = (P * P) @ mask
    var = np.maximum(s2 - s1 * s1 / n, 1e-6)
    return (P @ T.T) / np.sqrt(var)[:, None]


def _glow_hist(bgr: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 1] > 90) & (hsv[..., 2] > 90)).astype(np.uint8) * 255
    h = cv2.calcHist([hsv], [0], m, [30], [0, 180])
    s = h.sum()
    return h / s if s > 0 else h


def _color_sim(a: np.ndarray, b: np.ndarray) -> float:
    if a.sum() == 0 or b.sum() == 0:
        return 0.5
    return float(np.minimum(a, b).sum())


def _icon_on(path: Path, bg=NAVY) -> np.ndarray:
    im = Image.open(path).convert("RGBA")
    base = Image.new("RGBA", im.size, (bg[2], bg[1], bg[0], 255))
    base.alpha_composite(im)
    return cv2.cvtColor(np.array(base.convert("RGB")), cv2.COLOR_RGB2BGR)


CORNER_MIN = 0.15         # доля оранжевого/жёлтого в углу области предмета (настоящие 0.20–0.37, ложные 0–0.10)


def _corner_frac(hsv: np.ndarray, x0: int, y0: int, k: int) -> float | None:
    """Доля оранжево-жёлтых пикселей в квадрате k×k; None — угол за краем снимка."""
    H, W = hsv.shape[:2]
    if x0 < 0 or y0 < 0 or x0 + k > W or y0 + k > H:
        return None
    reg = hsv[y0:y0 + k, x0:x0 + k]
    m = (reg[..., 0] >= 5) & (reg[..., 0] <= 25) & (reg[..., 1] > 120) & (reg[..., 2] > 80)   # v>80: и тусклая золотая рамка отложенных
    return float(m.mean())


def item_corners_ok(hsv: np.ndarray, rect: tuple[int, int, int, int], px: float) -> bool:
    """У предметов от двух клеток в окне ритуала оранжевые уголки в левом верхнем и правом нижнем
    углу (у отложенных — золотая рамка). Рамка, режущая чужой предмет, их не имеет.
    У предметов 1×1 уголков нет (проверено 2026-12-22) — для них проверка пропускается."""
    x, y, w, h = rect
    if w < px * 1.5 and h < px * 1.5:
        return True     # у предметов 1×1 (кольца, амулеты, чармы, самоцветы) уголков нет — не проверяем
    k = max(4, int(px * 0.16))
    for f in (_corner_frac(hsv, x, y, k), _corner_frac(hsv, x + w - k, y + h - k, k)):
        if f is not None and f < CORNER_MIN:
            return False
    return True


def grid_profile(gray: np.ndarray, axis: int) -> np.ndarray:
    g = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1 if axis == 1 else 0, 0 if axis == 1 else 1, ksize=3))
    return g.mean(axis=0 if axis == 1 else 1)


def find_grid(prof: np.ndarray, pmin: float, pmax: float, step: float = 0.1):
    """Шаг и смещение сетки по профилю градиента (векторно). Возвращает (оценка, шаг, смещение)."""
    size = len(prof)
    best = (-1.0, 0.0, 0.0)
    for pitch in np.arange(pmin, pmax, step):
        n = int(size // pitch)
        if n < 2:
            continue
        offs = np.arange(0, pitch, 0.5)
        idx = (offs[:, None] + pitch * np.arange(n + 1)[None, :]).round().astype(int)
        valid = idx < size
        vals = np.where(valid, prof[np.clip(idx, 0, size - 1)], 0).sum(1) / valid.sum(1)
        i = int(vals.argmax())
        if vals[i] > best[0]:
            best = (float(vals[i]), float(pitch), float(offs[i]))
    return best


def grid_strength(gray: np.ndarray, px: float, ox: float, py: float, oy: float) -> float:
    """Насколько ярко выражены линии сетки на своих местах (во сколько раз сильнее медианы)."""
    out = []
    for prof, p, o in ((grid_profile(gray, 1), px, ox), (grid_profile(gray, 0), py, oy)):
        n = int((len(prof) - o) // p) + 1
        idx = (o + p * np.arange(n)).round().astype(int)
        idx = idx[(idx >= 1) & (idx < len(prof) - 1)]
        if len(idx) < 3:
            return 0.0
        v = np.maximum(np.maximum(prof[idx - 1], prof[idx]), prof[idx + 1])
        out.append(float(v.mean() / (np.median(prof) + 1e-6)))
    return min(out)


def detect_grid(gray: np.ndarray):
    """Клетки квадратные: грубо ищем шаг по X, потом уточняем общий шаг по обеим осям."""
    prx, pry = grid_profile(gray, 1), grid_profile(gray, 0)
    _, p0, _ = find_grid(prx, 40, 110, 0.2)
    best = None
    for p in np.arange(p0 - 1.0, p0 + 1.0, 0.05):
        sx, _, ox = find_grid(prx, p, p + 0.01, 1)
        sy, _, oy = find_grid(pry, p, p + 0.01, 1)
        if best is None or sx + sy > best[0]:
            best = (sx + sy, float(p), ox, oy)
    _, p, ox, oy = best
    return p, ox, p, oy


def grid_cut(px: float, ox: float, py: float, oy: float, W: int, H: int) -> bool:
    """Зона обрезает сетку ритуала: левая/верхняя линия сетки за краем зоны или в зону не влезают
    все 12×10 клеток (правый/нижний край срезан). Крайние клетки тогда видны не целиком (п. 30)."""
    if ox < -CUT_PX or oy < -CUT_PX:
        return True
    return (W - ox) / px < GRID_COLS - 0.03 or (H - oy) / py < GRID_ROWS - 0.03


# ---------------- движок ----------------
class Engine:
    def __init__(self, cell_px: float | None = None, chaos_hi: float = 4.0):
        data = json.loads((ROOT / "data" / "prices.json").read_text(encoding="utf-8"))
        self.cpd = data["chaos_per_div"]
        self.epd = data.get("exalted_per_div")     # экзальтов за divine (может не быть в старом снимке)
        self.small_unit = "chaos"                  # в чём показывать цены < 1 div: chaos | ex
        self.fetched_at = data.get("fetched_at")
        # пороги уровней, в chaos: дорогие ≥ hi, дешёвые < lo, между ними — обычные
        self.hi_chaos = 1.0 * self.cpd
        self.lo_chaos = chaos_hi
        self._items = [it for it in data["items"] if it.get("icon")]
        self._cell_px = None
        self.grid = None
        if cell_px:
            self._prepare(cell_px)

    # --- подготовка эталонов под размер клетки ---
    def _prepare(self, cell_px: float):
        if self._cell_px and abs(self._cell_px - cell_px) < 0.5:
            return
        self._cell_px = cell_px
        cs = int(round(cell_px * CELL_SCALE))
        inner = int(cs * INNER_FRAC)
        a = (cs - inner) // 2
        self._cs, self._inner, self._a = cs, inner, a
        m = np.ones((cs, cs), np.float32)
        q = int(cs * 0.30)
        m[:q, :q] = 0                      # цифра стака
        b = int(cs * 0.40)
        m[cs - b:, cs - b:] = 0            # значок отложенного
        m = m[a:a + inner, a:a + inner]
        self._mask = np.repeat(m[..., None], 3, axis=2).reshape(-1).astype(np.float32)

        small, self._small_items, self._small_hist = [], [], []
        full_cs = int(round(cell_px))
        for it in self._items:
            if it.get("kind") == "unique":
                continue
            ic = _icon_on(ROOT / it["icon"])
            t = cv2.GaussianBlur(cv2.resize(ic, (cs, cs), interpolation=cv2.INTER_AREA), (3, 3), 0)[a:a + inner, a:a + inner]
            small.append(t.reshape(-1))
            self._small_items.append(it)
            tf = cv2.resize(ic, (full_cs, full_cs), interpolation=cv2.INTER_AREA)
            A, I = (full_cs - int(full_cs * INNER_FRAC)) // 2, int(full_cs * INNER_FRAC)
            self._small_hist.append(_glow_hist(tf[A:A + I, A:A + I]))
        self._T = _norm_rows(np.array(small), self._mask)

        # свистульки — уники из базы (uniques_base.json); одна запись на имя
        self._chase = []
        seen = {}
        for it in self._items:
            if it.get("kind") == "unique" and it.get("in_base"):
                if it["name"] not in seen or (seen[it["name"]].get("runemastered") and not it.get("runemastered")):
                    seen[it["name"]] = it
        self._coarse = []
        for it in seen.values():
            im = Image.open(ROOT / it["icon"]).convert("RGBA")
            cw_, ch_ = it["w"] * COARSE_PX, it["h"] * COARSE_PX
            arr = np.array(im.resize((cw_, ch_), Image.BOX))
            mk = (arr[..., 3] > 128).astype(np.float32)
            mk[int(ch_ * 0.7):, int(cw_ * 0.7):] = 0
            _edge(mk)
            mflat = np.repeat(mk[..., None], 3, axis=2).reshape(-1)
            tb = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2BGR)
            self._coarse.append((it["name"], it, _norm_rows(tb.reshape(1, -1), mflat)[0], mflat,
                                 _norm_rows(_gray3(tb).reshape(1, -1), mflat)[0]))
            for sz in CHASE_SIZES:
                W = max(4, int(round(it["w"] * cell_px * sz * CHASE_SCALE)))
                H = max(4, int(round(it["h"] * cell_px * sz * CHASE_SCALE)))
                arr = np.array(im.resize((W, H), Image.LANCZOS))
                t = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2BGR)
                mk = (arr[..., 3] > 128).astype(np.float32)
                mk[int(H * 0.7):, int(W * 0.7):] = 0
                _edge(mk)
                mflat = np.repeat(mk[..., None], 3, axis=2).reshape(-1).astype(np.float32)
                vec = _norm_rows(t.reshape(1, -1), mflat)[0]
                vec_g = _norm_rows(_gray3(t).reshape(1, -1), mflat)[0]   # для серых предметов
                self._chase.append((it, sz, W, H, vec, mflat, vec_g))

    # --- снимок -> результат ---
    def scan(self, img: np.ndarray, thr: float = 0.86, unsure: float = 0.86,
             chase_thr: float = 0.80, regrid: bool = False) -> ScanResult:
        t0 = time.perf_counter()
        res = ScanResult()
        H, W = img.shape[:2]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if regrid or self.grid is None or self.grid[4:] != (W, H):
            # клетка ~4.9% высоты экрана; ищем в широком диапазоне
            px, ox, py, oy = detect_grid(gray)
            ox, oy = ox % px, oy % py
            if ox > px * 0.85:   # сетка начинается чуть левее/выше края зоны
                ox -= px
            if oy > py * 0.85:
                oy -= py
            res.strength = grid_strength(gray, px, ox, py, oy)
            if res.strength < GRID_MIN:
                # в зоне нет окна ритуала — сетку не запоминаем, ничего не сканируем
                res.present = False
                res.ms = (time.perf_counter() - t0) * 1000
                return res
            self.grid = (px, ox, py, oy, W, H)
        else:
            res.strength = grid_strength(gray, *self.grid[:4])
            if res.strength < GRID_MIN:
                res.present = False
                res.ms = (time.perf_counter() - t0) * 1000
                return res
        px, ox, py, oy = self.grid[:4]
        res.grid = (px, ox, py, oy)
        res.cut = grid_cut(px, ox, py, oy, W, H)
        self._prepare((px + py) / 2)
        cs, inner, a, S = self._cs, self._inner, self._a, CELL_SHIFT

        small = cv2.resize(img, None, fx=CELL_SCALE, fy=CELL_SCALE, interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (3, 3), 0)   # гасим анимированные искры
        hsv_v = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[..., 2]

        cols = int((W - ox + px * 0.15) // px)
        rows = int((H - oy + py * 0.15) // py)
        nonempty = []
        for r in range(rows):
            for c in range(cols):
                x0, y0 = int(round(ox + c * px)), int(round(oy + r * py))
                cw = int(round(px))
                reg = hsv_v[max(0, y0):y0 + cw, max(0, x0):x0 + cw]
                if reg.size == 0 or reg.mean() < EMPTY_V:
                    continue
                nonempty.append((r, c, x0, y0))
                res.occupied.append((x0, y0, cw, cw))

        self.t_prep = (time.perf_counter() - t0) * 1000
        # --- омены и идолы: векторно ---
        if nonempty:
            pad = S + 2
            sp = cv2.copyMakeBorder(small, pad, pad, pad, pad, cv2.BORDER_REPLICATE).astype(np.float32)
            win = 2 * S + 1
            patches, owners = [], []
            for i, (r, c, x0, y0) in enumerate(nonempty):
                sx = int(round(x0 * CELL_SCALE)) + a - S + pad
                sy = int(round(y0 * CELL_SCALE)) + a - S + pad
                reg = sp[sy:sy + inner + 2 * S, sx:sx + inner + 2 * S]
                if reg.shape[0] < inner + 2 * S or reg.shape[1] < inner + 2 * S:
                    continue
                v = np.lib.stride_tricks.sliding_window_view(reg, (inner, inner, 3))
                patches.append(v.reshape(win * win, -1))
                owners += [i] * (win * win)
            sc = _scores(np.concatenate(patches), self._T, self._mask)   # (патчи × эталоны)
            owners = np.array(owners)[:, None]
            for i, (r, c, x0, y0) in enumerate(nonempty):
                sel = np.where(owners[:, 0] == i)[0]
                if not len(sel):
                    continue
                block = sc[sel]                          # сдвиги × эталоны
                best_per_t = block.max(0)
                order = np.argsort(-best_per_t)
                b1 = float(best_per_t[order[0]])
                if b1 < unsure:
                    continue                             # кусок большого предмета — не трогаем
                # перерасчёт близких по форме кандидатов с учётом цвета свечения
                close = [j for j in order[:6] if b1 - best_per_t[j] < 0.06]
                cw = int(round(px))
                A, I = (cw - int(cw * INNER_FRAC)) // 2, int(cw * INNER_FRAC)
                ph = _glow_hist(img[max(0, y0 + A):y0 + A + I, max(0, x0 + A):x0 + A + I])
                comb = sorted(((float(best_per_t[j]) + 0.3 * _color_sim(ph, self._small_hist[j]) - 0.15, j)
                               for j in close), reverse=True)
                if len(comb) == 1:
                    comb.append((float(best_per_t[order[1]]) + 0.3 * 0.5 - 0.15, int(order[1])))
                s1, j1 = comb[0]
                s2, j2 = comb[1]
                it1, it2 = self._small_items[j1], self._small_items[j2]
                status = "ok"
                fam = _family(it1["name"])
                if fam and _family(it2["name"]) == fam and s1 - s2 < 0.05:
                    status = "family"
                elif s1 - s2 < 0.05 or b1 < thr:
                    status = "unsure"
                res.cells.append(Cell(r, c, (x0, y0, cw, cw), it1, min(1.0, s1), status, it2, b1))

        self.t_cells = (time.perf_counter() - t0) * 1000
        # --- чейз-уники: только от якорей непустых клеток ---
        if self._chase and nonempty:
            q = cv2.resize(img, None, fx=CHASE_SCALE, fy=CHASE_SCALE, interpolation=cv2.INTER_AREA)
            hits = []
            pad = CHASE_SHIFT + 2
            qp = cv2.copyMakeBorder(q, pad, pad, pad + 40, pad + 40, cv2.BORDER_CONSTANT, value=0).astype(np.float32)
            qp_g = cv2.copyMakeBorder(_gray3(q), pad, pad, pad + 40, pad + 40, cv2.BORDER_CONSTANT, value=0).astype(np.float32)
            grey = {}                    # (r, c, w, h) -> предмет серый (сравнение без цвета)

            def is_grey(r, c, x0, y0, w_, h_):
                k = (r, c, w_, h_)
                if k not in grey:
                    grey[k] = region_grey(img, int(x0), int(y0), int(round(w_ * px)), int(round(h_ * py)))
                return grey[k]
            occupied = {(r, c) for (r, c, _, _) in nonempty}
            omen_cells = {(cl.r, cl.c) for cl in res.cells}
            win = 2 * CHASE_SHIFT + 1
            # стадия 1: грубо, без сдвигов — какие (уник, якорь) вообще похожи.
            # Снимок уменьшаем один раз до COARSE_PX на клетку, патчи режем срезами
            # и считаем группами по размеру предмета (w×h): одна выборка на группу.
            cand = {}
            sx, sy = COARSE_PX / px, COARSE_PX / py
            cpad = COARSE_PX * 2
            small = cv2.copyMakeBorder(
                cv2.resize(img, None, fx=sx, fy=sy, interpolation=cv2.INTER_AREA),
                cpad, cpad, cpad, cpad, cv2.BORDER_CONSTANT, value=0)
            small_g = _gray3(small)
            groups = {}
            for name, it, vec, mflat, vec_g in self._coarse:
                groups.setdefault((it["w"], it["h"]), []).append((name, vec, mflat, vec_g))
            for (w_, h_), tmpls in groups.items():
                cw_, ch_ = w_ * COARSE_PX, h_ * COARSE_PX
                batch = {False: ([], []), True: ([], [])}     # цветные / серые якоря
                for (r, c, x0, y0) in nonempty:
                    cells_of = [(r + i, c + j) for i in range(h_) for j in range(w_)]
                    if any(k not in occupied or k in omen_cells for k in cells_of):
                        continue
                    g = is_grey(r, c, x0, y0, w_, h_)
                    src = small_g if g else small
                    pats, locs = batch[g]
                    xs, ys = int(round(x0 * sx)) + cpad, int(round(y0 * sy)) + cpad
                    # сдвиг ±1 px уменьшенного снимка: на 8 px/клетку оценка к нему чувствительна
                    ok = True
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            t = src[ys + dy:ys + dy + ch_, xs + dx:xs + dx + cw_]
                            if t.shape[:2] != (ch_, cw_):
                                ok = False
                                break
                            pats.append(t.reshape(-1))
                        if not ok:
                            break
                    if not ok:
                        del pats[len(locs) * 9:]
                        continue
                    locs.append((r, c))
                for g, (pats, locs) in batch.items():
                    if not pats:
                        continue
                    P = np.array(pats, np.float32)
                    for name, vec, mflat, vec_g in tmpls:
                        s = _scores(P, (vec_g if g else vec)[None, :], mflat)[:, 0].reshape(len(locs), 9).max(1)
                        for k in np.where(s >= (COARSE_THR_1x1 if (w_, h_) == (1, 1) else COARSE_THR))[0]:
                            cand[(name, *locs[k])] = float(s[k])
            self.coarse_n = len(cand)
            self.coarse = cand
            # стадия 2: точно, только по кандидатам
            self.grey_cells = {k[:2] for k, v in grey.items() if v}
            for it, sz, tw, th, vec, mflat, vec_g in self._chase:
                batch = {False: ([], []), True: ([], [])}
                for (r, c, x0, y0) in nonempty:
                    if (it["name"], r, c) not in cand:
                        continue
                    g = grey.get((r, c, it["w"], it["h"]), False)
                    # предмет нарисован по центру своей области w×h, чуть мельче
                    cx = int(round((x0 + it["w"] * px * (1 - sz) / 2) * CHASE_SCALE)) - CHASE_SHIFT + pad + 40
                    cy = int(round((y0 + it["h"] * py * (1 - sz) / 2) * CHASE_SCALE)) - CHASE_SHIFT + pad
                    reg = (qp_g if g else qp)[cy:cy + th + 2 * CHASE_SHIFT, cx:cx + tw + 2 * CHASE_SHIFT]
                    if reg.shape[0] < th + 2 * CHASE_SHIFT or reg.shape[1] < tw + 2 * CHASE_SHIFT:
                        continue
                    v = np.lib.stride_tricks.sliding_window_view(reg, (th, tw, 3))
                    batch[g][0].append(v.reshape(win * win, -1))
                    batch[g][1].append((r, c, x0, y0))
                for g, (pats, locs) in batch.items():
                    if not pats:
                        continue
                    s = _scores(np.concatenate(pats), (vec_g if g else vec)[None, :], mflat)[:, 0].reshape(len(locs), -1).max(1)
                    for k in np.where(s >= chase_thr)[0]:
                        r, c, x0, y0 = locs[k]
                        hits.append((float(s[k]), it, (x0, y0, int(round(it["w"] * px)), int(round(it["h"] * py)))))
            hits.sort(key=lambda z: -z[0])
            hsv_full = cv2.cvtColor(img, cv2.COLOR_BGR2HSV) if hits else None
            self.rejected = []
            for sc_, it, rect in hits:
                if not item_corners_ok(hsv_full, rect, px):
                    self.rejected.append((it["name"], rect, sc_))   # рамка режет чужой предмет
                    continue
                if all(not (ch.item["name"] == it["name"] and ch.rect[:2] == rect[:2]) for ch in res.chase) and \
                        all(abs(rect[0] - ch.rect[0]) > px * 0.5 or abs(rect[1] - ch.rect[1]) > py * 0.5
                            for ch in res.chase):
                    res.chase.append(Chase(it, rect, sc_))
            # клетки, накрытые чейз-уником, не подписываем как омены
            if res.chase:
                def inside(cell):
                    x, y = cell.rect[0] + 2, cell.rect[1] + 2
                    return any(ch.rect[0] <= x < ch.rect[0] + ch.rect[2] and ch.rect[1] <= y < ch.rect[1] + ch.rect[3]
                               for ch in res.chase)
                res.cells = [c for c in res.cells if not inside(c)]

        res.ms = (time.perf_counter() - t0) * 1000
        return res

    # --- оформление цены ---
    def price_text(self, it: dict) -> str:
        if it.get("div") is None:
            return "??"                    # цены у poe.ninja нет (п. 24)
        d = it.get("div") or 0
        if d >= 1:
            return f"{d:.1f}d" if d < 10 else f"{d:.0f}d"
        if self.small_unit == "ex" and self.epd:
            e = d * self.epd
            return f"{e:.0f}ex" if e >= 10 else (f"{e:.1f}ex" if e >= 0.1 else "<0.1ex")
        c = d * self.cpd
        return f"{c:.1f}c" if c >= 0.1 else "<0.1c"

    def to_chaos(self, v: float, unit: str) -> float:
        """Перевод суммы из div / chaos / ex в chaos по курсу снимка."""
        if unit == "div":
            return v * self.cpd
        if unit == "ex":
            return v * self.cpd / self.epd if self.epd else v
        return v

    def set_tiers(self, hi: float, hi_unit: str, lo: float, lo_unit: str) -> None:
        self.hi_chaos = self.to_chaos(hi, hi_unit)
        self.lo_chaos = self.to_chaos(lo, lo_unit)

    def tier(self, it: dict) -> str:
        """'divine' = дорогие, 'chaos_hi' = обычные, 'cheap' = дешёвые (ключи цветов в конфиге);
        'unsure' — цены нет (белая плашка «??», п. 24)."""
        if it.get("div") is None:
            return "unsure"
        c = (it.get("div") or 0) * self.cpd
        if c >= self.hi_chaos:
            return "divine"
        return "chaos_hi" if c >= self.lo_chaos else "cheap"
