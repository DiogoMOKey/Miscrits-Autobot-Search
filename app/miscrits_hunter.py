"""
Miscrits Autobot Search - automation engine
-------------------------------------------
Loop:
  click the object (images/target_*.png)
    -> item drop / nothing   -> click the object again
    -> wild Miscrit (battle) -> read its rarity
                                   selected rarity -> STOP + beep
                                   otherwise       -> Run + Yes, then click the object again

Usage:
  python app/miscrits_ui.py                                  (desktop interface)
  python app/miscrits_hunter.py [--stop Epic Legendary ...]  (command line, default: Legendary)
  python app/miscrits_hunter.py --test                       (shows what it detects right now)
  python app/miscrits_hunter.py --setup                      (calibrate Run / rarity / Yes positions)

Stop: F8, or Ctrl+C in the terminal.
"""

import argparse
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import sys
import threading
import time

# Use real pixel coordinates (must happen before mss / pynput are used)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import cv2
import mss
import numpy as np
from pynput import keyboard, mouse

# ---------------- settings you may want to tweak ----------------
# fmt: off
STOP_KEY = keyboard.Key.f8
HOVER_BEFORE_CLICK = 0.5                   # s the mouse rests on a spot before clicking
BATTLE_TIMEOUT = 6                         # s to wait for a battle after clicking the object (none = drop / cooldown)
CLICK_AGAIN_DELAY = 1.5                    # s before clicking the object again when no battle started
TARGET_CONFIDENCE = 0.70                   # min match for images/target_*.png (lower if not found, raise if misclicks)
TARGET_SCALES = (1.0, 0.9, 1.1, 0.8, 1.2)  # image sizes tried, in case the game is zoomed
CLICK_HOLD = 0.1                           # s the mouse button is held down
CHARACTER_CONFIDENCE = 0.55                # minimum match for images/character.png
UNDER_CHARACTER = (0.076, 0.53)            # object offset from the character centre, in character heights
UNDER_CHARACTER_CONFIDENCE = 0.45          # minimum match for an object partly hidden by the character
RARITY_CHECK_TIME = 2.5                    # s spent reading the rarity once a battle starts
CARD_NOT_FOUND_WAIT = 5.0                  # extra s to look for the crit card before stopping (never flees unread)
RUN_RETRY_WAIT = 3.0                       # s to wait after Run + Yes before checking the battle ended
RUN_MAX_TRIES = 10                         # Run attempts before giving up (escape can fail)
CONFIRM_POPUP_WAIT = 1.0                   # s between clicking Run and clicking Yes in the flee popup
AFTER_RUN_BUTTON_WAIT = 1.0                # s after leaving a battle before clicking the object again
BATTLE_MAX_DIFF = 30                       # max diff (0-255) from the Run button reference to count as "in battle"
STOP_RARITIES = ("Legendary",)             # default rarities to stop on (override with --stop)
# fmt: on
# ----------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
IMG_DIR = os.path.join(BASE_DIR, "images")
CHARACTER_PATH = os.path.join(IMG_DIR, "character.png")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
RUN_REF_PATH = os.path.join(DATA_DIR, "run_button_ref.png")
DEBUG_PATH = os.path.join(DATA_DIR, "debug_card_not_found.png")
CORNER_TPL_PATH = os.path.join(DATA_DIR, "rarity_corner.png")
CORNER_MASK_PATH = os.path.join(DATA_DIR, "rarity_corner_mask.png")

MSS = getattr(mss, "MSS", None) or mss.mss
MOUSE = mouse.Controller()
KEYS = keyboard.Controller()
STOP = threading.Event()


class Stopped(Exception):
    pass


def sleep(s):
    """Sleep that ends immediately when F8 is pressed."""
    if STOP.wait(s):
        raise Stopped()


# ---------------- Windows helpers ----------------
user32 = ctypes.windll.user32
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
GA_ROOT = 2


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_under_mouse():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return user32.GetAncestor(user32.WindowFromPoint(pt), GA_ROOT)


def client_rect(hwnd):
    r = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right - r.left, r.bottom - r.top


class Game:
    """The game window + positions stored as fractions of its size."""

    def __init__(self, cfg):
        self.cfg = cfg

    def refresh(self):
        hwnd = user32.FindWindowW(None, self.cfg["window_title"])
        if not hwnd:
            raise RuntimeError(f"Game window '{self.cfg['window_title']}' not found. Is the game open?")
        if user32.IsIconic(hwnd):
            raise RuntimeError("Game window is minimized.")
        self.hwnd = hwnd
        self.rect = client_rect(hwnd)
        return self.rect

    def focus(self):
        if user32.GetForegroundWindow() == self.hwnd:
            return
        KEYS.press(keyboard.Key.alt)  # Windows only lets us take focus after a key event
        KEYS.release(keyboard.Key.alt)
        user32.ShowWindow(self.hwnd, 5)
        user32.SetForegroundWindow(self.hwnd)
        time.sleep(0.3)

    def owns_point(self, pos):
        return user32.GetAncestor(user32.WindowFromPoint(wt.POINT(*pos)), GA_ROOT) == self.hwnd

    def to_screen(self, rel):
        x, y, w, h = self.rect
        return int(x + rel[0] * w), int(y + rel[1] * h)

    def to_rel(self, pos):
        x, y, w, h = self.rect
        return [(pos[0] - x) / w, (pos[1] - y) / h]

    def box(self, rel, half_w_frac, half_h_frac, min_half=4):
        x, y, w, h = self.rect
        cx, cy = self.to_screen(rel)
        hw = max(min_half, int(half_w_frac * w))
        hh = max(min_half, int(half_h_frac * h))
        return {"left": cx - hw, "top": cy - hh, "width": 2 * hw, "height": 2 * hh}


RUN_BOX = (0.035, 0.025)  # half size of the area around Run used to detect a battle


def grab(sct, box):
    """Screenshot of a screen box. Parts outside the screen come back black instead of failing."""
    scr = sct.monitors[0]
    l, t = max(box["left"], scr["left"]), max(box["top"], scr["top"])
    r = min(box["left"] + box["width"], scr["left"] + scr["width"])
    b = min(box["top"] + box["height"], scr["top"] + scr["height"])
    out = np.zeros((box["height"], box["width"], 3), np.uint8)
    if r > l and b > t:
        part = cv2.cvtColor(
            np.array(sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})), cv2.COLOR_BGRA2BGR
        )
        out[t - box["top"] : b - box["top"], l - box["left"] : r - box["left"]] = part
    return out


def off_screen(sct, rect):
    """True if part of the game window is outside the screen."""
    x, y, w, h = rect
    scr = sct.monitors[0]
    return x < scr["left"] or y < scr["top"] or x + w > scr["left"] + scr["width"] or y + h > scr["top"] + scr["height"]


# ---------------- battle detection ----------------
def battle_diff(sct, game, ref):
    cur = grab(sct, game.box(game.cfg["run"], *RUN_BOX))
    cur = cv2.resize(cur, (ref.shape[1], ref.shape[0]))
    return float(np.mean(cv2.absdiff(cur, ref)))


def in_battle(sct, game, ref):
    return battle_diff(sct, game, ref) <= BATTLE_MAX_DIFF


# ---------------- rarity detection ----------------
HUES = [
    ("red", 0, 8),
    ("orange", 8, 18),
    ("yellow", 18, 38),
    ("green", 38, 85),
    ("cyan", 85, 100),
    ("blue", 100, 130),
    ("purple", 130, 155),
    ("pink", 155, 170),
    ("red", 170, 181),
]


def colour_name(img):
    """Main colour of an image area: (name, share 0..1, (R,G,B) average)."""
    b, g, r = [int(v) for v in img.reshape(-1, 3).mean(axis=0)]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    colourful = hsv[(hsv[:, 1] >= 90) & (hsv[:, 2] >= 90)]
    if len(colourful) < 0.15 * len(hsv):
        v = hsv[:, 2].mean()
        return ("white" if v > 200 else "black" if v < 60 else "grey"), 1.0, (r, g, b)
    counts = {}
    for n, lo, hi in HUES:
        counts[n] = counts.get(n, 0) + int(np.count_nonzero((colourful[:, 0] >= lo) & (colourful[:, 0] < hi)))
    name = max(counts, key=counts.get)
    return name, counts[name] / len(colourful), (r, g, b)


CORNER_SAMPLE = (5, 6, 3, 3)  # x, y, w, h of the triangle inside the corner template
RARITY_SEARCH = (0.20, 0.12)  # half size (fraction of window) searched around the saved rarity spot
CORNER_MAX_DIFF = 900
_corner = None


def _load_corner():
    global _corner
    if _corner is None:
        tpl = cv2.imread(CORNER_TPL_PATH, cv2.IMREAD_COLOR)
        mask = cv2.imread(CORNER_MASK_PATH, cv2.IMREAD_GRAYSCALE)
        _corner = (tpl, cv2.merge([mask] * 3)) if tpl is not None and mask is not None else False
    return _corner


def rarity_triangle(sct, game):
    """Find the wild crit portrait's top-left corner near the rarity spot; return the triangle pixels (or None)."""
    corner = _load_corner()
    if not corner:
        return None
    tpl, mask = corner
    area = game.box(game.cfg["rarity"], *RARITY_SEARCH)
    x, y, w, h = game.rect
    left, top = max(area["left"], x), max(area["top"], y)
    right = min(area["left"] + area["width"], x + w)
    bottom = min(area["top"] + area["height"], y + h)
    frame = grab(sct, {"left": left, "top": top, "width": right - left, "height": bottom - top})
    best = None
    for s in (1.0, 0.9, 1.1, 0.8, 1.2):
        t = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST)
        m = mask if s == 1.0 else cv2.resize(mask, None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST)
        if t.shape[0] > frame.shape[0] or t.shape[1] > frame.shape[1]:
            continue
        res = cv2.matchTemplate(frame, t, cv2.TM_SQDIFF, mask=m)
        val, _, loc, _ = cv2.minMaxLoc(res)
        val /= max(1, np.count_nonzero(m))
        if best is None or val < best[0]:
            best = (val, loc, s)
    if best is None or best[0] > CORNER_MAX_DIFF:
        return None
    _, (lx, ly), s = best
    sx, sy, sw, sh = CORNER_SAMPLE
    px, py = lx + int(sx * s), ly + int(sy * s)
    return frame[py : py + max(2, int(sh * s)), px : px + max(2, int(sw * s))]


# triangle colour -> rarity (Legendary sits right on the orange/yellow border, so both count)
RARITY_BY_COLOUR = {
    "grey": "Common",
    "white": "Common",
    "blue": "Rare",
    "cyan": "Rare",
    "green": "Epic",
    "purple": "Exotic",
    "pink": "Exotic",
    "orange": "Legendary",
    "yellow": "Legendary",
}
RARITIES = ["Common", "Rare", "Epic", "Exotic", "Legendary"]


def rarity_of(colour):
    return RARITY_BY_COLOUR.get(colour, f"unknown ({colour})")


def rarity_colour(sct, game):
    tri = rarity_triangle(sct, game)
    if tri is None:  # fallback: sample the saved spot directly
        tri = grab(sct, game.box(game.cfg["rarity"], 0, 0, min_half=2))
    return colour_name(tri)


# ---------------- input ----------------
def click(game, pos):
    """Click like a person: approach in small steps, rest on the spot, press, hold briefly, release."""
    pos = (int(pos[0]), int(pos[1]))
    if not game.owns_point(pos):
        log("Something is covering the game window - bringing it to the front instead of clicking.")
        game.focus()
        return False
    sx, sy = MOUSE.position
    # start a little away from the target so the game sees the mouse arrive
    if abs(sx - pos[0]) + abs(sy - pos[1]) < 30:
        sx, sy = pos[0] + 25, pos[1] - 20
        MOUSE.position = (sx, sy)
        sleep(0.05)
    steps = 12
    for i in range(1, steps + 1):
        MOUSE.position = (int(sx + (pos[0] - sx) * i / steps), int(sy + (pos[1] - sy) * i / steps))
        sleep(0.015)
    sleep(HOVER_BEFORE_CLICK)
    MOUSE.position = (pos[0] + 1, pos[1])  # tiny wiggle so the game registers the hover
    sleep(0.03)
    MOUSE.position = pos
    sleep(0.05)
    MOUSE.press(mouse.Button.left)
    sleep(CLICK_HOLD)
    MOUSE.release(mouse.Button.left)
    return True


def load_targets():
    paths = sorted(glob.glob(os.path.join(IMG_DIR, "target*.png")))
    if not paths:
        sys.exit(f"No object screenshot found. Save it as {os.path.join(IMG_DIR, 'target_<name>.png')}")
    targets = []
    for p in paths:
        img = cv2.imread(p, cv2.IMREAD_COLOR)
        if img is None:
            sys.exit(f"Could not read {p}")
        targets.append((os.path.basename(p), img))
    return targets


class TargetFinder:
    """
    Finds the object in the game window and returns its centre.
    Fallbacks: under the character (when standing on it), then the last place it was found.
    """

    def __init__(self, game, targets):
        self.game = game
        self.targets = targets
        self.last_rel = None
        self.character = []
        char = cv2.imread(CHARACTER_PATH, cv2.IMREAD_COLOR)
        if char is not None:
            self.character = [char, cv2.flip(char, 1)]

    def locate(self, sct):
        x, y, w, h = self.game.rect
        frame = grab(sct, {"left": x, "top": y, "width": w, "height": h})
        best = (-1.0, None, None)
        for name, tpl in self.targets:
            for s in TARGET_SCALES:
                t = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                th, tw = t.shape[:2]
                if th > h or tw > w or th < 8 or tw < 8:
                    continue
                res = cv2.matchTemplate(frame, t, cv2.TM_CCOEFF_NORMED)
                _, val, _, loc = cv2.minMaxLoc(res)
                if val > best[0]:
                    best = (val, (loc[0] + tw // 2, loc[1] + th // 2), name)
        score, p, name = best
        if p is not None and score >= TARGET_CONFIDENCE:
            self.last_rel = (p[0] / w, p[1] / h)
            return (x + p[0], y + p[1]), f"found {name} (match {score:.2f})"

        under = self._under_character(frame)
        if under:
            (ux, uy), how = under
            return (x + ux, y + uy), how
        if self.last_rel:
            return self.game.to_screen(self.last_rel), f"not visible (best {max(score, 0):.2f}) - using last spot"
        return None, f"not found (best match {max(score, 0):.2f})"

    def _under_character(self, frame):
        """Locate the character and return ((x, y), description) of the object under it, or None."""
        if not self.character:
            return None
        fh, fw = frame.shape[:2]
        best = (-1.0, None, None)
        for tpl in self.character:  # normal + mirrored
            for s in TARGET_SCALES:
                t = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                th, tw = t.shape[:2]
                if th > fh or tw > fw:
                    continue
                res = cv2.matchTemplate(frame, t, cv2.TM_CCOEFF_NORMED)
                _, val, _, loc = cv2.minMaxLoc(res)
                if val > best[0]:
                    best = (val, loc, t.shape[:2])
        cscore, loc, (th, tw) = best if best[1] is not None else (0, None, (0, 0))
        if loc is None or cscore < CHARACTER_CONFIDENCE:
            return None
        px = int(loc[0] + tw / 2 + UNDER_CHARACTER[0] * th)
        py = int(loc[1] + th / 2 + UNDER_CHARACTER[1] * th)

        # search for the partly hidden object around that point
        r = int(th * 0.8)
        ax0, ay0 = max(0, px - r), max(0, py - r)
        area = frame[ay0 : min(fh, py + r), ax0 : min(fw, px + r)]
        obest = (-1.0, None)
        for _, tpl in self.targets:
            for s in TARGET_SCALES:
                t = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                if t.shape[0] > area.shape[0] or t.shape[1] > area.shape[1]:
                    continue
                res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
                _, val, _, oloc = cv2.minMaxLoc(res)
                if val > obest[0]:
                    obest = (val, (ax0 + oloc[0] + t.shape[1] // 2, ay0 + oloc[1] + t.shape[0] // 2))
        if obest[1] is not None and obest[0] >= UNDER_CHARACTER_CONFIDENCE:
            return obest[1], f"under your character (character {cscore:.2f}, object {obest[0]:.2f})"
        return (px, py), f"under your character (character {cscore:.2f}, object hidden)"


def start_stop_key_listener():
    def on_press(key):
        if key == STOP_KEY:
            STOP.set()
            return False

    kl = keyboard.Listener(on_press=on_press)
    kl.start()
    return kl


def alert():
    try:
        import winsound

        for _ in range(6):
            winsound.Beep(1200, 350)
            time.sleep(0.12)
    except Exception:
        print("\a")


def wait_until(pred, timeout, interval=0.25):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        sleep(interval)
    return False


# ---------------- config ----------------
def load_all():
    for p in (CONFIG_PATH, RUN_REF_PATH):
        if not os.path.exists(p):
            sys.exit(f"Missing {p}. Run --setup first.")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    ref = cv2.imread(RUN_REF_PATH, cv2.IMREAD_COLOR)
    return cfg, ref


# ---------------- hunt ----------------
def hunt(stop_rarities):
    cfg, ref = load_all()
    game = Game(cfg)
    finder = TargetFinder(game, load_targets())
    kl = start_stop_key_listener()
    log(f"Stopping on: {', '.join(stop_rarities)}. Starting in 3 s. F8 = stop.")
    battles = drops = 0
    warned = False
    try:
        sleep(3)
        with MSS() as sct:
            while True:
                try:
                    game.refresh()
                    game.focus()
                except RuntimeError as e:
                    log(str(e) + " Retrying in 3 s...")
                    sleep(3)
                    continue
                if off_screen(sct, game.rect):
                    if not warned:
                        log(
                            "WARNING: part of the game window is OFF SCREEN - the rarity can't be read there. "
                            "Move the game window fully onto the screen."
                        )
                        warned = True
                else:
                    warned = False

                if not in_battle(sct, game, ref):
                    pos, how = finder.locate(sct)
                    if pos is None:
                        log(f"Object {how}. Make sure it's visible. Retrying...")
                        sleep(1)
                        continue
                    log(f"Clicking object at {pos}: {how}")
                    if not click(game, pos):
                        continue
                    if not wait_until(lambda: in_battle(sct, game, ref), BATTLE_TIMEOUT):
                        drops += 1
                        log(f"No crit (item drop or cooldown #{drops}). Clicking again...")
                        sleep(CLICK_AGAIN_DELAY)
                        continue

                battles += 1
                rarity, colour, rgb = "unknown (card not found)", "-", ()
                end = time.time() + RARITY_CHECK_TIME
                while time.time() < end or (colour == "-" and time.time() < end + CARD_NOT_FOUND_WAIT):
                    tri = rarity_triangle(sct, game)
                    if tri is not None:
                        colour, _, rgb = colour_name(tri)
                        rarity = rarity_of(colour)
                        if rarity in stop_rarities:
                            break
                    sleep(0.2)

                if colour == "-":  # never flee from a crit that couldn't be checked
                    x, y, w, h = game.rect
                    cv2.imwrite(DEBUG_PATH, grab(sct, {"left": x, "top": y, "width": w, "height": h}))
                    log(
                        f"Battle #{battles}: could NOT read the rarity - stopping instead of running away. "
                        f"Screenshot saved to {DEBUG_PATH}"
                    )
                    alert()
                    return

                if rarity in stop_rarities:
                    log(f"Battle #{battles}: {rarity} ({colour} RGB{rgb})  *** FOUND! Stopping. ***")
                    alert()
                    return

                log(f"Battle #{battles}: {rarity} ({colour} RGB{rgb}) -> running...")
                for attempt in range(1, RUN_MAX_TRIES + 1):
                    click(game, game.to_screen(cfg["run"]))
                    sleep(CONFIRM_POPUP_WAIT)
                    click(game, game.to_screen(cfg["after_run"]))  # Yes in the flee popup
                    if wait_until(lambda: not in_battle(sct, game, ref), RUN_RETRY_WAIT):
                        break
                    log(f"   still in battle - Run + Yes again ({attempt})")
                else:
                    log("Could not leave the battle. Stopping so you can check.")
                    alert()
                    return
                sleep(AFTER_RUN_BUTTON_WAIT)
    except Stopped:
        log("Stopped (F8).")
    finally:
        kl.stop()


# ---------------- setup / test ----------------
def setup():
    os.makedirs(DATA_DIR, exist_ok=True)
    cfg = json.load(open(CONFIG_PATH, encoding="utf-8")) if os.path.exists(CONFIG_PATH) else {}
    print("=== SETUP ===  (keep this terminal focused; just HOVER over the game and press Enter)\n")

    input("1) In a battle, hover over the RUN button and press Enter...")
    title = window_title(window_under_mouse())
    if not title or "Visual Studio Code" in title or "PowerShell" in title:
        sys.exit(f"The mouse was over '{title}', not the game. Try again.")
    cfg["window_title"] = title
    game = Game(cfg)
    game.refresh()
    cfg["run"] = game.to_rel(MOUSE.position)
    x, y, w, h = game.rect
    MOUSE.position = (x + int(w * 0.02), y + int(h * 0.5))
    time.sleep(0.3)
    with MSS() as sct:
        cv2.imwrite(RUN_REF_PATH, grab(sct, game.box(cfg["run"], *RUN_BOX)))

    input("2) Hover over the wild crit's RARITY triangle (top-left of its portrait) and press Enter...")
    cfg["rarity"] = game.to_rel(MOUSE.position)

    input("3) Click Run in the game. In the 'flee this battle?' popup, hover over YES and press Enter...")
    cfg["after_run"] = game.to_rel(MOUSE.position)

    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    print(f"Saved to {CONFIG_PATH}")


def test():
    cfg, ref = load_all()
    game = Game(cfg)
    game.refresh()
    game.focus()
    with MSS() as sct:
        d = battle_diff(sct, game, ref)
        tri = rarity_triangle(sct, game)
        name, _, rgb = rarity_colour(sct, game)
    print(f"Window      : '{cfg['window_title']}' at {game.rect}")
    with MSS() as sct:
        pos, how = TargetFinder(game, load_targets()).locate(sct)
    print(f"Object      : {how}" + (f" at {pos}" if pos else ""))
    print(f"In battle   : {'YES' if d <= BATTLE_MAX_DIFF else 'no'}  (diff {d:.1f}, max {BATTLE_MAX_DIFF})")
    print(
        f"Rarity      : {rarity_of(name)} ({name} RGB{rgb}) "
        f"{'(triangle found)' if tri is not None else '(card not found)'}"
    )
    print(
        f"Run at {game.to_screen(cfg['run'])}, Yes at "
        f"{game.to_screen(cfg['after_run']) if 'after_run' in cfg else 'not set'}"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Miscrits rarity hunter")
    ap.add_argument("--setup", action="store_true", help="point at Run, rarity triangle and Yes")
    ap.add_argument("--test", action="store_true", help="show what is detected right now")
    ap.add_argument(
        "--stop",
        nargs="+",
        metavar="RARITY",
        type=str.capitalize,
        choices=RARITIES[1:],
        default=list(STOP_RARITIES),
        help="rarities that stop the script: Rare Epic Exotic Legendary (default: Legendary)",
    )
    args = ap.parse_args()
    try:
        if args.setup:
            setup()
        elif args.test:
            test()
        else:
            hunt(args.stop)
    except KeyboardInterrupt:
        log("Stopped (Ctrl+C).")
