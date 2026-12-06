import shutil
import sys
import tkinter as tk

import pytest

import miscrits_hunter as hunter
import miscrits_ui as ui


@pytest.fixture(scope="session")
def tk_root():
    # one Tk for the whole run: creating many Tk instances is flaky on some Windows Python builds
    try:
        root = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"no display: {e}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(tk_root, monkeypatch):
    # App redirects stdout and replaces hunter.load_targets; monkeypatch restores both afterwards
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(hunter, "load_targets", hunter.load_targets)
    win = tk.Toplevel(tk_root)
    win.withdraw()
    yield ui.App(win)
    win.destroy()


@pytest.fixture
def images(tmp_path, monkeypatch):
    src = hunter.load_targets()[0][1]
    for name in ("target_a.png", "target_b.png", "Old_target.png", "character.png"):
        shutil.copy(hunter.CHARACTER_PATH, tmp_path / name)
    import cv2

    cv2.imwrite(str(tmp_path / "target_a.png"), src)
    monkeypatch.setattr(hunter, "IMG_DIR", str(tmp_path))
    return tmp_path


def test_live_choice():
    c = ui.LiveChoice()
    c.items = ("Epic", "Legendary")
    assert "Epic" in c and "Rare" not in c
    assert list(c) == ["Epic", "Legendary"]


def test_queue_writer_skips_empty():
    import queue

    q = queue.Queue()
    w = ui.QueueWriter(q)
    w.write("")
    w.write("hello")
    assert q.get_nowait() == "hello" and q.empty()


def test_default_choice_is_legendary(app):
    assert app.choice.items == tuple(hunter.STOP_RARITIES)


def test_pick_updates_choice(app):
    app.pick(["Rare", "Exotic"])
    assert app.choice.items == ("Rare", "Exotic")
    app.pick([])
    assert app.choice.items == ()


def test_start_requires_a_rarity(app):
    app.pick([])
    app.start()
    assert app.worker is None


def test_target_list_only_target_files(app, images):
    app.scan_targets()
    assert list(app.target_box["values"]) == ["target_a.png", "target_b.png", app.ALL_TARGETS]


def test_load_selected_single_and_all(app, images):
    app.scan_targets()
    app.target_var.set("target_b.png")
    assert [n for n, _ in hunter.load_targets()] == ["target_b.png"]
    app.target_var.set(app.ALL_TARGETS)
    assert [n for n, _ in hunter.load_targets()] == ["target_a.png", "target_b.png"]


def test_preview_shown(app, images):
    app.scan_targets()
    app.target_var.set("target_a.png")
    app.show_preview()
    assert app.preview_img is not None
    assert max(app.preview_img.width(), app.preview_img.height()) <= 45


def test_no_targets_exits(app, tmp_path, monkeypatch):
    monkeypatch.setattr(hunter, "IMG_DIR", str(tmp_path))
    with pytest.raises(SystemExit):
        hunter.load_targets()
