"""Сборка exe для раздачи: python build_exe.py <python-из-venv-со-сборщиком>

Нужен отдельный venv: pip install -r requirements.txt pyinstaller
Результат: dist/RitualPriceOverlay-<версия>.zip (папка с exe, assets/, data/, how-to-use-ru.txt).
База уников в сборке — только «авто» + исключения по умолчанию (п. 22): свои «вручную»,
«тест» и исключения остаются на этом компьютере. Сырые ответы poe.ninja и логи не кладём.
Проверить фильтр базы без сборки: python build_exe.py --data-only <папка>
Подробности — BACKLOG.md, п. 25.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import snapshot  # noqa: E402

NAME = "RitualPriceOverlay"     # APP_NAME без пробелов (имя exe и папки)
WORK = ROOT / "build"            # временная папка PyInstaller
OUT = ROOT / "dist"
DATA_FILES = ["leagues.json", "wiki_drops.json"]     # prices.json и uniques_base.json — отдельно, с фильтром базы
# не используются программой, но PyInstaller их кладёт (~70 МБ); qwindows от них не зависит
TRIM = ["cv2/opencv_videoio_ffmpeg*.dll", "PySide6/opengl32sw.dll", "PySide6/Qt6Quick.dll",
        "PySide6/Qt6Qml*.dll", "PySide6/Qt6VirtualKeyboard.dll", "PySide6/Qt6Pdf.dll",
        "PySide6/plugins/imageformats/qpdf.dll",
        "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll"]


def app_version() -> str:
    """APP_VERSION из app.py — без импорта app (он тянет Qt)."""
    import re
    m = re.search(r'^APP_VERSION = "([^"]+)"', (ROOT / "app.py").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "0.0.0"


def release_data(dst: Path) -> None:
    """prices.json и uniques_base.json для раздачи: база без личных правок, пометки in_base по ней."""
    prices = json.loads((ROOT / "data" / "prices.json").read_text(encoding="utf-8"))
    base = snapshot.release_base(prices["items"])
    track = set(base["auto"])
    missing = []
    for u in prices["items"]:
        if u.get("kind") != "unique":
            continue
        u["in_base"] = u["name"] in track
        u["test"] = False
        icon = ROOT / "data" / "icons" / "uniques" / (snapshot.slug(u["name"]) + ".png")
        if u["in_base"]:
            if icon.exists():
                u["icon"] = str(icon.relative_to(ROOT)).replace("\\", "/")
            else:
                missing.append(u["name"])      # скачается у игрока при первом запуске (sync_base)
    (dst / "prices.json").write_text(json.dumps(prices, ensure_ascii=False, indent=1), encoding="utf-8")
    (dst / "uniques_base.json").write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"база для раздачи: {len(track)} уников, порог {base['min_chaos']} chaos, "
          f"исключены по умолчанию: {', '.join(base['excluded'])}")
    if missing:
        print("нет иконок (скачаются у игрока при первом запуске):", ", ".join(missing))


def main(py: str) -> None:
    ofl = ROOT / "assets" / "fonts" / "OFL.txt"
    if not ofl.exists():
        sys.exit("Нет assets/fonts/OFL.txt — лицензия Montserrat обязательна в раздаче (п. 25).")
    subprocess.run([py, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
                    "--name", NAME, "--icon", str(ROOT / "assets" / "app.ico"), "--paths", str(ROOT),
                    "--workpath", str(WORK / "work"), "--distpath", str(WORK / "dist"),
                    "--specpath", str(WORK),
                    "--hidden-import", "PySide6.QtSvg", "--hidden-import", "PySide6.QtNetwork",
                    "--exclude-module", "tkinter", "--exclude-module", "matplotlib",
                    "--exclude-module", "PySide6.QtWebEngineCore", "--exclude-module", "PySide6.QtWebEngineWidgets",
                    "--exclude-module", "PySide6.QtPdf", str(ROOT / "app.py")], check=True)
    app = WORK / "dist" / NAME
    for pat in TRIM:
        for f in (app / "_internal").glob(pat):
            f.unlink()
    (app / "data").mkdir(exist_ok=True)
    shutil.copytree(ROOT / "data" / "icons", app / "data" / "icons", dirs_exist_ok=True)
    for f in DATA_FILES:
        shutil.copy2(ROOT / "data" / f, app / "data" / f)
    release_data(app / "data")
    (app / "assets").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "assets" / "app.ico", app / "assets" / "app.ico")
    shutil.copytree(ROOT / "assets" / "fonts", app / "assets" / "fonts", dirs_exist_ok=True)
    readme = ROOT / "release" / "how-to-use-ru.txt"
    if readme.exists():
        shutil.copy2(readme, app / readme.name)
    OUT.mkdir(exist_ok=True)
    zpath = OUT / f"{NAME}-{app_version()}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in app.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(app.parent))
    print(f"{zpath}  {zpath.stat().st_size / 2**20:.1f} МБ")
    shutil.rmtree(WORK, ignore_errors=True)    # рабочие файлы PyInstaller (~200 МБ) — после сборки не нужны


if __name__ == "__main__":
    if "--data-only" in sys.argv:
        d = Path(sys.argv[-1])
        d.mkdir(parents=True, exist_ok=True)
        release_data(d)
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else sys.executable)
