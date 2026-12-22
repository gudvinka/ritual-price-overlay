"""Проверка распознавания оменов и идолов на скриншотах из tests/screenshots/.

Запуск:  python recognize_test.py [--frac 0.6] [--thr 0.55]
Результат: debug/recognize/<имя>.png — скриншот с подписями, сводка в консоли.
Только для отладки, это ещё не оверлей.
"""
import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
TEMP = ROOT / "tests" / "screenshots"
OUT = ROOT / "debug" / "recognize"
COLS, ROWS = 12, 10
NAVY = (50, 18, 15)  # BGR фон ячейки с предметом (≈ тёмно-синий)


# ---------- сетка ----------
def find_grid(gray: np.ndarray, n: int, axis: int):
    """Ищем шаг и смещение сетки по линиям между ячейками."""
    g = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1 if axis == 1 else 0, 0 if axis == 1 else 1, ksize=3))
    prof = g.mean(axis=0 if axis == 1 else 1)
    size = len(prof)
    best = (-1, 0, 0)
    for pitch in np.arange(size / (n + 0.6), size / (n - 0.2), 0.1):
        for off in np.arange(0, pitch, 0.5):
            idx = (off + pitch * np.arange(n + 1)).round().astype(int)
            idx = idx[idx < size]
            if len(idx) < n:
                continue
            s = prof[idx].sum() / len(idx)
            if s > best[0]:
                best = (s, pitch, off)
    return best[1], best[2]


# ---------- эталоны ----------
def load_refs(cell: int):
    data = json.loads((ROOT / "data" / "prices.json").read_text(encoding="utf-8"))
    refs = []
    for it in data["items"]:
        if it.get("kind") == "unique" or not it.get("icon"):
            continue  # уники ищем отдельно (find_chase)
        p = ROOT / it["icon"]
        if not p.exists():
            continue
        im = Image.open(p).convert("RGBA")
        bg = Image.new("RGBA", im.size, (NAVY[2], NAVY[1], NAVY[0], 255))
        bg.alpha_composite(im)
        arr = cv2.cvtColor(np.array(bg.convert("RGB")), cv2.COLOR_RGB2BGR)
        arr = cv2.resize(arr, (cell, cell), interpolation=cv2.INTER_AREA)
        refs.append((it, arr))
    return refs, data["chaos_per_div"]


def mask_for(size: int) -> np.ndarray:
    """Маска: убираем цифру стака (левый верх) и значок отложенного (правый низ)."""
    m = np.full((size, size), 255, np.uint8)
    q = int(size * 0.30)
    m[:q, :q] = 0
    b = int(size * 0.40)
    m[size - b:, size - b:] = 0
    return m


def glow_hist(bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Гистограмма оттенка ярких насыщенных пикселей — цвет «свечения» омена."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 1] > 90) & (hsv[..., 2] > 90)).astype(np.uint8) * 255
    m = cv2.bitwise_and(m, mask)
    h = cv2.calcHist([hsv], [0], m, [30], [0, 180])
    total = h.sum()
    return h / total if total > 0 else h


def color_sim(a: np.ndarray, b: np.ndarray) -> float:
    if a.sum() == 0 or b.sum() == 0:
        return 0.5  # нет свечения — нейтрально
    return float(np.minimum(a, b).sum())  # пересечение гистограмм 0..1


def family(name: str) -> str | None:
    for side in ("Sinistral ", "Dextral "):
        if side in name:
            return name.replace(side, "")
    return None


def short(name: str) -> str:
    return name.replace("Omen of the ", "").replace("Omen of ", "").replace("Idol of ", "Idol ")


def fmt_price(it, cpd) -> str:
    d = it["div"] or 0
    if d >= 1:
        return f"{d:.1f}d"
    c = d * cpd
    return f"{c:.1f}c" if c >= 0.1 else "<0.1c"


def color_of(it, cpd):
    d = it["div"] or 0
    if d >= 1:
        return (255, 110, 50)
    return (255, 215, 60) if d * cpd >= 4 else (165, 165, 165)


# ---------- чейз-уники ----------
UNIQUE_SCALES = (0.92, 0.94, 0.96, 0.98, 1.0, 1.02, 1.04)


def load_chase(cell: int, k: int):
    data = json.loads((ROOT / "data" / "prices.json").read_text(encoding="utf-8"))
    seen = {}
    for it in data["items"]:
        if it.get("in_base") and it.get("icon"):
            # цена: обычная версия (не Runemastered), у неё больше объём
            if it["name"] not in seen or (seen[it["name"]]["runemastered"] and not it["runemastered"]):
                seen[it["name"]] = it
    out = []
    for it in seen.values():
        ic = Image.open(ROOT / it["icon"]).convert("RGBA")
        variants = []
        for sc in UNIQUE_SCALES:
            W, H = int(it["w"] * cell * sc), int(it["h"] * cell * sc)
            a = np.array(ic.resize((W, H), Image.LANCZOS))
            t = cv2.cvtColor(a[..., :3], cv2.COLOR_RGB2BGR)
            if k:
                t = cv2.GaussianBlur(t, (k, k), 0)
            m = (a[..., 3] > 128).astype(np.uint8) * 255
            m[int(H * 0.7):, int(W * 0.7):] = 0  # угол со значком отложенного
            variants.append((t, m))
        out.append((it, variants))
    return out


def find_chase(img, chase, thr):
    """Все вхождения каждого чейз-уника выше порога (дубликаты тоже)."""
    hits, miss = [], 0.0
    for it, variants in chase:
        cands, it_miss = [], 0.0
        for t, m in variants:
            if img.shape[0] < t.shape[0] or img.shape[1] < t.shape[1]:
                continue
            r = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED, mask=m)
            r = np.nan_to_num(r, nan=-1, posinf=-1, neginf=-1)
            ys, xs = np.where(r >= thr)
            cands += [(float(r[y, x]), (int(x), int(y)), t.shape[:2]) for y, x in zip(ys, xs)]
            below = r[r < thr]
            if below.size:
                it_miss = max(it_miss, float(below.max()))
        # подавление соседей: из точек, перекрывающих один и тот же предмет, оставляем лучшую
        cands.sort(key=lambda z: -z[0])
        kept = []
        for sc, (x, y), (h, w) in cands:
            if all(abs(x - kx) > w * 0.5 or abs(y - ky) > h * 0.5 for _, (kx, ky), _ in kept):
                kept.append((sc, (x, y), (h, w)))
        hits += [(sc, it, loc, hw) for sc, loc, hw in kept]
        if not kept:  # «лучший не-чейз» считаем только по уникам, которых на экране нет
            miss = max(miss, it_miss)
    return hits, miss


# ---------- основной проход ----------
def process(path: Path, frac: float, thr: float, font, fsmall, blur: int = 0):
    img = cv2.imread(str(path))
    raw = img.copy()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    px, ox = find_grid(gray, COLS, axis=1)
    py, oy = find_grid(gray, ROWS, axis=0)
    # первая линия сетки должна быть у самого края: смещение на целую клетку = сдвиг на колонку
    while ox > px * 0.5:
        ox -= px
    while oy > py * 0.5:
        oy -= py
    cell = int(round((px + py) / 2))
    refs, cpd = load_refs(cell)

    # центральная часть эталона и маска
    inner = int(cell * frac)
    a = (cell - inner) // 2
    tmask = mask_for(cell)[a:a + inner, a:a + inner]
    if blur:
        k = blur * 2 + 1
        img = cv2.GaussianBlur(img, (k, k), 0)
        refs = [(it, cv2.GaussianBlur(r, (k, k), 0)) for it, r in refs]
    tmpls = [(it, r[a:a + inner, a:a + inner]) for it, r in refs]
    chase = load_chase(cell, blur * 2 + 1 if blur else 0)
    chase_hits, chase_miss_max = find_chase(img, chase, 0.80)
    thist = {it["id"]: glow_hist(t, tmask) for it, t in tmpls}

    results = []
    t0 = time.perf_counter()
    for r in range(ROWS):
        for c in range(COLS):
            x0, y0 = max(0, int(round(ox + c * px))), max(0, int(round(oy + r * py)))
            crop = img[y0:y0 + cell, x0:x0 + cell]
            if crop.shape[0] < cell or crop.shape[1] < cell:
                continue
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            if hsv[..., 2].mean() < 28:  # пустая ячейка
                continue
            # окно поиска чуть больше эталона: допуск ±4 px на неточность сетки
            s = 4
            win = img[max(0, y0 + a - s):y0 + a + inner + s, max(0, x0 + a - s):x0 + a + inner + s]
            scores = []
            for it, t in tmpls:
                if win.shape[0] < t.shape[0] or win.shape[1] < t.shape[1]:
                    continue
                res = cv2.matchTemplate(win, t, cv2.TM_CCOEFF_NORMED, mask=tmask)
                res = np.nan_to_num(res, nan=-1, posinf=-1, neginf=-1)
                _, mx, _, loc = cv2.minMaxLoc(res)
                scores.append((float(mx), it, loc))
            scores.sort(key=lambda z: -z[0])
            # спорные кандидаты по форме (в пределах 0.06 от лучшего) пересортировываем по цвету свечения
            if scores:
                best = scores[0][0]
                close = [z for z in scores if best - z[0] < 0.06]
                if len(close) > 1:
                    lx, ly = close[0][2]
                    patch = win[ly:ly + inner, lx:lx + inner]
                    ph = glow_hist(patch, tmask)
                    rer = sorted(close, key=lambda z: -(z[0] + 0.3 * color_sim(ph, thist[z[1]["id"]])))
                    rest = [z for z in scores if z not in close]
                    # после пересортировки «отрыв» считаем по комбинированной оценке
                    cs = [(z[0] + 0.3 * color_sim(ph, thist[z[1]["id"]]), z[1], z[2]) for z in rer]
                    scores = cs + [(z[0] + 0.3 * 0.5, z[1], z[2]) for z in rest]
                    scores = [(min(1.0, z[0] - 0.15), z[1], z[2]) for z in scores]
            scores = [(z[0], z[1]) for z in scores]
            if not scores:
                continue
            results.append((r, c, x0, y0, scores[:3]))
    dt = (time.perf_counter() - t0) * 1000

    # отрисовка
    S = 2
    pil = Image.fromarray(cv2.cvtColor(raw, cv2.COLOR_BGR2RGB)).resize((img.shape[1] * S, img.shape[0] * S))
    d = ImageDraw.Draw(pil)
    found = []
    for r, c, x0, y0, top in results:
        sc, it = top[0]
        X, Y = x0 * S, y0 * S
        if sc < thr:
            continue  # скорее всего часть большого предмета (уник) — не подписываем
        sc2, it2 = top[1]
        fam = family(it["name"])
        label = short(it["name"])
        price = fmt_price(it, cpd)
        col = color_of(it, cpd)
        # стороны пары почти не различаются — показываем семейство
        if fam and family(it2["name"]) == fam and sc - sc2 < 0.03:
            label = short(fam) + " (S/D?)"
            lo, hi = sorted([fmt_price(it, cpd), fmt_price(it2, cpd)])
            price = f"{lo}–{hi}" if lo != hi else lo
        elif sc - sc2 < 0.05:
            # два разных омена почти одинаково похожи — честно говорим «?»
            label = "? " + short(it["name"])[:7] + "/" + short(it2["name"])[:7]
            price = "?"
            col = (255, 255, 255)
        uncertain = sc < thr + 0.1 or sc - sc2 < 0.05
        d.rectangle([X + 1, Y + 1, X + cell * S - 2, Y + cell * S - 2], outline=col, width=3)
        d.rectangle([X + 2, Y + cell * S - 46, X + cell * S - 3, Y + cell * S - 3], fill=(0, 0, 0, 200))
        d.text((X + 5, Y + cell * S - 46), label[:16], font=fsmall, fill=(235, 235, 235))
        d.text((X + 5, Y + cell * S - 30), price, font=font, fill=col)
        d.text((X + cell * S - 42, Y + cell * S - 26), f"{sc:.2f}", font=fsmall,
               fill=(255, 90, 90) if uncertain else (120, 220, 120))
        found.append((r + 1, c + 1, it["name"], sc, it2["name"], sc2))
    # чейз-уники: толстая ярко-красная рамка и звезда
    for sc, it, loc, (h, w) in chase_hits:
        X, Y = loc[0] * S, loc[1] * S
        for k in range(4):
            d.rectangle([X - 4 + k * 2, Y - 4 + k * 2, X + w * S + 4 - k * 2, Y + h * S + 4 - k * 2],
                        outline=(255, 30, 30) if k % 2 == 0 else (255, 230, 0))
        d.rectangle([X + 2, Y + 2, X + w * S - 2, Y + 44], fill=(150, 0, 0))
        d.text((X + 8, Y + 4), "!! " + it["name"], font=font, fill=(255, 255, 255))
        d.text((X + 8, Y + 24), f"{fmt_price(it, cpd)}  · {sc:.2f}", font=fsmall, fill=(255, 220, 120))
        found.append(("CHASE", "", it["name"], sc, "", 0))
    print_chase = (chase_hits, chase_miss_max)
    OUT.mkdir(parents=True, exist_ok=True)
    pil.save(OUT / path.name)
    return cell, (px, ox, py, oy), found, dt, len(results), print_chase


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frac", type=float, default=0.70)
    ap.add_argument("--thr", type=float, default=0.85)
    ap.add_argument("--blur", type=int, default=1)
    a = ap.parse_args()
    font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 16)
    fsmall = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 12)
    for p in sorted(TEMP.glob("ritual-*.png")):
        cell, grid, found, dt, nonempty, ch = process(p, a.frac, a.thr, font, fsmall, a.blur)
        print(f"\n== {p.name}: ячейка {cell}px, сетка px={grid[0]:.1f} ox={grid[1]:.1f} "
              f"py={grid[2]:.1f} oy={grid[3]:.1f}, непустых {nonempty}, распознано {len(found)}, {dt:.0f} мс")
        print(f"  чейз: {[(h[1]['name'], round(h[0], 2)) for h in ch[0]]}, лучший не-чейз {ch[1]:.2f}")
        for r, c, n, sc, n2, sc2 in found:
            if r == "CHASE":
                continue
            print(f"  r{r:>2} c{c:>2}  {n:38} {sc:.2f}   | 2-й: {n2} {sc2:.2f}")


if __name__ == "__main__":
    main()
