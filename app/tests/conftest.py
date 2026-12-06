import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import miscrits_hunter as hunter  # noqa: E402


class FakeScreen:
    """Stands in for an mss instance: grab() returns slices of an in-memory BGR screen."""

    def __init__(self, img):
        self.img = img
        h, w = img.shape[:2]
        self.monitors = [{"left": 0, "top": 0, "width": w, "height": h}]

    def grab(self, box):
        l, t = box["left"], box["top"]
        part = self.img[t : t + box["height"], l : l + box["width"]]
        alpha = np.full(part.shape[:2] + (1,), 255, np.uint8)
        return np.concatenate([part, alpha], axis=2)


def noise_screen(w=1200, h=800, seed=0):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


def make_game(rect=(100, 50, 800, 600)):
    with open(hunter.CONFIG_PATH, encoding="utf-8") as f:
        cfg = __import__("json").load(f)
    game = hunter.Game(cfg)
    game.rect = rect
    return game


@pytest.fixture(autouse=True)
def reset_stop():
    hunter.STOP.clear()
    yield
    hunter.STOP.clear()
