import json
import os
import subprocess
import sys

import miscrits_hunter as hunter
from conftest import ROOT

SCRIPT = os.path.join(ROOT, "miscrits_hunter.py")


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60)


def test_help():
    r = run("--help")
    assert r.returncode == 0
    assert "--stop" in r.stdout and "--setup" in r.stdout and "--test" in r.stdout


def test_invalid_rarity_is_rejected():
    r = run("--stop", "Mythic")
    assert r.returncode == 2
    assert "invalid choice" in r.stderr


def test_config_has_all_positions():
    with open(hunter.CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    assert cfg["window_title"]
    for key in ("run", "rarity", "after_run"):
        x, y = cfg[key]
        assert 0 <= x <= 1 and 0 <= y <= 1, f"{key} must be relative to the window"


def test_required_data_files_exist():
    for path in (
        hunter.CONFIG_PATH,
        hunter.RUN_REF_PATH,
        hunter.CORNER_TPL_PATH,
        hunter.CORNER_MASK_PATH,
        hunter.CHARACTER_PATH,
    ):
        assert os.path.exists(path), path
