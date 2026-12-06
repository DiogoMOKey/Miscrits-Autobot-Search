# Miscrits Autobot Search

Miscrits Autobot Search is a desktop automation tool for the game **Miscrits**. It searches for wild Miscrits automatically:

1. It clicks a chosen map object to start an encounter.
2. It reads the wild Miscrit's rarity from the battle screen.
3. If the rarity isn't one you selected, it flees and repeats.
4. When a Miscrit of a selected rarity appears, it stops and plays a sound alert.

<p align="center">
  <img src="app/images/ui.png" alt="Miscrits Autobot Search interface" width="620">
</p>

## Requirements

- Windows 10 or 11
- Python 3.10 or newer
- Miscrits running in its own window

## Installation

```powershell
git clone <repository-url>
cd Miscrits-Autobot-Search
pip install -r requirements.txt
```

## Running

Double-click **`Start Miscrits Hunter.bat`**, or run:

```powershell
python app/miscrits_ui.py
```

Before pressing **Start**:

- Keep the game window fully visible on screen.
- Place the autobot window beside the game, not on top of it.

To stop the bot at any time, press **Stop** or **F8**.

## Overview

### Rarity selection

Select one or more rarities to stop on:

| Rarity    | Indicator colour |
|-----------|------------------|
| Common    | Grey             |
| Rare      | Blue             |
| Epic      | Green            |
| Exotic    | Purple           |
| Legendary | Orange / Yellow  |

- Quick presets are available: *Legendary only*, *Epic and up*, *All except Common* and *Clear*.
- You can change the selection while the bot is running. Changes apply from the next encounter.

### Object selection

The **Object** list contains every `target_*.png` image in the `app/images` folder.

- Choose the object to click, or choose **All targets** to click the best match on screen.
- To add a new object, save a screenshot of it as `app/images/target_<name>.png`.

### Detection test

**Test detection** reports what the bot currently sees:

- the game window
- the selected object
- whether a battle is active
- the detected rarity

### Safety behaviour

- If the rarity cannot be read, the bot stops rather than fleeing.
- In that case, it saves a screenshot to `app/data/debug_card_not_found.png` for troubleshooting.

### Calibration

Button positions are stored in `app/data/config.json` relative to the game window, so they adapt to the window's size.

To recalibrate, run:

```powershell
python app/miscrits_hunter.py --setup
```

### Tests

Install the development dependencies, then run the tests and code-quality checks:

```powershell
pip install -r app/requirements-dev.txt
cd app
pytest                # tests
black --check .       # formatting
isort --check-only .  # import order
flake8 .              # lint
```

To fix formatting and import order automatically, run `black .` and `isort .` from `app`.

The tests run on simulated screens, so the game doesn't need to be open. Tests and code-quality checks also run automatically on GitHub Actions for every push and pull request.

### Project structure

```text
Miscrits-Autobot-Search/
├── Start Miscrits Hunter.bat   Launcher
├── README.md
├── requirements.txt            Runtime dependencies
└── app/
    ├── miscrits_ui.py          Desktop interface
    ├── miscrits_hunter.py      Automation engine and settings (also runs from the command line)
    ├── images/                 Object screenshots (target_*.png) and character image
    ├── data/                   Calibration and detection reference files
    ├── tests/                  Automated tests
    ├── pyproject.toml          Tool settings (black, isort, pytest)
    ├── .flake8                 Lint settings
    └── requirements-dev.txt    Test and lint dependencies
```
