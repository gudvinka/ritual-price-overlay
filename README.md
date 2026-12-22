<p align="center">
  <img src="docs/logo.png" width="160" alt="Ritual Price Overlay logo">
</p>

<h1 align="center">Ritual Price Overlay</h1>

<p align="center">
  A lightweight price overlay for the <b>Ritual Favours</b> window in Path of Exile 2.<br>
  Hold a key — see what every omen, idol and valuable unique is worth. Release it — the screen is clean again.
</p>

<p align="center">
  <img src="docs/screenshot.png" width="360" alt="Ritual Favours grid with prices drawn over omens and items">
</p>

---

## What it does

- Prices **omens**, **idols** and **valuable uniques** in the Ritual Favours grid using
  [poe.ninja](https://poe.ninja/poe2) prices.
- Colours each price by tier: top-tier (with a frame and the item name), expensive, regular and cheap.
  Thresholds, colours and the unit for small prices (chaos or exalted) are yours to set.
- Finds uniques that are deferred (gold frame) or greyed out (not enough tribute).
- Lets you decide which uniques to look for: everything above a price you choose, plus your own
  additions and exclusions.
- Ritual only, on purpose: one small window, no installer, no setup beyond selecting the grid once.

## Safe by design

The overlay only **looks at the screen**, the same way you do.

- It does **not** read game memory, inject anything or modify game files.
- It does **not** press keys or click for you.
- It talks to the internet only to download prices and icons: `poe.ninja`, `web.poecdn.com`
  (item icons) and `poe2wiki.net` (where uniques drop). Prices are downloaded when you press
  **Refresh prices** — once a day is enough.

This tool is not affiliated with or endorsed by Grinding Gear Games.

## Download

1. Download `RitualPriceOverlay-<version>.zip` from the
   [Releases](https://github.com/gudvinka/ritual-price-overlay/releases) page.
2. Unpack it into any folder (do not run it from inside the zip).
3. Run `RitualPriceOverlay.exe`.

**Windows SmartScreen** may show "Windows protected your PC": the program is not code-signed.
Click **More info → Run anyway**.

Run the game in **Windowed Fullscreen**: in exclusive fullscreen the overlay may not be visible.

## How to use

1. Open the Ritual Favours window in the game.
2. Press **Select zone** and drag over the whole ritual grid — exactly along its edge or slightly wider.
   If the zone cuts off the outer cells, the hint at the top turns red: just select it again.
3. Press **Refresh prices** (the first start does this for you).
4. In the ritual window, **hold F7** — prices appear on top of the items. Release — they are gone.

The key and the mode (hold or press to toggle) can be changed in the **Hotkey** section.
Closing the window hides the program to the tray; to quit, right-click the tray icon → **Exit**.

### Chase uniques

**Chase uniques** opens the list of uniques the overlay looks for. By default it tracks every unique
worth more than 10 chaos with enough listings on poe.ninja. You can change the threshold, add a unique
by name, or exclude one. Uniques that never drop in the Ritual are excluded by default.

### Language

The program speaks **English** and **Russian** — switch with the language button in the bottom-right corner.

## How it works

No magic and no game hooks — just image matching:

1. **Prices and reference icons.** When you press **Refresh prices**, the program downloads current
   prices from poe.ninja together with the official item icons (from `web.poecdn.com`) and keeps them
   in `data/`.
2. **Screenshot.** When you hold the key, Windows takes a screenshot of the zone you selected — only
   that area, only at that moment. The overlay itself is hidden from screenshots, so it never sees its
   own labels.
3. **Grid.** The program finds the 12×10 ritual grid in the screenshot and checks which cells hold items.
4. **Matching.** Each item is compared with the reference icons ([OpenCV](https://opencv.org/) +
   [NumPy](https://numpy.org/), normalised correlation — how alike two pictures are, from 0 to 1):
   - **Omens and idols** need a match of at least **0.86**. If two omens look almost the same, the
     overlay shows **??** instead of guessing.
   - **Uniques** need at least **0.80**, plus a check of the orange rarity corners for large items.
     Deferred (gold frame) and greyed-out items are handled too: greyed-out ones are compared in shades
     of grey.
   - Anything below the threshold gets **no label** — better no price than a wrong one.
5. **Overlay.** The prices are drawn on a transparent, click-through window on top of the game.

A scan takes about 0.1 s. The window and settings are [PySide6](https://doc.qt.io/qtforpython-6/) (Qt),
screenshots are [mss](https://github.com/BoboTiG/python-mss).

Image matching is not perfect: an animation, a tooltip over an item or a zone that cuts off the edge
of the grid can make an item go unlabelled. If prices are missing or wrong, please open an issue.

## Limitations

- Tested at 3440×1440. Other resolutions should work but are less tested — please open an issue if
  prices do not appear or land on the wrong items.
- Prices come from poe.ninja: one price per unique. Rolls are not visible to the overlay, so a
  well-rolled unique can be worth more than shown.
- Rare items are not priced.
- Settings and data are stored next to the program (`config.json`, `data/`).
  To uninstall, delete the folder.

## Run from source

Requires Windows and Python 3.10 or newer.

```bash
pip install -r requirements.txt
python app.py            # or run.bat
python app.py --debug    # debug mode: run-debug.bat
```

Build the release zip: `python build_exe.py <python with PyInstaller>` (see the header of `build_exe.py`).

## Credits

- Prices and item icons: [poe.ninja](https://poe.ninja/poe2)
- Drop sources: [Path of Exile 2 Wiki](https://www.poe2wiki.net/)
- Font: [Montserrat](https://github.com/JulietaUla/Montserrat), SIL Open Font License 1.1 (`assets/fonts/OFL.txt`)

## License

[MIT](LICENSE) © 2026 gudvinka

Path of Exile is a registered trademark of Grinding Gear Games. Game art and item names belong to their owners.
