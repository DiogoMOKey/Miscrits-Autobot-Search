import cv2
import numpy as np
import pytest

import miscrits_hunter as hunter
from conftest import FakeScreen, make_game, noise_screen


def hsv_colour(hue, sat=255, val=255):
    """BGR colour for an OpenCV hue (0-180)."""
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[[hue, sat, val]]]), cv2.COLOR_HSV2BGR)[0, 0])


def solid(bgr, size=6):
    return np.full((size, size, 3), bgr, np.uint8)


# ---------------- colours / rarities ----------------
@pytest.mark.parametrize(
    "hue, expected",
    [
        (4, "red"),
        (13, "orange"),
        (28, "yellow"),
        (60, "green"),
        (92, "cyan"),
        (115, "blue"),
        (142, "purple"),
        (162, "pink"),
    ],
)
def test_colour_name_hues(hue, expected):
    name, share, _ = hunter.colour_name(solid(hsv_colour(hue)))
    assert name == expected
    assert share == 1.0


@pytest.mark.parametrize("value, expected", [(240, "white"), (128, "grey"), (20, "black")])
def test_colour_name_greys(value, expected):
    assert hunter.colour_name(solid((value, value, value)))[0] == expected


def test_colour_name_returns_rgb_average():
    _, _, rgb = hunter.colour_name(solid((10, 20, 30)))
    assert rgb == (30, 20, 10)


@pytest.mark.parametrize(
    "colour, rarity",
    [
        ("grey", "Common"),
        ("white", "Common"),
        ("blue", "Rare"),
        ("cyan", "Rare"),
        ("green", "Epic"),
        ("purple", "Exotic"),
        ("pink", "Exotic"),
        ("orange", "Legendary"),
        ("yellow", "Legendary"),
    ],
)
def test_rarity_of(colour, rarity):
    assert hunter.rarity_of(colour) == rarity


def test_rarity_of_unknown():
    assert hunter.rarity_of("red") == "unknown (red)"


def test_every_rarity_has_a_colour():
    assert set(hunter.RARITY_BY_COLOUR.values()) == set(hunter.RARITIES)


# ---------------- screen capture ----------------
def test_grab_inside_screen():
    screen = noise_screen()
    out = hunter.grab(FakeScreen(screen), {"left": 10, "top": 20, "width": 30, "height": 40})
    assert np.array_equal(out, screen[20:60, 10:40])


def test_grab_partly_off_screen_is_black_outside():
    screen = noise_screen(200, 100)
    out = hunter.grab(FakeScreen(screen), {"left": 180, "top": 90, "width": 40, "height": 20})
    assert out.shape == (20, 40, 3)
    assert np.array_equal(out[:10, :20], screen[90:100, 180:200])
    assert not out[10:].any() and not out[:, 20:].any()


def test_grab_fully_off_screen_is_black():
    out = hunter.grab(FakeScreen(noise_screen(200, 100)), {"left": 500, "top": 500, "width": 8, "height": 8})
    assert out.shape == (8, 8, 3) and not out.any()


@pytest.mark.parametrize(
    "rect, expected",
    [
        ((0, 0, 1200, 800), False),
        ((100, 100, 500, 500), False),
        ((1000, 100, 400, 300), True),
        ((-5, 0, 100, 100), True),
        ((0, 700, 100, 200), True),
    ],
)
def test_off_screen(rect, expected):
    assert hunter.off_screen(FakeScreen(noise_screen()), rect) is expected


# ---------------- window geometry ----------------
def test_game_relative_positions_round_trip():
    game = make_game((100, 50, 800, 600))
    assert game.to_screen((0.5, 0.5)) == (500, 350)
    assert game.to_rel((500, 350)) == [0.5, 0.5]


def test_game_box_is_centred_with_minimum_size():
    game = make_game((0, 0, 800, 600))
    assert game.box((0.5, 0.5), 0.1, 0.1) == {"left": 320, "top": 240, "width": 160, "height": 120}
    assert game.box((0.5, 0.5), 0, 0, min_half=2) == {"left": 398, "top": 298, "width": 4, "height": 4}


# ---------------- battle detection ----------------
def screen_with_run_button(game, ref):
    screen = noise_screen()
    box = game.box(game.cfg["run"], *hunter.RUN_BOX)
    screen[box["top"] : box["top"] + box["height"], box["left"] : box["left"] + box["width"]] = cv2.resize(
        ref, (box["width"], box["height"])
    )
    return screen


def test_in_battle_when_run_button_visible():
    game = make_game()
    _, ref = hunter.load_all()
    assert hunter.in_battle(FakeScreen(screen_with_run_button(game, ref)), game, ref)


def test_not_in_battle_without_run_button():
    game = make_game()
    _, ref = hunter.load_all()
    assert not hunter.in_battle(FakeScreen(noise_screen()), game, ref)


# ---------------- rarity triangle ----------------
def screen_with_card(game, triangle_bgr):
    """Noise screen with the rarity corner drawn near the saved rarity spot."""
    tpl = cv2.imread(hunter.CORNER_TPL_PATH, cv2.IMREAD_COLOR).copy()
    sx, sy, sw, sh = hunter.CORNER_SAMPLE
    tpl[sy : sy + sh, sx : sx + sw] = triangle_bgr
    screen = noise_screen()
    x, y = game.to_screen(game.cfg["rarity"])
    x, y = x - 5, max(game.rect[1], y - 10)
    screen[y : y + tpl.shape[0], x : x + tpl.shape[1]] = tpl
    return screen


@pytest.mark.parametrize(
    "bgr, rarity",
    [
        ((128, 128, 128), "Common"),
        (hsv_colour(115), "Rare"),
        (hsv_colour(60), "Epic"),
        (hsv_colour(142), "Exotic"),
        (hsv_colour(20), "Legendary"),
    ],
)
def test_rarity_triangle_reads_each_rarity(bgr, rarity):
    game = make_game()
    tri = hunter.rarity_triangle(FakeScreen(screen_with_card(game, bgr)), game)
    assert tri is not None
    assert hunter.rarity_of(hunter.colour_name(tri)[0]) == rarity


def test_rarity_triangle_none_without_card():
    game = make_game()
    assert hunter.rarity_triangle(FakeScreen(noise_screen()), game) is None


def test_corner_template_and_mask_match():
    tpl = cv2.imread(hunter.CORNER_TPL_PATH)
    mask = cv2.imread(hunter.CORNER_MASK_PATH, cv2.IMREAD_GRAYSCALE)
    assert tpl is not None and mask is not None
    assert tpl.shape[:2] == mask.shape
    sx, sy, sw, sh = hunter.CORNER_SAMPLE
    assert not mask[sy : sy + sh, sx : sx + sw].any(), "the triangle must not be part of the mask"


# ---------------- object finder ----------------
def test_load_targets_reads_all_target_images():
    targets = hunter.load_targets()
    assert targets
    assert all(name.lower().startswith("target") and img.ndim == 3 for name, img in targets)


def test_target_finder_returns_centre_of_object():
    game = make_game()
    name, tpl = hunter.load_targets()[0]
    screen = noise_screen()
    ox, oy = 400, 300  # screen position of the object's top-left
    screen[oy : oy + tpl.shape[0], ox : ox + tpl.shape[1]] = tpl
    finder = hunter.TargetFinder(game, [(name, tpl)])
    pos, how = finder.locate(FakeScreen(screen))
    assert pos == (ox + tpl.shape[1] // 2, oy + tpl.shape[0] // 2)
    assert name in how


def test_target_finder_uses_last_spot_when_object_hidden():
    game = make_game()
    finder = hunter.TargetFinder(game, hunter.load_targets()[:1])
    finder.character = []
    finder.last_rel = (0.5, 0.5)
    pos, how = finder.locate(FakeScreen(noise_screen()))
    assert pos == game.to_screen((0.5, 0.5))
    assert "last spot" in how


def test_target_finder_not_found():
    game = make_game()
    finder = hunter.TargetFinder(game, hunter.load_targets()[:1])
    finder.character = []
    pos, how = finder.locate(FakeScreen(noise_screen()))
    assert pos is None and "not found" in how


def test_target_finder_looks_under_character():
    game = make_game()
    finder = hunter.TargetFinder(game, hunter.load_targets()[:1])
    char = finder.character[0]
    screen = noise_screen()
    cx, cy = 500, 300
    screen[cy : cy + char.shape[0], cx : cx + char.shape[1]] = char
    pos, how = finder.locate(FakeScreen(screen))
    assert "under your character" in how
    th, tw = char.shape[:2]
    expected = (
        game.rect[0] + int(cx - game.rect[0] + tw / 2 + hunter.UNDER_CHARACTER[0] * th),
        game.rect[1] + int(cy - game.rect[1] + th / 2 + hunter.UNDER_CHARACTER[1] * th),
    )
    assert abs(pos[0] - expected[0]) <= th and abs(pos[1] - expected[1]) <= th


# ---------------- helpers ----------------
def test_sleep_raises_when_stopped():
    hunter.STOP.set()
    with pytest.raises(hunter.Stopped):
        hunter.sleep(5)


def test_wait_until_true_and_timeout():
    assert hunter.wait_until(lambda: True, 1)
    assert not hunter.wait_until(lambda: False, 0.3, interval=0.05)
