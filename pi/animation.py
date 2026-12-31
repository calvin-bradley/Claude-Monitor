"""The blocky critter and everything it gets up to.

The stage is 320x124 on screen, but it is drawn at half size (160x62 cells) as
palette numbers, one byte per cell. That keeps a cached frame to 10 KB, so every
frame of every clip can be drawn once at startup and then just looked up.

Drawing uses "units" of 4 screen pixels (2 cells), so the stage is 80 x 31 units
and half a unit is the smallest step. Every scene is a function of time in
seconds, so playback speed never depends on how often the main loop runs.
"""

import math
import threading

import numpy as np

CELL = 2                    # screen pixels per cell
CELLS_W, CELLS_H = 160, 62
STAGE_W, STAGE_H = CELLS_W * CELL, CELLS_H * CELL

COLOURS = {
    "bg": "#12151D", "night": "#0B1024", "alarm": "#6B4300", "amber": "#FFC83D",
    "body": "#D97757", "shade": "#B85C3F", "light": "#E89274", "eye": "#2A1712",
    "blush": "#F2A08C", "mouth": "#7A2E24", "white": "#F2F2F2", "grey": "#5C667C",
    "steel": "#3B4356", "key": "#AEB8CE", "glass": "#0C1A24", "desk": "#7A5640",
    "desk2": "#543A2B", "green": "#5AD19A", "leaf": "#3FA36F", "blue": "#6FB7FF",
    "deep": "#2C5FA8", "pink": "#FF7FA5", "red": "#FF5A5A", "dred": "#5A1E28",
    "zzz": "#8FA3C8", "floor": "#262C3A", "purple": "#B79CFF", "paper": "#EFE6D2",
    "ink": "#9A8F7C", "smoke": "#4A5063", "cap": "#4C6FD1", "moon": "#F5E6A8",
    "pot": "#A65E3A", "cookie": "#DDAA6A", "crust": "#B07B42",
    "witch": "#6A48B5", "straw": "#E8CC7A", "wire": "#39415A",
}
INDEX = {name: i for i, name in enumerate(COLOURS)}


def rgb565(colour):
    """'#RRGGBB' to a 16-bit RGB565 number."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return (r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3


PALETTE = np.array([rgb565(c) for c in COLOURS.values()], dtype=np.uint16)


class Canvas:
    """One stage-sized frame of palette numbers."""

    def __init__(self, background="bg", decorated=True):
        self.cells = np.full((CELLS_H, CELLS_W), INDEX[background], dtype=np.uint8)
        if decorated:
            decorate(self)

    def rect(self, x, y, w, h, colour):
        x0, y0 = math.floor(x * 2 + 0.5), math.floor(y * 2 + 0.5)
        x1, y1 = x0 + math.floor(w * 2 + 0.5), y0 + math.floor(h * 2 + 0.5)
        self.cells[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)] = INDEX[colour]

    def glyph(self, x, y, rows, colour, size=0.5):
        for j, row in enumerate(rows):
            for i, mark in enumerate(row):
                if mark != " ":
                    self.rect(x + i * size, y + j * size, size, size, colour)


ZED = ("#####", "   # ", "  #  ", " #   ", "#####")
CROSS = ("#   #", " # # ", "  #  ", " # # ", "#   #")
HEART = (" # # ", "#####", "#####", " ### ", "  #  ")
SPARK = ("  #  ", "  #  ", "#####", "  #  ", "  #  ")
SQUINT_L = ("#   ", " ## ", "   #", " ## ", "#   ")
SQUINT_R = ("   #", " ## ", "#   ", " ## ", "   #")


# ---------------------------------------------------------------- helpers

def between(t, start, length):
    return start <= t < start + length


def wave(t, period, low=0.0, high=1.0):
    """Smooth back-and-forth that starts and ends a loop at `low`."""
    return low + (high - low) * (0.5 - 0.5 * math.cos(2 * math.pi * t / period))


def ease(p):
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


def hop(t, length, height):
    p = (t % length) / length
    return 4 * height * p * (1 - p)


def scatter(n):
    """A repeatable pseudo-random number in 0..1."""
    return (math.sin(n * 127.1 + 11.7) * 43758.5453) % 1.0


# ---------------------------------------------------------------- the critter

def eyes(c, x, y, kind, look=0.0):
    left, right = x + 9, x + 17
    for i, ex in enumerate((left, right)):
        if kind == "open":
            c.rect(ex + look, y, 2, 3, "eye")
            c.rect(ex + look + 0.5, y + 0.5, 0.5, 0.5, "white")
        elif kind == "down":
            c.rect(ex + look, y + 1.5, 2, 2, "eye")
        elif kind == "wide":
            c.rect(ex - 0.5, y - 1, 3, 4.5, "eye")
            c.rect(ex, y - 0.5, 1, 1, "white")
        elif kind == "half":
            c.rect(ex - 0.5, y + 1, 3, 0.5, "shade")
            c.rect(ex + look, y + 1.5, 2, 1.5, "eye")
        elif kind == "shut":
            c.rect(ex - 0.5, y + 2, 3, 0.5, "eye")
        elif kind == "happy":
            c.rect(ex, y + 0.5, 2, 0.5, "eye")
            c.rect(ex - 0.5, y + 1, 1, 1, "eye")
            c.rect(ex + 1.5, y + 1, 1, 1, "eye")
        elif kind == "squint":
            c.glyph(ex, y, SQUINT_R if i else SQUINT_L, "eye")
        elif kind == "worried":
            c.rect(ex + look, y + 0.5, 2, 2.5, "eye")
            c.rect(ex + look + 0.5, y + 1, 0.5, 0.5, "white")
            c.rect(ex + (1 if i == 0 else 0), y - 1.5, 1.5, 0.5, "eye")
            c.rect(ex + (-0.5 if i == 0 else 1.5), y - 1, 1.5, 0.5, "eye")


def critter(c, x, y, eye="open", look=0.0, left="down", right="down",
            step=None, squash=0.0, mouth=None, blush=False, legs=True, sit=0.0,
            hat=True):
    """Draw the critter in a 28 x 24 unit box with its feet at y + 24.

    `squash` flattens the body, `sit` (0 to 4) tucks the legs in underneath.
    """
    # whole cells only, so the edges of the body never drift apart
    x, y, squash, sit = (math.floor(v * 2 + 0.5) / 2 for v in (x, y, squash, sit))
    y += sit
    top, wide = y + 7 + squash, math.floor(squash) / 2
    if legs:
        for i, lx in enumerate((6, 9, 17, 20)):
            lift = 1 if step is not None and (i + step) % 2 else 0
            c.rect(x + lx, y + 19, 2, 5 - lift - sit, "shade")
    # arms go behind the body
    for side, pose in ((0, left), (1, right)):
        def arm(ax, ay, w, h):
            c.rect(x + (28 - ax - w if side else ax), ay, w, h, "body")
        if pose == "down":
            arm(1.5, top + 6, 3, 3)
        elif pose == "low":
            arm(2, y + 17, 3, 3)
        elif pose == "out":
            arm(0, top + 5, 5, 2.5)
        elif pose == "up":
            arm(1.5, top + 3, 3, 3)
            arm(0.5, top - 1.5, 2.5, 5)
        elif pose == "high":
            arm(1.5, top + 2, 3, 3)
            arm(1.5, top - 4, 2.5, 7)
        elif pose == "side":
            arm(1.5, top + 3, 3, 3)
            arm(-1.5, top + 0.5, 3.5, 3.5)
        elif pose == "head":
            arm(1.5, top + 1, 3, 4)
            arm(2, top - 1.5, 4.5, 2.5)
    c.rect(x + 4 - wide, top, 20 + 2 * wide, y + 20 - top, "body")
    c.rect(x + 4 - wide, top, 20 + 2 * wide, 0.5, "light")
    c.rect(x + 4 - wide, y + 19, 20 + 2 * wide, 1, "shade")
    eyes(c, x, top + 3, eye, look)
    if blush:
        c.rect(x + 6, top + 6.5, 2, 1, "blush")
        c.rect(x + 20, top + 6.5, 2, 1, "blush")
    if mouth == "smile":
        c.rect(x + 12, top + 6, 0.5, 0.5, "mouth")
        c.rect(x + 12.5, top + 6.5, 3, 0.5, "mouth")
        c.rect(x + 15.5, top + 6, 0.5, 0.5, "mouth")
    elif mouth == "open":
        c.rect(x + 12.5, top + 6, 3, 2, "mouth")
        c.rect(x + 13, top + 7, 2, 1, "pink")
    elif mouth == "yawn":
        c.rect(x + 12, top + 5.5, 4, 3.5, "mouth")
        c.rect(x + 13, top + 8, 2, 1, "pink")
    elif mouth == "small":
        c.rect(x + 13, top + 6.5, 2, 1, "mouth")
    elif mouth == "sad":
        c.rect(x + 12.5, top + 6.5, 3, 0.5, "mouth")
        c.rect(x + 12, top + 7, 0.5, 0.5, "mouth")
        c.rect(x + 15.5, top + 7, 0.5, 0.5, "mouth")
    if hat and _season in HATS:
        HATS[_season](c, x, top)


def zeds(c, x, y, t, period=4.0):
    """Two Zs drifting up and away."""
    for i in range(2):
        p = (t / period + i / 2) % 1.0
        if p < 0.85:
            c.glyph(x + 5 * p + math.sin(p * 9) * 0.7, y - 8 * p, ZED, "zzz",
                    1.0 if p > 0.45 else 0.5)


def floor(c):
    c.rect(6, 29, 68, 0.5, "floor")


# ---------------------------------------------------------------- seasons

_season = ""                # what the frames being drawn right now are dressed for


def season_for(month, day):
    """The outfit for a date, or "" for no outfit."""
    today = (month, day)
    if today >= (12, 31) or today <= (1, 1):
        return "newyear"
    if month == 12:
        return "christmas"
    if today == (2, 14):
        return "valentine"
    if month <= 2:
        return "winter"
    if month <= 5:
        return "spring"
    if month <= 8:
        return "summer"
    return "halloween" if (10, 24) <= today <= (10, 31) else "autumn"


def party_hat(c, x, top):
    for i in range(13):
        half = 0.5 + i * 0.35
        c.rect(x + 14 - half, top - 6 + i / 2, half * 2, 0.5,
               ("blue", "blue", "amber", "pink", "pink", "amber")[i % 6])
    c.rect(x + 13, top - 7.5, 2, 2, "white")


def long_hat(c, x, top, colour="cap"):
    c.rect(x + 3.5, top - 1, 21, 2, "white")
    c.rect(x + 6, top - 3, 16, 2, colour)
    c.rect(x + 10, top - 5, 13, 2, colour)
    c.rect(x + 16, top - 6, 8.5, 2, colour)
    c.rect(x + 20, top - 5, 6, 3, colour)
    c.rect(x + 23.5, top - 2.5, 3, 3, "white")


def bobble_hat(c, x, top):
    c.rect(x + 6, top - 3.5, 16, 3, "cap")
    c.rect(x + 8, top - 4.5, 12, 1, "cap")
    for i in range(6):
        c.rect(x + 7 + i * 2.5, top - 2.5, 1.5, 1, "white")
    c.rect(x + 4, top - 1, 20, 2, "blue")
    c.rect(x + 12.5, top - 7, 3, 3, "white")


def heart_band(c, x, top):
    c.rect(x + 4, top, 20, 0.5, "red")
    for hx in (6, 17):
        c.rect(x + hx + 2, top - 2, 0.5, 2, "red")
        c.glyph(x + hx, top - 6.5, HEART, "pink", 1)


def flower(c, x, top):
    c.rect(x + 4, top, 20, 0.5, "leaf")
    c.rect(x + 14.5, top - 1, 2, 1, "green")
    for dx, dy in ((1.5, -4), (1.5, 0), (-0.5, -2), (3.5, -2)):
        c.rect(x + 17 + dx, top + dy, 2, 2, "pink")
    c.rect(x + 18.5, top - 2, 2, 2, "amber")


def sun_hat(c, x, top):
    c.rect(x + 8, top - 4.5, 12, 4, "straw")
    c.rect(x + 8, top - 2, 12, 1.5, "red")
    c.rect(x + 1, top - 0.5, 26, 1.5, "straw")


def leaf_crown(c, x, top):
    c.rect(x + 4, top, 20, 0.5, "pot")
    for i, colour in enumerate(("red", "amber", "cookie", "red", "amber")):
        lift = 0.5 if i % 2 else 0
        c.rect(x + 4.5 + i * 4, top - 2 - lift, 3, 2, colour)
        c.rect(x + 5.5 + i * 4, top - 3 - lift, 1, 1, colour)


def witch_hat(c, x, top):
    for i in range(12):
        half = 0.5 + i * 0.5
        c.rect(x + 14 - half + max(0, 4 - i) * 0.5, top - 7 + i / 2, half * 2, 0.5, "witch")
    c.rect(x + 8.5, top - 2, 11, 1, "amber")
    c.rect(x + 2, top - 1, 24, 1.5, "witch")


HATS = {
    "newyear": party_hat, "christmas": lambda c, x, top: long_hat(c, x, top, "red"),
    "winter": bobble_hat, "valentine": heart_band, "spring": flower, "summer": sun_hat,
    "autumn": leaf_crown, "halloween": witch_hat,
}
STRINGS = {
    "newyear": ("amber", "blue", "pink", "green"), "christmas": ("red", "amber", "green", "blue"),
    "valentine": ("pink", "red"), "halloween": ("amber", "witch"),
}


def decorate(c):
    """Bunting or lights along the top. It never moves, so it costs nothing to show."""
    colours = STRINGS.get(_season)
    if not colours:
        return
    for i in range(80):
        c.rect(i, 0.5 + 1.5 * abs(math.sin(math.pi * i / 20)), 1, 0.5, "wire")
    for i in range(20):
        x = i * 4 + 1.5
        y = 1 + 1.5 * abs(math.sin(math.pi * x / 20))
        colour = colours[i % len(colours)]
        if _season == "newyear":
            for k in range(3):
                c.rect(x - 0.5 + k / 2, y + k / 2, 2 - k, 0.5, colour)
        else:
            c.rect(x, y, 1, 1.5, colour)


def weather(c, t, length):
    """Something drifting past, looping every `length` seconds. Only for quiet scenes."""
    if _season == "newyear":
        for i, (x, y) in enumerate(((12, 11), (67, 9), (20, 8), (60, 13))):
            age = (t / length * 2 - i / 4) % 1.0 * length / 2
            if age < 1.3:
                spread = 6.5 * (1 - (1 - age / 1.3) ** 2)
                for k in range(12):
                    a = math.pi * k / 6
                    r = spread * (1 if k % 2 else 0.65)
                    c.rect(x + r * math.cos(a), y + r * math.sin(a) * 0.8 + age, 0.5,
                           0.5 if age > 0.8 else 1, PARTY[(i + k % 2) % 5])
        return
    kinds = {"christmas": ("white", "key"), "winter": ("white", "key"),
             "spring": ("pink", "blush"), "autumn": ("red", "amber", "cookie"),
             "valentine": ("pink", "red"), "halloween": ("witch", "amber")}
    if _season not in kinds:
        return
    size = 0.5 if _season in ("christmas", "winter") else 1
    for i in range(16):
        p = (t / length + scatter(i + 200)) % 1.0
        sway = math.sin(2 * math.pi * (t * 2 / length + scatter(i))) * 2
        c.rect(4 + scatter(i + 60) * 72 + sway, 4 + p * 25, size, size,
               kinds[_season][i % len(kinds[_season])])


# ---------------------------------------------------------------- desk scenes

CX, CY = 17, 4.5            # critter at the desk
DESK_Y = CY + 20
SX, SY, SW, SH = 52, 8, 17, 11   # glass of the monitor


def desk(c, t, steam=True):
    c.rect(5, DESK_Y, 70, 1.5, "desk")
    c.rect(5, DESK_Y + 1.5, 70, 1, "desk2")
    c.rect(8, DESK_Y + 2.5, 2, 4, "desk2")
    c.rect(70, DESK_Y + 2.5, 2, 4, "desk2")
    c.rect(SX - 1, SY - 1, SW + 2, SH + 2, "steel")
    c.rect(SX, SY, SW, SH, "glass")
    c.rect(SX + 7, SY + SH + 1, 3, 3, "steel")
    c.rect(SX + 4, DESK_Y - 1, 9, 1, "steel")
    c.rect(8, DESK_Y - 4.5, 4.5, 4.5, "white")
    c.rect(12.5, DESK_Y - 3.5, 1, 0.5, "white")
    c.rect(13, DESK_Y - 3, 0.5, 1.5, "white")
    c.rect(12.5, DESK_Y - 1.5, 1, 0.5, "white")
    if steam:
        for i in range(2):
            for k in range(4):
                sway = math.sin(2 * math.pi * t / 2 + k * 1.2 + i * 2) * 0.6
                c.rect(9 + i * 2 + sway, DESK_Y - 6 - k, 0.5, 1, "grey")


def keyboard(c, lit=()):
    c.rect(CX + 3, DESK_Y - 2, 22, 2, "steel")
    for i in range(10):
        c.rect(CX + 4 + i * 2, DESK_Y - 1.5, 1.5, 1,
               "amber" if i in lit else "key")


def hands(c, left_up, right_up, shift=(0, 0)):
    for hx, up, dx in ((6, left_up, shift[0]), (18, right_up, shift[1])):
        if up is not None:
            top = DESK_Y - (5.5 if up else 3.5)     # stays clear of the eyes
            c.rect(CX + hx + dx - 0.5, top - 0.5, 5, 3.5, "shade")
            c.rect(CX + hx + dx, top, 4, 2.5, "light")


TAPS = "LRLRRLRLLRLR.LRRLRLRLLRL.RLRLLR."     # 32 steps, 8 a second


def typing(c, t, eye="down", look=0.0, bob=True):
    n = int(t * 8) % len(TAPS)
    tap = TAPS[n]
    lift = 0.5 if bob and tap == "R" else 0.0
    critter(c, CX, CY, eye, look, "low", "low", squash=lift, legs=False)
    spot = int(scatter(n) * 4)
    lit = {"L": (1 + spot,), "R": (5 + spot,)}.get(tap, ())
    keyboard(c, lit)
    hands(c, tap != "L", tap != "R",
          (spot % 3 - 1 if tap == "L" else 0, spot % 3 - 1 if tap == "R" else 0))


CODE = ((0, 5, "purple", 6, "blue"), (2, 4, "green", 5, "amber"),
        (2, 7, "blue", 0, "blue"), (4, 3, "pink", 6, "green"),
        (2, 3, "purple", 4, "white"), (0, 2, "grey", 0, "grey"),
        (0, 6, "green", 4, "blue"), (2, 8, "amber", 0, "blue"))


def scene_editing(t):
    c = Canvas()
    desk(c, t)
    typing(c, t, "shut" if between(t, 2.6, 0.16) else "down",
           1.0 if between(t, 1.2, 1.0) else 0.0)
    written = t / 4 * len(CODE)
    line, part = int(written), written % 1.0
    for row in range(5):
        k = line - 4 + row
        indent, a, ca, b, cb = CODE[k % len(CODE)]
        shown = (a + b + 1) * (part if row == 4 else 1)
        y = SY + 1 + row * 2
        c.rect(SX + 1 + indent, y, min(a, shown), 1, ca)
        if shown > a + 1:
            c.rect(SX + 2 + indent + a, y, shown - a - 1, 1, cb)
        if row == 4:
            c.rect(SX + 1.5 + indent + shown, y - 0.5, 0.5, 1.5, "white")
    return c


def scene_reading(t):
    c = Canvas()
    desk(c, t)
    sweep = (t % 2.0) / 2.0
    critter(c, CX, CY, "shut" if between(t, 1.9, 0.16) else "down",
            -1 + 2 * sweep, "low", "low", squash=wave(t, 4, 0, 0.5), legs=False)
    # round reading glasses
    gy = CY + 9.5 + math.floor(wave(t, 4, 0, 0.5) * 2 + 0.5) / 2
    for gx in (CX + 7.5, CX + 15.5):
        for r in ((0, 0, 5, 0.5), (0, 5, 5, 0.5), (0, 0, 0.5, 5.5), (4.5, 0, 0.5, 5.5)):
            c.rect(gx + r[0], gy + r[1], r[2], r[3], "white")
    c.rect(CX + 12.5, gy + 2, 3, 0.5, "white")
    # an open book, with a page that turns once per loop
    by = DESK_Y - 7
    c.rect(CX + 1, by, 26, 7, "deep")
    c.rect(CX + 2, by - 0.5, 11.5, 6.5, "paper")
    c.rect(CX + 14.5, by - 0.5, 11.5, 6.5, "paper")
    for row in range(3):
        c.rect(CX + 3, by + 1 + row * 1.5, 9 - row % 2 * 2, 0.5, "ink")
        c.rect(CX + 15.5, by + 1 + row * 1.5, 7 + row % 2 * 2, 0.5, "ink")
    if between(t, 3.3, 0.6):
        p = (t - 3.3) / 0.6
        w = 11.5 * abs(math.cos(math.pi * p))
        lift = 2.5 * math.sin(math.pi * p)
        c.rect(CX + 14 + (0 if p < 0.5 else -w), by - 0.5 - lift, max(w, 0.5), 6.5, "white")
    c.rect(CX - 0.5, by + 2.5, 3, 3, "shade")
    c.rect(CX + 25.5, by + 2.5, 3, 3, "shade")
    # the file on the monitor scrolls along
    for row in range(5):
        k = row + int(t * 2)
        w = 6 + int(scatter(k % 8) * 9)
        c.rect(SX + 1, SY + 1 + row * 2, w, 1, "blue" if row == 2 else "grey")
    return c


def scene_running(t):
    c = Canvas()
    desk(c, t)
    # one big press of Enter, then watch it go
    if t < 0.5:
        critter(c, CX, CY, "down", 0, "low", "low", legs=False)
        keyboard(c)
        hands(c, False, True)
    elif t < 0.8:
        critter(c, CX, CY, "shut", 0, "low", "low", squash=1, legs=False)
        keyboard(c, (8, 9))
        hands(c, False, False, (0, 1))
    else:
        critter(c, CX, CY, "shut" if between(t, 2.8, 0.16) else "open", 1.5,
                "low", "low", squash=0.5 * (int(t * 4) % 2), legs=False)
        keyboard(c)
        hands(c, int(t * 4) % 4 == 0, int(t * 4) % 4 == 1)
    c.rect(SX, SY, SW, 1.5, "steel")
    for i, dot in enumerate(("red", "amber", "green")):
        c.rect(SX + 1 + i * 1.5, SY + 0.5, 1, 0.5, dot)
    c.glyph(SX + 1, SY + 2.5, ("#  ", " # ", "#  "), "green")
    c.rect(SX + 3.5, SY + 3, 6 if t > 0.6 else 6 * t / 0.6, 0.5, "white")
    if t > 0.8:
        p = min((t - 0.8) / 2.6, 1)
        for row in range(int(p * 3) + 1):
            if row < 3:
                c.rect(SX + 1, SY + 4.5 + row, 5 + scatter(row + 3) * 9, 0.5, "grey")
        c.rect(SX + 1, SY + 8, 15, 2, "steel")
        c.rect(SX + 1, SY + 8, 15 * p, 2, "green")
    # turning cog above the critter's screen side
    if 0.8 < t < 3.4:
        turn = int(t * 6) % 2
        gx, gy = 45, 5
        c.rect(gx - 1, gy - 1, 3, 3, "key")
        if turn:
            for dx, dy in ((0, -2), (0, 2), (-2, 0), (2, 0)):
                c.rect(gx + dx, gy + dy, 1, 1, "key")
        else:
            for dx, dy in ((-1.5, -1.5), (1.5, -1.5), (-1.5, 1.5), (1.5, 1.5)):
                c.rect(gx + dx, gy + dy, 1, 1, "key")
        c.rect(gx, gy, 1, 1, "bg")
    return c


def scene_online(t):
    c = Canvas()
    desk(c, t)
    click = between(t % 2.0, 1.4, 0.25)
    critter(c, CX, CY, "shut" if between(t, 3.0, 0.16) else "open",
            1.5 if t < 2.6 else 0.5, "low", "low", legs=False,
            mouth="small" if between(t, 1.4, 0.8) else None)
    keyboard(c)
    slide = math.sin(2 * math.pi * t / 2) * 1.5
    hands(c, False, None)
    c.rect(CX + 27 + slide, DESK_Y - 1.5, 3, 1.5, "white")     # mouse
    lift = 0 if click else 0.5
    c.rect(CX + 24, DESK_Y - 4, 3 + slide, 2, "body")
    c.rect(CX + 25.5 + slide, DESK_Y - 4 - lift, 4.5, 3, "shade")
    c.rect(CX + 26 + slide, DESK_Y - 3.5 - lift, 3.5, 2, "light")
    # spinning globe
    gx, gy = SX + 8.5, SY + 5.5
    for row in range(-9, 10):
        y = row / 2
        half = math.sqrt(max(0, 4.75 ** 2 - y * y))
        c.rect(gx - half, gy + y - 0.25, half * 2, 0.5, "deep")
    for px, py, w, h in ((0, -3, 5, 2), (1, -1, 4, 2), (3, 1, 2, 2.5), (10, -2.5, 6, 3),
                         (12, 0.5, 3, 2), (18, -3, 4, 2), (19, 1, 3, 1.5)):
        for k in range(int(w * 2)):
            a = ((px + k / 2) / 24 + t / 4) % 1.0
            if a < 0.5:
                for j in range(int(h * 2)):
                    y = py + j / 2
                    half = math.sqrt(max(0, 4.5 ** 2 - y * y))
                    c.rect(gx - math.cos(a * 2 * math.pi) * half - 0.25, gy + y - 0.25,
                           1, 0.5, "green")
    # little packets hopping between the critter and the screen
    for i in range(3):
        p = (t / 2 + i / 3) % 1.0
        c.rect(43 + 6 * p, 9 - 5 * math.sin(math.pi * p), 1, 1,
               ("blue", "amber", "pink")[i])
    return c


def scene_thinking(t):
    c = Canvas()
    desk(c, t)
    critter(c, CX, CY + 0, "shut" if between(t, 2.2, 0.16) else "open",
            1 if t < 2 else -1, "low", "low", squash=wave(t, 2, 0, 0.5), legs=False,
            mouth="small")
    keyboard(c)
    drum = int(t * 6) % 6
    hands(c, False, drum < 2)
    for bx, by, s in ((41, 9, 1), (42.5, 6.5, 1.5)):
        c.rect(bx, by, s, s, "white")
    c.rect(38, 0.5, 11, 5, "white")
    c.rect(37.5, 1, 12, 4, "white")
    for i in range(3):
        up = 0.5 if int(t * 3) % 3 == i else 0
        c.rect(40 + i * 3, 2.5 - up, 1.5, 1.5, "deep" if up else "key")
    for row in range(3):
        c.rect(SX + 1, SY + 1 + row * 2, (9, 12, 6)[row], 1, "grey")
    if int(t * 2) % 2:
        c.rect(SX + 1, SY + 7, 1, 1.5, "white")
    return c


def scene_error(t):
    c = Canvas()
    desk(c, t, steam=False)
    c.rect(SX, SY, SW, SH, "dred")
    c.glyph(SX + 6, SY + 2.5 + (0.5 if int(t * 4) % 2 else 0), CROSS, "red", 1)
    c.glyph(SX + 13, SY, ("#    ", " #   ", " ##  ", "   # ", "   ##"), "white")
    for i in range(4):                                        # smoke
        p = (t / 2 + i / 4) % 1.0
        size = 1 + 2.5 * p
        c.rect(SX + 11 + math.sin(p * 5 + i) * 1.5 - size / 2, SY - 1 - 7 * p - size / 2,
               size, size, "smoke")
    if int(t * 6) % 5 == 0:
        c.glyph(SX - 3.5, SY + 1, SPARK, "amber")
    keyboard(c)
    if t < 2.5:
        look = 1.5 if t < 1.4 else 0
        critter(c, CX, CY, "shut" if between(t, 1.3, 0.16) else "worried", look,
                "head", "head", legs=False, mouth="sad")
        p = (t % 1.25) / 1.25
        c.rect(CX + 22.5, CY + 9 + 5 * p, 1, 1.5, "blue")
        c.rect(CX + 22, CY + 9.5 + 5 * p, 2, 1, "blue")
    else:
        shake = 0.5 if int(t * 12) % 2 else -0.5
        critter(c, CX + shake, CY, "squint", 0, "head", "head", squash=1,
                legs=False, mouth="sad")
    keyboard(c)
    return c


# ---------------------------------------------------------------- floor scenes

def scene_waiting(t):
    on = t % 0.75 < 0.375
    c = Canvas("alarm" if on else "bg", decorated=False)
    edge = "amber" if on else "alarm"
    for r in ((0, 0, 80, 1.5), (0, 29.5, 80, 1.5), (0, 0, 1.5, 31), (78.5, 0, 1.5, 31)):
        c.rect(*r, edge)
    jump = hop(t, 0.75, 4)
    swing = int(t * 6) % 2
    squash = 1.0 if t % 0.75 < 0.09 else 0.0
    critter(c, 26, 5 - jump, "wide", 0, "high" if swing else "side",
            "side" if swing else "high", squash=squash, mouth="open")
    for bx in (9, 65):
        bob = 1 if on else 0
        c.rect(bx, 5 - bob, 6, 13, "amber")
        c.rect(bx + 1, 18 - bob, 4, 1.5, "amber")
        c.rect(bx + 0.5, 21.5 - bob, 5, 4.5, "amber")
    return c


PARTY = ("green", "amber", "blue", "pink", "purple", "white")


def scene_done(t):
    """5 seconds of party, then an 8 second loop: happy swaying and a few more jumps."""
    c = Canvas()
    floor(c)
    if t < 5:
        for i in range(88):                                   # two bursts of confetti
            start = scatter(i) * 0.7 + (2.5 if i >= 44 else 0)
            if t > start:
                age = t - start
                x = 40 + (scatter(i + 50) - 0.5) * 84 * min(age * 1.6, 1)
                y = 14 - 26 * age * (0.5 + scatter(i + 90) / 2) + 19 * age * age
                if y < 28.5:
                    flat = int(age * 8 + i) % 2
                    c.rect(x, y, 1.5 if flat else 0.5, 0.5 if flat else 1.5,
                           PARTY[i % 6])
        critter(c, 26, 5 - hop(t, 0.5, 4.5), "happy", 0, "high", "high",
                mouth="open", blush=True)
        return c
    t -= 5
    weather(c, t, 8)
    for i, x in enumerate((9, 69)):
        c.rect(x, 28.5, 1.5, 0.5, PARTY[i])
        c.rect(x + 4, 28.5, 0.5, 0.5, PARTY[i + 2])
    if t >= 6:
        critter(c, 26, 5 - hop(t - 6, 0.5, 4.5), "happy", 0, "high", "high",
                mouth="open", blush=True)
        return c
    sway = math.sin(2 * math.pi * t / 3)
    critter(c, 26 + sway, 5, "happy" if t < 4.2 or t > 5.2 else "open", 0,
            "down", "down", squash=0.5 + 0.5 * abs(sway), mouth="smile", blush=True)
    for i, start in enumerate((0.3, 3.2)):
        if between(t, start, 2.2):
            p = (t - start) / 2.2
            c.glyph((54, 19)[i] + math.sin(p * 7), 13 - 9 * p, HEART, "pink",
                    1 if p < 0.8 else 0.5)
    return c


def plant(c, x, happy):
    c.rect(x, 24, 7, 1, "pot")
    c.rect(x + 1, 25, 5, 4, "pot")
    up = 1 if happy else 0
    c.rect(x + 3, 17 - up, 1, 7 + up, "leaf")
    c.rect(x, 18 - up, 3, 2, "green")
    c.rect(x + 4, 20 - up, 3, 2, "green")
    c.rect(x + 2, 14 - up * 2, 3, 3, "pink" if happy else "leaf")
    if happy:
        c.rect(x + 3, 13, 1, 1, "amber")


def scene_background(t):
    """Ten second loop: check the machine, wander over, water the plant."""
    c = Canvas()
    floor(c)
    # the machine doing the actual work
    c.rect(64, 9, 11, 20, "steel")
    for row in range(4):
        c.rect(65, 10.5 + row * 4.5, 9, 3.5, "glass")
        for k in range(3):
            on = scatter(int(t * 4) + row * 7 + k * 31) > 0.45
            c.rect(66 + k * 1.5, 11 + row * 4.5, 1, 1,
                   ("green", "blue", "purple")[k] if on else "steel")
        c.rect(66, 12.5 + row * 4.5, 7, 0.5, "steel")
        c.rect(66, 12.5 + row * 4.5, 7 * ((t / (2.5 * (1 + row % 2)) + row / 4) % 1), 0.5,
               "purple")
    far, near = 35, 13
    if t < 2.0:                                               # checks the lights
        plant(c, 4, False)
        critter(c, far, 5, "shut" if between(t, 0.9, 0.16) else "open", 2,
                "down", "out" if int(t * 3) % 2 else "down")
    elif t < 4.5:                                             # off to the plant
        p = ease((t - 2) / 2.5)
        plant(c, 4, False)
        critter(c, far + (near - far) * p, 5 - 0.5 * (int(t * 6) % 2), "open", -2,
                "out", "down", step=int(t * 6))
        watering_can(c, far + (near - far) * p, 14, False)
    elif t < 7.5:                                             # gives it a drink
        happy = t > 6.0
        plant(c, 4, happy)
        critter(c, near, 5, "happy" if happy else "down", -1, "out", "down",
                mouth="smile" if happy else None, blush=happy)
        watering_can(c, near, 14, not happy)
        if not happy:
            for i in range(5):
                p = (t * 2 + i / 5) % 1.0
                c.rect(6.5 + (i % 3) * 0.8, 12 + 9 * p, 0.5, 1, "blue")
    else:                                                     # and back again
        p = ease((t - 7.5) / 2.5)
        plant(c, 4, t < 9.5)
        critter(c, near + (far - near) * p, 5 - 0.5 * (int(t * 6) % 2), "open", 2,
                "down", "down", step=int(t * 6), mouth="smile")
    return c


def watering_can(c, x, y, tipped):
    y -= 3 if tipped else 0
    c.rect(x - 3, y, 5, 4, "blue")
    c.rect(x - 2, y - 1.5, 3, 0.5, "blue")
    c.rect(x - 2, y - 1, 0.5, 1, "blue")
    c.rect(x + 0.5, y - 1, 0.5, 1, "blue")
    c.rect(x - 5, y + (1 if tipped else 0), 2.5, 1, "blue")
    c.rect(x - 6, y + (1.5 if tipped else -1), 1.5, 1.5, "blue")


def scene_idle(t):
    c = Canvas()
    floor(c)
    weather(c, t, 8)
    look = 0.0
    if between(t, 1.5, 1.4):
        look = -2.0
    elif between(t, 3.4, 1.4):
        look = 2.0
    blink = between(t, 1.4, 0.17) or between(t, 5.6, 0.17) or between(t, 5.95, 0.17)
    critter(c, 26, 5, "shut" if blink else "open", look, squash=wave(t, 2, 0, 1),
            step=int(t * 4) if between(t, 6.4, 1.0) else None)
    return c


def scene_drowsy(t):
    c = Canvas()
    floor(c)
    if t < 2.0:                                               # big yawn
        p = math.sin(math.pi * t / 2)
        critter(c, 26, 5, "shut" if p > 0.4 else "half", 0,
                "up" if p > 0.5 else "down", "down", squash=1.5 - 1.5 * p,
                mouth="yawn" if p > 0.4 else "small")
    elif t < 6.6:                                             # head sinks...
        p = (t - 2) / 4.6
        critter(c, 26, 5, "half" if p < 0.7 else "shut", 0, squash=1.5 + 2 * ease(p),
                sit=4 * ease(p))
    elif t < 7.2:                                             # ...and jerks up
        critter(c, 26, 5 - hop(t - 6.6, 0.6, 1.5), "wide", 0, squash=0)
    else:
        critter(c, 26, 5, "half", 0, squash=1.5 * (t - 7.2) / 0.8)
    return c


def scene_asleep(t):
    c = Canvas()
    floor(c)
    critter(c, 26, 5, "shut", 0, "low", "low", squash=wave(t, 4, 2, 3.5), sit=4)
    zeds(c, 52, 15, t)
    return c


STARS = [(scatter(i) * 78 + 1, scatter(i + 40) * 16 + 1) for i in range(16)]


def scene_no_sessions(t):
    """Twenty-four seconds of sleep with one peek and one stretch."""
    c = Canvas("night")
    for i, (x, y) in enumerate(STARS):
        if not (58 < x < 76 and y < 14):
            c.rect(x, y, 0.5, 0.5, "grey" if int(t + i) % 5 == 0 else "key")
    for row in range(-8, 9):
        half = math.sqrt(max(0, 4.25 ** 2 - (row / 2) ** 2))
        c.rect(67 - half, 7 + row / 2, half * 2, 0.5, "moon")
    for row in range(-7, 8):
        half = math.sqrt(max(0, 3.75 ** 2 - (row / 2) ** 2))
        c.rect(69.5 - half, 6 + row / 2, half * 2, 0.5, "night")
    c.rect(6, 29, 68, 0.5, "steel")
    squash, kind, arms, mouth, sit = wave(t, 4, 2, 3.5), "shut", "low", None, 4
    if between(t, 8, 1.6):                                    # sleepy peek
        kind = "half" if t < 9.3 else "shut"
    elif between(t, 16, 3.2):                                 # stre-e-etch
        p = math.sin(math.pi * (t - 16) / 3.2)
        squash, sit = 2 - 2 * ease(p * 1.3), 4 - 4 * ease(p * 1.3)
        arms = "high" if p > 0.45 else "low"
        mouth = "yawn" if p > 0.45 else None
    critter(c, 26, 5, kind, 0, arms, arms, squash=squash, mouth=mouth, sit=sit,
            hat=False)
    long_hat(c, 26, 12 + sum(math.floor(v * 2 + 0.5) / 2 for v in (squash, sit)))
    if not between(t, 15, 4.2):
        zeds(c, 55, 19, t)
    return c


# ---------------------------------------------------------------- playtime

def scene_pat(t):
    c = Canvas()
    floor(c)
    p = 0.5 - 0.5 * math.cos(2 * math.pi * t / 0.75)          # 1 is touching
    touching = p > 0.5
    critter(c, 26, 5, "happy", 0, squash=2 if touching else 0.5,
            mouth="smile", blush=True, hat=False)              # hat off for pats
    top = 12 + (2 if touching else 0.5)
    hy = min(top - 4 - 5 * (1 - p), top - 4)
    slide = math.sin(2 * math.pi * t / 1.5) * 2
    c.rect(41 + slide, hy - 14, 5, 14, "cap")                  # sleeve
    c.rect(40.5 + slide, hy - 1.5, 6, 1.5, "white")
    c.rect(34 + slide, hy, 12, 4, "paper")
    for i in range(3):
        c.rect(36.5 + i * 2.5 + slide, hy + 2.5, 0.5, 1.5, "ink")
    for i in range(5):
        q = t - 0.4 - i * 0.45
        if 0 < q < 1.4:
            c.glyph((16, 57, 11, 62, 19)[i] + math.sin(q * 6), 19 - 11 * q, HEART, "pink",
                    1 if q < 1 else 0.5)
    return c


def cookie(c, x, y, bites):
    for row, (a, b) in enumerate(((2, 6), (1, 7), (0, 8), (0, 8), (0, 8), (1, 7), (2, 6))):
        a += (0, 3, 5, 9)[bites]
        if a < b:
            c.rect(x + a, y + row, b - a, 1, "cookie" if row < 6 else "crust")
    for cx, cy in ((2, 2), (5, 1), (4, 4), (6, 4)):
        if cx >= (0, 3, 5, 9)[bites] + 0.5:
            c.rect(x + cx, y + cy, 1, 1, "eye")


def scene_snack(t):
    c = Canvas()
    floor(c)
    if t < 0.8:                                               # ooh, for me?
        critter(c, 26, 5, "wide", 0, "down", "out", mouth="open")
        cookie(c, 54 + 14 * (1 - ease(t / 0.8)), 14, 0)
    elif t < 3.0:                                             # three big bites
        q = (t - 0.8) / 2.2 * 3
        bites, part = int(q), q % 1
        biting = part < 0.3
        critter(c, 26 + (1 if biting else 0), 5, "happy", 0, "down", "out",
                squash=0.5 if int(t * 8) % 2 else 0,
                mouth="open" if biting or int(t * 8) % 2 else "small", blush=True)
        cookie(c, 50 if biting else 53, 14, min(bites + (0 if biting else 1), 3))
        for i in range(4):
            if part > 0.25:
                c.rect(50 + scatter(i + bites * 9) * 7, 20 + (part - 0.25) * 11, 0.5, 0.5,
                       "cookie")
    else:                                                     # delicious
        critter(c, 26, 5 - hop(t - 3, 0.5, 2), "happy", 0, "up", "up",
                mouth="smile", blush=True)
        c.glyph(56, 14 - 6 * (t - 3), HEART, "pink", 1)
    return c


NOTE = ("  ## ", "  # #", "  #  ", "###  ", "###  ")


def scene_dance(t):
    c = Canvas()
    beat = int(t * 4)
    for i in range(17):                                       # light-up floor
        c.rect(6 + i * 4, 29, 3.5, 1, PARTY[(i + beat) % 5])
    side = -1 if beat % 2 else 1
    x = 26 + 5 * math.sin(2 * math.pi * t / 2)
    critter(c, x, 5 - hop(t, 0.25, 2), "happy" if beat % 8 < 6 else "open", 0,
            "high" if side > 0 else "out", "out" if side > 0 else "high", step=beat,
            squash=1 if t % 0.25 < 0.09 else 0, mouth="open" if beat % 4 < 2 else "smile",
            blush=True)
    for i in range(4):
        p = (t / 2 + i / 4) % 1.0
        c.glyph((9, 64, 15, 69)[i] + math.sin(p * 8), 20 - 17 * p, NOTE,
                ("blue", "pink", "green", "amber")[i], 1)
    return c


# ---------------------------------------------------------------- clips

class Clip:
    """Pre-drawn frames, indexed by elapsed seconds."""

    def __init__(self, scene, seconds, fps, loop_from=0.0):
        self.fps = fps
        self.loop = round(loop_from * fps)
        self.frames = []
        seen = {}
        for i in range(round(seconds * fps)):
            cells = scene(i / fps).cells
            # identical frames share one array, so "did it change" is an `is`
            self.frames.append(seen.setdefault(cells.tobytes(), cells))
        self.unique = len(seen)

    def _index(self, n):
        count = len(self.frames)
        return n if n < count else self.loop + (n - self.loop) % (count - self.loop)

    def at(self, elapsed):
        return self.frames[self._index(int(max(elapsed, 0) * self.fps + 1e-6))]

    def next_change(self, elapsed):
        """Seconds from now until a different frame is due."""
        n = int(max(elapsed, 0) * self.fps + 1e-6)
        current = self.frames[self._index(n)]
        step = 1
        while step < self.fps and self.frames[self._index(n + step)] is current:
            step += 1
        return (n + step) / self.fps - max(elapsed, 0)


# name: scene, seconds, frames a second, where the loop restarts
CLIPS = {
    "editing": (scene_editing, 4, 12, 0),
    "reading": (scene_reading, 4, 12, 0),
    "running": (scene_running, 4, 12, 0),
    "online": (scene_online, 4, 12, 0),
    "thinking": (scene_thinking, 4, 12, 0),
    "waiting": (scene_waiting, 1.5, 12, 0),
    "done": (scene_done, 13, 12, 5),
    "error": (scene_error, 4, 12, 0),
    "background": (scene_background, 10, 12, 0),
    "idle": (scene_idle, 8, 8, 0),
    "drowsy": (scene_drowsy, 8, 8, 0),
    "asleep": (scene_asleep, 4, 5, 0),
    "none": (scene_no_sessions, 24, 6, 0),
    "pat": (scene_pat, 3, 12, 0),
    "snack": (scene_snack, 4, 12, 0),
    "dance": (scene_dance, 4, 12, 0),
}

DROWSY_AFTER, ASLEEP_AFTER = 60, 180        # seconds of idling
TRANSITION, TRANSITION_FPS = 0.35, 15


def clip_for(state, activity, elapsed):
    """Which clip to play, and how far into it we are."""
    if state == "working":
        return (activity if activity in CLIPS else "thinking"), elapsed
    if state == "idle":
        if elapsed >= ASLEEP_AFTER:
            return "asleep", elapsed - ASLEEP_AFTER
        if elapsed >= DROWSY_AFTER:
            return "drowsy", elapsed - DROWSY_AFTER
    return (state if state in CLIPS else "none"), elapsed


def draw_clips(season):
    global _season
    _season = season
    return {name: Clip(*spec) for name, spec in CLIPS.items()}


def _wipe_order():
    """When each cell flips during a transition: a blocky, ragged diagonal."""
    ys, xs = np.mgrid[0:CELLS_H, 0:CELLS_W] // 6
    noise = np.random.default_rng(7).random((CELLS_H // 6 + 1, CELLS_W // 6 + 1))
    order = (xs + ys * 0.6) + noise[ys, xs] * 9
    return (order / (order.max() + 1e-6)).astype(np.float32)


class Animator:
    """Picks the stage picture for a moment in time."""

    def __init__(self, season=""):
        self.season = season
        self.clips = draw_clips(season)
        self._redrawn = None
        self._drawing = None
        self._order = _wipe_order()
        self._name = None
        self._shown = None
        self._from = None
        self._started = 0.0

    def set_season(self, season):
        """Change outfit. The new frames are drawn on the side, then swapped in."""
        if season == self.season or self._drawing:
            return

        def draw():
            self._redrawn = (season, draw_clips(season))

        self._drawing = threading.Thread(target=draw, daemon=True)
        self._drawing.start()

    def frame(self, state, activity, elapsed, now):
        """Return (cells, seconds until the picture next changes)."""
        if self._redrawn:
            self.season, self.clips = self._redrawn
            self._redrawn = self._drawing = None
            self._name = None                     # wipe across to the new outfit
        name, t = clip_for(state, activity, elapsed)
        clip = self.clips[name]
        if name != self._name:
            self._from, self._started = self._shown, now
            self._name = name
        cells, due = clip.at(t), clip.next_change(t)
        if state == "idle":                       # don't sleep through a mood change
            for edge in (DROWSY_AFTER, ASLEEP_AFTER):
                if elapsed < edge:
                    due = min(due, edge - elapsed)
        if self._from is not None:
            p = (now - self._started) / TRANSITION
            if p >= 1 or p < 0:
                self._from = None
            else:
                cells = np.where(self._order < p, cells, self._from)
                due = min(due, 1 / TRANSITION_FPS)
        self._shown = cells
        return cells, due
