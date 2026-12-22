"""Язык интерфейса: русский / английский (BACKLOG п. 21).

Ключ — русская строка; tr() возвращает её же или английский перевод.
По умолчанию — язык Windows: русский → RU, любой другой → EN.
Не переводятся: цены (2.8d, 15c) и имена предметов — они с poe.ninja.
"""
from __future__ import annotations

import ctypes

_lang = "ru"


def system_lang() -> str:
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "ru" if (lid & 0x3FF) == 0x19 else "en"
    except Exception:
        return "en"


def set_lang(code: str | None) -> None:
    global _lang
    _lang = code if code in ("ru", "en") else system_lang()


def current() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    s = EN.get(text, text) if _lang == "en" else text
    return s.format(**kw) if kw else s


# слово → (одна, две-четыре, пять и больше) по-русски; (one, many) по-английски
_PLURAL = {
    "уник": (("уник", "уника", "уников"), ("unique", "uniques")),
    "омен": (("омен", "омена", "оменов"), ("omen", "omens")),
    "свистулька": (("свистулька", "свистульки", "свистулек"), ("chase unique", "chase uniques")),
}


def plural(n: int, word: str) -> str:
    ru, en = _PLURAL[word]
    if _lang == "en":
        return f"{n} {en[0] if n == 1 else en[1]}"
    n10, n100 = n % 10, n % 100
    form = ru[0] if n10 == 1 and n100 != 11 else ru[1] if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else ru[2]
    return f"{n} {form}"


EN = {
    "{n} мин назад": "{n} min ago",
    "{n} ч назад": "{n} h ago",
    "{n} дн назад": "{n} d ago",
    "Выделите всю сетку ритуала — точно по краю или чуть шире. Главное — не обрезать крайние клетки.":
        "Select the whole ritual grid — exactly along the edge or slightly wider. Just don't cut off the outer cells.",
    "Esc — отмена": "Esc — cancel",
    ", процессор {p}%": ", CPU {p}%",
    "сейчас {n} МБ": "now {n} MB",
    "Нажмите клавишу…": "Press a key…",
    "Другой цвет…": "Other color…",
    "Цвет": "Color",
    "База свистулек": "Chase uniques",
    "Какие уники искать": "Which uniques to look for",
    "Дороже:": "Worth more than:",
    "Поиск по названию…": "Search by name…",
    "Название": "Name",
    "Тип": "Type",
    "Цена": "Price",
    "Откуда": "Source",
    "Добавить уник: начните вводить название…": "Add a unique: start typing its name…",
    "Добавить": "Add",
    "Добавить как тест": "Add as test",
    "Эти уники не ищутся и сами в базу не возвращаются.":
        "These uniques are not searched for and never come back to the list on their own.",
    "Много уников — скан может замедлиться": "Many uniques — scanning may slow down",
    "Скачиваю иконки… {k}/{n}": "Downloading icons… {k}/{n}",
    "Удалить совсем, как будто не добавляли.\nЕсли уник дороже порога — вернётся в базу как «авто».":
        "Delete completely, as if never added.\nIf the unique costs more than the threshold, it returns to the list as “auto”.",
    "«{x}» удалён": "“{x}” deleted",
    "Снимок с ценами": "Shot with prices",
    "Последний снимок зоны: чистый и с ценами поверх — в debug/shots.\nОверлей скрыт от скриншотеров Windows, поэтому дорисовываем сами.":
        "The last zone capture, clean and with prices on top — saved to debug/shots.\nThe overlay is hidden from Windows screenshot tools, so the program draws it itself.",
    "Снимка пока нет: откройте окно ритуала и зажмите клавишу — потом нажмите ещё раз.":
        "No capture yet: open the ritual window and hold the key, then press this again.",
    "Да": "Yes",
    "Нет": "No",
    "сейчас в базе {n}": "now in the list: {n}",
    "Уники ({n})": "Uniques ({n})",
    "Исключённые ({n})": "Excluded ({n})",
    "Цены: {d} ({ago})": "Prices: {d} ({ago})",
    "Убрать в исключённые": "Move to excluded",
    "«{x}» — в исключённых": "“{x}” moved to excluded",
    "Вернуть": "Restore",
    "Вернуть в базу": "Return to the list",
    "«{x}» — снова в базе": "“{x}” is back in the list",
    "Такого уника нет у poe.ninja — выберите из подсказок": "poe.ninja has no such unique — pick one from the suggestions",
    "«{x}» добавлен (тест)": "“{x}” added (test)",
    "«{x}» добавлен (вручную)": "“{x}” added (manual)",
    "Сохраняю…": "Saving…",
    "Обновляю базу…": "Updating the list…",
    "Ошибка": "Error",
    "отладка": "debug",
    "Обновить цены": "Refresh prices",
    "Горячая клавиша": "Hotkey",
    "Режим:": "Mode:",
    "Удержание: пока зажата клавиша": "Hold: while the key is held",
    "Нажатие: вкл/выкл": "Press: on/off",
    "Клавиша:": "Key:",
    "нажмите нужную клавишу": "press a key",
    "Предметы в ритуале": "Items in the ritual",
    "Уники, которые ищем в ритуале: посмотреть, добавить, убрать":
        "Uniques we look for in the ritual: view, add, remove",
    "Вернуть цвета по умолчанию": "Reset colors to default",
    "Супердорогие": "Top-tier",
    "Дорогие": "Expensive",
    "Обычные": "Regular",
    "Дешёвые": "Cheap",
    "Омен не опознан (??)": "Omen not recognized (??)",
    "от": "from",
    "меньше": "below",
    "показывать": "show",
    "Прозрачность": "Opacity",
    "Оверлей:": "Overlay:",
    "При наведении на предмет:": "When hovering an item:",
    "Прозрачность подписей, пока курсор над предметом: 100% — не меняется, 0% — прячутся":
        "Label opacity while the cursor is over an item: 100% — unchanged, 0% — hidden",
    "Прочее": "Other",
    "Лига:": "League:",
    "Обновить": "Refresh",
    "Обновить список лиг с poe.ninja": "Refresh the league list from poe.ninja",
    "Цены меньше 1 div писать в:": "Show prices below 1 div in:",
    "Отладка": "Debug",
    "Показать зону": "Show zone",
    "Папка снимков": "Captures folder",
    "Открыть папку снимков": "Open the captures folder",
    "Папка логов": "Logs folder",
    "Открыть папку логов": "Open the logs folder",
    "Показывать сетку": "Show grid",
    "Показывать время скана": "Show scan time",
    "Сохранять снимки с ритуалом в debug/captures ({n} дней)": "Save captures with a ritual to debug/captures ({n} days)",
    "Писать лог ресурсов (debug/logs/)": "Write resource log (debug/logs/)",
    "Раз в минуту, только пока запущена игра: память, процессор, объекты, сканы":
        "Once a minute, only while the game is running: memory, CPU, objects, scans",
    "Открыть страницу программы на GitHub": "Open the program page on GitHub",
    "Настройки": "Settings",
    "Зажмите {k} в окне ритуала — цены появятся поверх предметов.":
        "Hold {k} in the ritual window — prices appear over the items.",
    "Нажмите {k} в окне ритуала — цены появятся поверх предметов; ещё раз — спрячутся.":
        "Press {k} in the ritual window — prices appear over the items; press again to hide them.",
    "1. Зона выбрана": "1. Zone selected",
    "1. Выберите зону": "1. Select the zone",
    "2. Цены скачаны": "2. Prices downloaded",
    "2. Цены скачиваются…": "2. Downloading prices…",
    "2. Скачайте цены": "2. Download prices",
    "3. Готово": "3. Ready",
    "Откройте окно ритуала в игре и нажмите <b>«Выбрать зону»</b> — выделите всю сетку ритуала, "
    "не обрезая крайние клетки.":
        "Open the ritual window in the game and click <b>“Select zone”</b> — select the whole ritual grid "
        "without cutting off the outer cells.",
    "Скачиваю цены с poe.ninja, около 30 секунд.": "Downloading prices from poe.ninja, about 30 seconds.",
    "Нажмите <b>«Обновить цены»</b> — цены скачаются с poe.ninja, около 30 секунд.":
        "Click <b>“Refresh prices”</b> — prices will be downloaded from poe.ninja, about 30 seconds.",
    "Обновляю цены…": "Refreshing prices…",
    "Скачиваю цены с poe.ninja, около 30 секунд. Оверлей работает со старыми ценами.":
        "Downloading prices from poe.ninja, about 30 seconds. The overlay keeps working with the old prices.",
    "✕ Зона обрезает край окна ритуала": "✕ The zone cuts off the edge of the ritual window",
    "Крайние клетки срезаны — предметы в них могут не найтись. Нажмите "
    "<b>«Выбрать зону заново»</b> и выделите сетку с запасом.":
        "The outer cells are cut off — items in them may not be found. Click "
        "<b>“Select zone again”</b> and select the grid with some margin.",
    "✕ Окно ритуала не найдено в зоне": "✕ No ritual window found in the zone",
    "Откройте окно ритуала в игре и нажмите <b>«Выбрать зону заново»</b>. Выделите всю сетку ритуала.":
        "Open the ritual window in the game and click <b>“Select zone again”</b>. Select the whole ritual grid.",
    "⚠ Цены устарели": "⚠ Prices are out of date",
    "Цены от {d} ({ago}). Нажмите <b>«Обновить цены»</b>.": "Prices from {d} ({ago}). Click <b>“Refresh prices”</b>.",
    "{t} — {a} из {b} · {s} с": "{t} — {a} of {b} · {s} s",
    "Цены с poe.ninja…": "Prices from poe.ninja…",
    "Выбрать зону заново": "Select zone again",
    "Выбрать зону": "Select zone",
    "Выделите всю сетку окна ритуала": "Select the whole grid of the ritual window",
    "Зона выбрана": "Zone selected",
    "({n}, дороже {c} chaos)": "({n}, worth more than {c} chaos)",
    "(появится после загрузки цен)": "(available after prices are downloaded)",
    "от {a} {u1} до {b} {u2}": "from {a} {u1} to {b} {u2}",
    "Цен ещё нет": "No prices yet",
    "обновите": "refresh",
    "Сканов ещё не было": "No scans yet",
    "Вернуть цвета по умолчанию?": "Reset colors to default?",
    "Клавиша не подходит": "This key can't be used",
    "Непонятная клавиша «{k}». Нажмите на поле клавиши и выберите другую.":
        "Unknown key “{k}”. Click the key field and choose another one.",
    "Не удалось занять клавишу «{k}» — её уже использует другая программа. Нажмите на поле клавиши и выберите другую.":
        "Couldn't take the key “{k}” — another program already uses it. Click the key field and choose another one.",
    "движок: {e}": "engine: {e}",
    "(текущая)": "(current)",
    "Смена лиги": "Change league",
    "Перекачать цены для лиги «{n}»?\n\nЭкономика там другая, чем в текущей торговой лиге. "
    "База уников при этом не меняется.":
        "Download prices for the “{n}” league?\n\nIts economy differs from the current trade league. "
        "The unique list stays the same.",
    "Не удалось скачать список лиг: {e}": "Couldn't download the league list: {e}",
    "Список лиг": "League list",
    "Не удалось обновить цены: {e}": "Couldn't refresh prices: {e}",
    "Цены не обновились": "Prices were not refreshed",
    "Ошибка: {e}": "Error: {e}",
    "Выход": "Exit",
    "Оверлей работает в трее. Выход — правый клик по значку.":
        "The overlay keeps running in the tray. To exit, right-click the icon.",
    "{t} · ритуала в зоне нет · {ms} мс": "{t} · no ritual in the zone · {ms} ms",
    "{t} · ритуал найден · {o}, {u}": "{t} · ritual found · {o}, {u}",
    ", {n} под вопросом": ", {n} unsure",
    " · край срезан": " · edge cut off",
    "мс": "ms",
    "Программа уже запущена — закройте её через трей → Выход.":
        "The program is already running — close it via the tray → Exit.",
    "тест": "test",
    "вручную": "manual",
    "авто": "auto",
    "не из ритуала": "not from ritual",
    "по вики": "by wiki",
    "список лиг": "league list",
    "иконки": "icons",
}
