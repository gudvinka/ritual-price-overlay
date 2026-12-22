"""Снимок цен и иконок с poe.ninja.

Запуск:  python snapshot.py ["Имя лиги"]
Результат:
  data/prices.json        цены (div, chaos), изменение за 7 дней, объём
  data/icons/<cat>/*.webp иконки-эталоны для распознавания
  data/leagues.json       список лиг poe.ninja (для выпадающего списка)
  data/uniques_base.json  база ценных уников (пополняется, сама не уменьшается)
  data/wiki_drops.json    источники дропа уников из poe2wiki (для исключений)
  debug/logs/raw-<cat>-<дата>.json  сырой ответ poe.ninja — только если его не удалось разобрать (п. 17)

Правила (см. INSTRUCTIONS.md): запускать редко (по умолчанию раз в день),
честный User-Agent, паузы между запросами.
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Категории poe.ninja (type=...). Омены лежат в категории "Ritual".
CATEGORIES = ["Ritual", "Idols"]
API = "https://poe.ninja/poe2/api/economy/exchange/current/overview?league={league}&type={type}"
UNIQUE_CATEGORIES = ["UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks",
                     "UniqueCharms", "UniqueJewels", "UniqueTablets"]
API_STASH = "https://poe.ninja/poe2/api/economy/stash/current/item/overview?league={league}&type={type}"
API_LEAGUES = "https://poe.ninja/poe2/api/data/index-state"
WIKI = ("https://www.poe2wiki.net/index.php?title=Special:CargoExport&tables=items"
        "&fields=items.name,items.drop_enabled,items.drop_text"
        "&where=" + urllib.parse.quote('items.rarity="Unique"') + "&limit=5000&format=json")
UA = "ritual-price-overlay/0.1 (personal price overlay)"
PAUSE_API = 3.0    # сек между запросами к API
PAUSE_ICON = 0.3   # сек между скачиванием иконок (статичный CDN)

# База уников: что попадает в неё автоматически
BASE_MIN_CHAOS = 10        # по умолчанию: обычная версия дороже этого (игрок меняет в окне базы, п. 20)
BASE_MIN_LISTINGS = 5      # меньше объявлений — цена ненадёжна (накрутка)
WIKI_MAX_AGE_DAYS = 7
# не падают в ритуале, а вики об этом не знает (решение пользователя)
MANUAL_EXCLUDED = ["Temporalis", "Runeseeker's Call"]

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent   # в exe — папка рядом с exe
DATA = ROOT / "data"
BASE_FILE = DATA / "uniques_base.json"
LOGS = ROOT / "debug" / "logs"
INCLUDE_TEST = False       # тестовые уники ищутся только в режиме отладки (app.py ставит True при --debug)


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def fetch_category(league: str, cat: str, api: str = API) -> tuple[dict, bytes]:
    url = api.format(league=urllib.parse.quote(league), type=cat)
    raw = get(url)
    try:
        return json.loads(raw), raw
    except Exception:
        save_raw(cat, raw)
        raise


def save_raw(cat: str, raw: bytes) -> None:
    """Сырой ответ poe.ninja — только когда его не удалось разобрать (сменился формат и т.п.).
    Игрок присылает этот файл, чтобы поправить разбор (п. 17)."""
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"raw-{cat.lower()}-{datetime.now():%Y-%m-%d-%H%M%S}.json").write_bytes(raw)
    except Exception:
        pass


def icon_size(url: str) -> tuple[int, int]:
    """Ширина/высота предмета в клетках зашиты в base64-части ссылки poecdn."""
    import base64
    try:
        seg = url.split("/image/")[1].split("/")[0]
        seg += "=" * (-len(seg) % 4)
        meta = json.loads(base64.urlsafe_b64decode(seg))[2]
        return int(meta.get("w", 1)), int(meta.get("h", 1))
    except Exception:
        return 1, 1


# ---------------- лиги ----------------
def fetch_leagues() -> list[dict]:
    """Лиги poe.ninja; сохраняет data/leagues.json."""
    DATA.mkdir(exist_ok=True)
    d = json.loads(get(API_LEAGUES))
    leagues = [{"name": l["name"], "hardcore": bool(l.get("hardcore")), "indexed": bool(l.get("indexed"))}
               for l in d.get("economyLeagues", []) if not l.get("isPrivate")]
    (DATA / "leagues.json").write_text(json.dumps(
        {"fetched_at": datetime.now(timezone.utc).isoformat(), "leagues": leagues},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return leagues


def load_leagues() -> list[dict]:
    try:
        return json.loads((DATA / "leagues.json").read_text(encoding="utf-8"))["leagues"]
    except Exception:
        return []


def trade_league(leagues: list[dict]) -> str | None:
    """Текущая торговая лига: первая не хардкор, которую poe.ninja индексирует."""
    for l in leagues:
        if not l["hardcore"] and l["indexed"]:
            return l["name"]
    return None


# ---------------- база уников ----------------
def load_base() -> dict:
    try:
        b = json.loads(BASE_FILE.read_text(encoding="utf-8"))
    except Exception:
        b = {}
    b.setdefault("auto", [])        # добавлены по цене, сами не удаляются
    b.setdefault("pinned", [])      # добавлены вручную
    b.setdefault("excluded", list(MANUAL_EXCLUDED))   # удалены вручную — не возвращать
    b.setdefault("min_chaos", BASE_MIN_CHAOS)   # порог «авто» (п. 20)
    # тестовые уники: часто попадаются в ритуале, на них проверяем отрисовку.
    # Ищутся только в режиме отладки, в сборку не попадают (п. 22). Раньше лежали в chase.json.
    if "test" not in b:
        b["test"] = []
        old = ROOT / "chase.json"
        if old.exists():
            for n in json.loads(old.read_text(encoding="utf-8")).get("uniques", []):
                if n not in b["auto"] and n not in b["pinned"]:   # Headhunter/Mageblood уже в базе по цене
                    b["test"].append(n)
    return b


def save_base(b: dict) -> None:
    b["updated_at"] = datetime.now(timezone.utc).isoformat()
    BASE_FILE.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")


def base_names(b: dict) -> set[str]:
    """Что ищем в ритуале. Тестовые — только в режиме отладки (INCLUDE_TEST)."""
    names = set(b["auto"]) | set(b["pinned"]) | (set(b["test"]) if INCLUDE_TEST else set())
    return names - set(b["excluded"])


def base_sources(b: dict) -> dict[str, str]:
    """Имя → откуда в базе: auto / pinned / test (для окна «База свистулек»)."""
    out = {}
    for k in ("auto", "pinned") + (("test",) if INCLUDE_TEST else ()):
        for n in b[k]:
            if n not in b["excluded"]:
                out[n] = k
    return out


def wiki_cached() -> set[str]:
    """Исключения по вики из кэша, без сети (для окна базы)."""
    try:
        return set(json.loads((DATA / "wiki_drops.json").read_text(encoding="utf-8"))["excluded"])
    except Exception:
        return set()


def excluded_view(b: dict, items: dict) -> dict[str, str]:
    """Вкладка «Исключённые» (п. 22): имя → откуда.
    default — исключения по умолчанию (не падают в ритуале), user — убраны игроком,
    wiki — по вики особый источник дропа (только дороже порога базы, иначе список огромный)."""
    out = {n: ("default" if n in MANUAL_EXCLUDED else "user") for n in b["excluded"]}
    thr = float(b.get("min_chaos", BASE_MIN_CHAOS))
    in_base = set(b["auto"]) | set(b["pinned"]) | set(b["test"])
    for n in sorted(wiki_cached()):
        it = items.get(n)
        if it and (it.get("chaos") or 0) >= thr and n not in in_base and n not in out:
            out[n] = "wiki"
    return out


def wiki_excluded() -> set[str]:
    """Уники, у которых в poe2wiki явно указан особый источник дропа (босс, Сехемы, обмен…)
    или дроп выключен. Кэш на WIKI_MAX_AGE_DAYS дней; без сети — старый кэш."""
    f = DATA / "wiki_drops.json"
    cache = None
    try:
        cache = json.loads(f.read_text(encoding="utf-8"))
        age = datetime.now(timezone.utc) - datetime.fromisoformat(cache["fetched_at"])
        if age.days < WIKI_MAX_AGE_DAYS:
            return set(cache["excluded"])
    except Exception:
        pass
    try:
        rows = json.loads(get(WIKI))
        ex = sorted({r["name"] for r in rows if r.get("drop text") or r.get("drop enabled") == 0})
        f.write_text(json.dumps({"fetched_at": datetime.now(timezone.utc).isoformat(), "excluded": ex},
                                ensure_ascii=False, indent=1), encoding="utf-8")
        return set(ex)
    except Exception:
        return set(cache["excluded"]) if cache else set()


def slug(name: str) -> str:
    return name.lower().replace("'", "").replace(" ", "-")


def clean_class(c: str | None) -> str:
    """'[Mace|Two Hand Mace]' -> 'Two Hand Mace', 'Belt' -> 'Belt'."""
    import re
    if not c:
        return ""
    return re.sub(r"\[(?:[^\]|]*\|)?([^\]]*)\]", r"\1", c)


def _mark(u: dict, track: set, test: set) -> None:
    """Пометки базы на записи уника; для базы — иконка (качается один раз)."""
    u["in_base"] = u["name"] in track
    u["test"] = u["name"] in test
    if u["in_base"] and u.get("icon_url"):
        icon_dir = DATA / "icons" / "uniques"
        icon_dir.mkdir(parents=True, exist_ok=True)
        icon = icon_dir / (slug(u["name"]) + ".png")
        if not icon.exists():
            icon.write_bytes(get(u["icon_url"]))
            time.sleep(PAUSE_ICON)
        u["icon"] = str(icon.relative_to(ROOT)).replace("\\", "/")


def sync_base(progress=None) -> dict:
    """Применить правки базы (окно «База свистулек») к prices.json без запросов к poe.ninja.
    Сеть нужна только для иконок новых уников; progress(k, n) — перед каждой скачиваемой иконкой."""
    p = DATA / "prices.json"
    out = json.loads(p.read_text(encoding="utf-8"))
    base = load_base()
    track, test = base_names(base), set(base["test"])
    icon_dir = DATA / "icons" / "uniques"
    need = {u["name"] for u in out["items"] if u.get("kind") == "unique" and u["name"] in track
            and u.get("icon_url") and not (icon_dir / (slug(u["name"]) + ".png")).exists()}
    k = 0
    for u in out["items"]:
        if u.get("kind") == "unique":
            if progress and u["name"] in need:
                k += 1
                progress(k, len(need))
            _mark(u, track, test)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def exclude(name: str) -> None:
    b = load_base()
    for k in ("auto", "pinned", "test"):
        if name in b[k]:
            b[k].remove(name)
    if name not in b["excluded"]:
        b["excluded"].append(name)
    save_base(b)


def forget(name: str) -> None:
    """Удалить свой уник совсем, как будто его не добавляли (п. «удалить совсем» во «Исключённых»).
    Исключения по умолчанию не трогаем. Дороже порога — вернётся в базу как «авто»."""
    if name in MANUAL_EXCLUDED:
        return
    b = load_base()
    for k in ("excluded", "pinned", "test"):
        if name in b[k]:
            b[k].remove(name)
    save_base(b)
    apply_threshold(int(b.get("min_chaos", BASE_MIN_CHAOS)))


def add_test(name: str) -> None:
    """Добавить как тестовый (только из режима отладки, п. 22)."""
    b = load_base()
    if name in b["excluded"]:
        b["excluded"].remove(name)
    for k in ("auto", "pinned"):
        if name in b[k]:
            b[k].remove(name)
    if name not in b["test"]:
        b["test"].append(name)
    save_base(b)


def apply_threshold(min_chaos: int) -> None:
    """Порог базы (п. 20): «авто» пересобираются по ценам из prices.json, без запросов к poe.ninja.
    Ниже порога — выходят из базы; выше — добавляются. «Вручную» и «тест» остаются всегда."""
    min_chaos = max(1, int(min_chaos))
    b = load_base()
    b["min_chaos"] = min_chaos
    try:
        items = json.loads((DATA / "prices.json").read_text(encoding="utf-8"))["items"]
    except Exception:
        save_base(b)
        return
    uniq = {u["name"]: u for u in items if u.get("kind") == "unique"}
    keep = set(b["pinned"]) | set(b["test"]) | set(b["excluded"])
    wex = wiki_cached()
    auto = [n for n in b["auto"] if (uniq.get(n, {}).get("chaos") or 0) >= min_chaos]
    for u in sorted(uniq.values(), key=lambda u: -(u.get("div") or 0)):
        n = u["name"]
        if (u.get("chaos") or 0) >= min_chaos and (u.get("volume") or 0) >= BASE_MIN_LISTINGS \
                and n not in auto and n not in keep and n not in wex:
            auto.append(n)
    b["auto"] = auto
    save_base(b)


def release_base(items: list[dict]) -> dict:
    """База для раздачи (п. 22): только «авто» по порогу по умолчанию + исключения по умолчанию.
    «Вручную», «тест» и свои исключения остаются локально. Файлы не трогает."""
    uniq = {u["name"]: u for u in items if u.get("kind") == "unique"}
    wex = wiki_cached()
    keep = set(MANUAL_EXCLUDED)
    auto = [u["name"] for u in sorted(uniq.values(), key=lambda u: -(u.get("div") or 0))
            if (u.get("chaos") or 0) >= BASE_MIN_CHAOS and (u.get("volume") or 0) >= BASE_MIN_LISTINGS
            and u["name"] not in keep and u["name"] not in wex]
    return {"auto": auto, "pinned": [], "test": [], "excluded": list(MANUAL_EXCLUDED),
            "min_chaos": BASE_MIN_CHAOS, "updated_at": datetime.now(timezone.utc).isoformat()}


def pin(name: str) -> None:
    """Добавить вручную (в т.ч. вернуть из исключённых)."""
    b = load_base()
    if name in b["excluded"]:
        b["excluded"].remove(name)
    if name not in b["auto"] and name not in b["pinned"] and name not in b["test"]:
        b["pinned"].append(name)
    save_base(b)


# ---------------- основной снимок ----------------
def main(league: str | None = None, log=print, progress=None) -> dict:
    """Скачать цены для лиги (по умолчанию — текущая торговая).
    Базу уников пополняем только в текущей торговой лиге: у Standard/HC другая экономика."""
    DATA.mkdir(exist_ok=True)
    total = 1 + len(CATEGORIES) + len(UNIQUE_CATEGORIES) + 1     # лиги + разделы + иконки
    step = [0]

    def tick(text):
        step[0] += 1
        log(text)
        if progress:
            progress(step[0], total, text)

    tick("список лиг")
    try:
        leagues = fetch_leagues()
        time.sleep(PAUSE_API)
    except Exception:
        leagues = load_leagues()
    trade = trade_league(leagues)
    league = league or trade
    if not league:
        raise RuntimeError("не удалось получить список лиг poe.ninja")
    is_trade = league == trade

    out = {"league": league, "fetched_at": datetime.now(timezone.utc).isoformat(),
           "chaos_per_div": None, "exalted_per_div": None, "items": []}
    for i, cat in enumerate(CATEGORIES):
        if i:
            time.sleep(PAUSE_API)
        tick(cat)
        d, raw = fetch_category(league, cat)
        try:
            _parse_exchange(d, cat, out)
        except Exception:
            save_raw(cat, raw)
            raise
    cpd = out["chaos_per_div"] or 0

    # ---- уники: одна запись на имя, цена обычной версии (не Runemastered, не corrupted) ----
    uniques = {}
    for cat in UNIQUE_CATEGORIES:
        time.sleep(PAUSE_API)
        tick(cat)
        d, raw = fetch_category(league, cat, API_STASH)
        try:
            _parse_uniques(d, cat, cpd, uniques)
        except Exception:
            save_raw(cat, raw)
            raise

    # ---- база: пополняем только в текущей торговой лиге ----
    base = load_base()
    added = []
    if is_trade:
        wex = wiki_excluded()
        thr = float(base.get("min_chaos", BASE_MIN_CHAOS))
        known = set(base["auto"]) | set(base["pinned"]) | set(base["test"]) | set(base["excluded"])
        for u in sorted(uniques.values(), key=lambda u: -(u["div"] or 0)):
            if (u["chaos"] or 0) >= thr and (u["volume"] or 0) >= BASE_MIN_LISTINGS \
                    and u["name"] not in known and u["name"] not in wex:
                base["auto"].append(u["name"])
                added.append(u["name"])
        save_base(base)
    elif not BASE_FILE.exists():
        save_base(base)
    track = base_names(base)
    test = set(base["test"])

    # ---- иконки: только для базы (свистульки); качаются один раз ----
    tick("иконки")
    for u in uniques.values():
        _mark(u, track, test)
        out["items"].append(u)

    out["items"].sort(key=lambda x: -(x["div"] or 0))
    out["base_added"] = added
    (DATA / "prices.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    n_base = sum(1 for u in uniques.values() if u["in_base"])
    log(f"{league}: {len(out['items'])} предметов, уников в базе {n_base}"
        + (f", новых {len(added)}" if added else "") + f", 1 div = {cpd} chaos = {out['exalted_per_div']} ex")
    return out


def _parse_exchange(d: dict, cat: str, out: dict) -> None:
    """Омены (Ritual) и идолы: цены и иконки."""
    chaos_per_div = d["core"]["rates"].get("chaos")
    out["chaos_per_div"] = chaos_per_div
    out["exalted_per_div"] = d["core"]["rates"].get("exalted")
    lines = {l["id"]: l for l in d["lines"]}
    icon_dir = DATA / "icons" / cat.lower()
    icon_dir.mkdir(parents=True, exist_ok=True)
    for it in d["items"]:
        ln = lines.get(it["id"], {})
        div = ln.get("primaryValue")
        icon = icon_dir / f"{it['id']}.webp"
        if not icon.exists() and it.get("image"):
            icon.write_bytes(get(it["image"]))
            time.sleep(PAUSE_ICON)
        out["items"].append({
            "id": it["id"],
            "name": it["name"],
            "category": cat,
            "div": div,
            "chaos": round(div * chaos_per_div, 2) if div is not None and chaos_per_div else None,
            "change7d": (ln.get("sparkline") or {}).get("totalChange"),
            "volume": ln.get("volumePrimaryValue"),
            "icon": str(icon.relative_to(ROOT)).replace("\\", "/") if icon.exists() else None,
        })


def _parse_uniques(d: dict, cat: str, cpd: float, uniques: dict) -> None:
    """Уники: одна запись на имя, цена обычной версии (не Runemastered, не corrupted)."""
    by = {}
    for ln in d["lines"]:
        by.setdefault(ln["name"], []).append(ln)
    for name, vs in by.items():
        normal = [v for v in vs if not v.get("corrupted") and not v["baseType"].startswith("Runemastered")]
        ln = max(normal or vs, key=lambda v: v.get("listingCount") or 0)
        w, h = icon_size(ln.get("icon", ""))
        div = ln.get("primaryValue")
        uniques[name] = {
            "id": ln["detailsId"], "name": name, "base": ln["baseType"], "category": cat,
            "kind": "unique", "cls": clean_class(ln.get("category")), "w": w, "h": h, "div": div,
            "chaos": round(div * cpd, 2) if div is not None and cpd else None,
            "change7d": (ln.get("sparkLine") or {}).get("totalChange"),
            "volume": ln.get("listingCount"),
            "icon_url": ln.get("icon"), "icon": None,
        }


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
