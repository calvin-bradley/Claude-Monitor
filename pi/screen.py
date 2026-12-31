"""Lays out the 320x240 screen and keeps track of which parts changed.

Three separate bands, so the critter can never cover any text:
    0-61     status, clock, project, detail
    62-185   the stage (animation.py)
    186-239  usage bars
"""

import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import animation
from saver import Saver

WIDTH, HEIGHT = 320, 240
STAGE_Y = 62
FOOT_Y = 186
BAR_ROWS = (187, 212)
ROW_H, BAR_X, BAR_W, BAR_H = 24, 62, 196, 14
SLIDE = 0.8                 # seconds for a usage bar to reach a new value
SLIDE_FPS = 15

BG, TEXT, SOFT, DIM, TRACK = "#12151D", "#F2F2F2", "#C9CEDA", "#8A93A6", "#2A3040"

# While working, the title is what Claude is doing
DOING = {"editing": "Editing", "reading": "Reading", "running": "Running",
         "online": "Browsing", "thinking": "Thinking"}

TITLES = {
    "working": ("Working", "#6FB7FF"),
    "waiting": ("Needs you!", "#12151D"),
    "done": ("Done", "#5AD19A"),
    "error": ("Error", "#FF5A5A"),
    "background": ("Background", "#B79CFF"),
    "idle": ("Idle", "#C9CEDA"),
    "none": ("No sessions", "#8FA3C8"),
}

FONTS = {
    True: ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    False: ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"),
}


@lru_cache(maxsize=None)
def font(size, bold=True):
    for path in FONTS[bold]:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def to_565(image):
    rgb = np.asarray(image.convert("RGB")).astype(np.uint16)
    return (rgb[..., 0] & 0xF8) << 8 | (rgb[..., 1] & 0xFC) << 3 | rgb[..., 2] >> 3


def fit(draw, text, face, width):
    """Shorten text with an ellipsis until it fits."""
    if draw.textlength(text, font=face) <= width:
        return text
    while text and draw.textlength(text + "…", font=face) > width:
        text = text[:-1]
    return text.rstrip() + "…"


@lru_cache(maxsize=24)
def header_image(state, doing, project, detail, clock, toast):
    title, colour = TITLES[state]
    title = doing or title
    alert = state == "waiting"
    back = "#FFC83D" if alert else BG
    image = Image.new("RGB", (WIDTH, STAGE_Y), back)
    d = ImageDraw.Draw(image)
    d.text((12, 32), title, font=font(29), fill=colour, anchor="ls")
    d.text((310, 32), clock, font=font(26), fill=BG if alert else TEXT, anchor="rs")
    if toast:                                   # what a button just did
        d.rounded_rectangle((8, 38, 311, 60), 6, fill=BG if alert else TEXT)
        d.text((160, 55), toast, font=font(16), fill=TEXT if alert else BG, anchor="ms")
        return to_565(image)
    small = font(16, False)
    used = d.textlength(detail, font=small)
    d.text((308, 54), detail, font=small, fill=BG if alert else DIM, anchor="rs")
    name = font(16, alert)
    d.text((12, 54), fit(d, project, name, 284 - used), font=name,
           fill=BG if alert else SOFT, anchor="ls")
    return to_565(image)


@lru_cache(maxsize=256)
def label_image(text, width, right):
    image = Image.new("RGB", (width, ROW_H), BG)
    d = ImageDraw.Draw(image)
    d.text((width if right else 0, 18), text, font=font(15),
           fill=TEXT if right else SOFT, anchor="rs" if right else "ls")
    return to_565(image)


@lru_cache(maxsize=None)
def answer_image():
    """Deny and Allow, each next to the button that does it."""
    image = Image.new("RGB", (WIDTH, HEIGHT - FOOT_Y), BG)
    d = ImageDraw.Draw(image)
    for x, text, how, colour in ((8, "Deny", "tap", "#FF5A5A"), (164, "Allow", "hold", "#5AD19A")):
        d.rounded_rectangle((x, 5, x + 147, 48), 8, fill=colour)
        d.text((x + 74, 27), text, font=font(20), fill=BG, anchor="ms")
        d.text((x + 74, 43), how, font=font(13, False), fill=BG, anchor="ms")
    return to_565(image)


@lru_cache(maxsize=None)
def open_image():
    image = Image.new("RGB", (WIDTH, HEIGHT - FOOT_Y), BG)
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((8, 5, 311, 48), 8, fill="#FFC83D")
    d.text((160, 33), "Press any button to answer", font=font(18), fill=BG, anchor="ms")
    return to_565(image)


def wrap(draw, text, face, width, lines):
    """Split text into at most this many lines, shortening the last if needed."""
    out, words = [], text.split()
    while words and len(out) < lines - 1:
        line = words.pop(0)
        while words and draw.textlength(f"{line} {words[0]}", font=face) <= width:
            line += " " + words.pop(0)
        out.append(fit(draw, line, face, width))
    if words:
        out.append(fit(draw, " ".join(words), face, width))
    return out


def text_block(draw, text, centre, middle, width, lines, sizes, fill, bold=True):
    """Centred, wrapped text in the biggest of these sizes that shows all of it."""
    for size in sizes:
        face = font(size, bold)
        rows = wrap(draw, text, face, width, lines)
        if "…" not in "".join(rows):
            break
    step = size + 4
    y = middle - step * (len(rows) - 1) / 2
    for i, row in enumerate(rows):
        draw.text((centre, y + i * step), row, font=face, fill=fill, anchor="mm")


@lru_cache(maxsize=8)
def question_image(question, choice):
    """The question in the middle, and each option in the corner that picks it."""
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(image)
    for i, option in enumerate(question.options):
        x, y = (4, 162)[i % 2], (4, 178)[i // 2]
        picked = i == choice
        d.rounded_rectangle((x, y, x + 153, y + 57), 8, fill="#FFC83D" if picked else TRACK)
        text_block(d, option, x + 77, y + 29, 143, 2, (18, 16, 14), BG if picked else TEXT)
    text_block(d, question.text, 160, 108, 304, 4, (18, 16, 14), TEXT)
    hint = "Hold it to confirm" if choice >= 0 else "Tap to choose"
    if question.place:
        hint = f"{question.place}   {hint}"
    d.text((160, 165), hint, font=font(13, False), fill="#FFC83D", anchor="mm")
    return to_565(image)


@lru_cache(maxsize=None)
def guide_image(holding):
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(image)
    for x, y, tap, hold in ((6, 6, "Previous", "pat"), (163, 6, "Brightness", "this guide"),
                            (6, 134, "Next", "snack"), (163, 134, "Dismiss", "dance")):
        d.rounded_rectangle((x, y, x + 150, y + 99), 8, fill=TRACK)
        d.text((x + 75, y + 44), tap, font=font(20), fill=TEXT, anchor="ms")
        d.text((x + 75, y + 74), f"hold: {hold}", font=font(16, False), fill="#FFC83D",
               anchor="ms")
    d.text((238, 93), "keep holding: shut down", font=font(11, False), fill=SOFT, anchor="ms")
    if holding:
        d.text((160, 126), "Keep holding to shut down", font=font(17), fill="#FF5A5A", anchor="ms")
    else:
        d.text((160, 125), "What the buttons do", font=font(14), fill=SOFT, anchor="ms")
    return to_565(image)


@lru_cache(maxsize=None)
def off_image():
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(image)
    d.text((160, 92), "Shutting down", font=font(29), fill=TEXT, anchor="mm")
    for y, text in ((138, "Unplug once the green light"), (160, "on the Pi has stopped blinking")):
        d.text((160, y), text, font=font(16, False), fill=SOFT, anchor="mm")
    return to_565(image)


class Bar:
    """A usage bar that slides from wherever it is to its new value."""

    def __init__(self, label, y):
        self.label, self.y = label, y
        self.start = self.target = None
        self.began = 0.0
        self.drawn = ()

    def set(self, value, now):
        if value != self.target:
            self.start = self.value(now) if self.target is not None else 0.0
            self.target, self.began = value, now

    def value(self, now):
        if self.target is None:
            return 0.0
        p = min(max((now - self.began) / SLIDE, 0.0), 1.0)
        return self.start + (self.target - self.start) * (1 - (1 - p) ** 3)

    def moving(self, now):
        return self.target is not None and now - self.began < SLIDE

    def paint(self, fb, now):
        """Draw if anything visible changed; return the changed area or None."""
        value = min(max(self.value(now), 0.0), 100.0)
        text = "--" if self.target is None else f"{value:.0f}%"
        fill = round(BAR_W * value / 100)
        if self.drawn == (text, fill):
            return None
        first, self.drawn = not self.drawn, (text, fill)
        colour = "#6FB7FF" if value < 70 else "#FFC83D" if value < 90 else "#FF5A5A"
        top = self.y + (ROW_H - BAR_H) // 2
        if first:
            fb[self.y:self.y + ROW_H, :] = animation.rgb565(BG)
            fb[self.y:self.y + ROW_H, 12:60] = label_image(self.label, 48, False)
        fb[top:top + BAR_H, BAR_X:BAR_X + BAR_W] = animation.rgb565(TRACK)
        fb[top:top + BAR_H, BAR_X:BAR_X + fill] = animation.rgb565(colour)
        fb[self.y:self.y + ROW_H, 260:308] = label_image(text, 48, True)
        return (0, self.y, WIDTH, ROW_H) if first else (BAR_X, self.y, 308 - BAR_X, ROW_H)


def changed_areas(old, new, gap=6):
    """Boxes (in cells) covering what differs, split where rows are untouched."""
    diff = old != new
    rows = np.flatnonzero(diff.any(axis=1))
    if not rows.size:
        return []
    boxes = []
    for run in np.split(rows, np.flatnonzero(np.diff(rows) > gap) + 1):
        y0, y1 = int(run[0]), int(run[-1]) + 1
        cols = np.flatnonzero(diff[y0:y1].any(axis=0))
        x0, x1 = int(cols[0]), int(cols[-1]) + 1
        boxes.append((x0, y0, x1 - x0, y1 - y0))
    return boxes


class Screen:
    def __init__(self, season=""):
        self.animator = animation.Animator(season)
        self.saver = Saver()
        self.fb = np.full((HEIGHT, WIDTH), animation.rgb565(BG), dtype=np.uint16)
        self.bars = (Bar("5h", BAR_ROWS[0]), Bar("Week", BAR_ROWS[1]))
        self._header = None
        self._cells = None
        self._foot = ""
        self._cover = None          # what is covering the whole screen, if anything

    def _start_again(self):
        """Forget what is on screen, so all of it gets drawn."""
        self._header = self._cells = None
        self._foot = ""

    def _save(self, now):
        """The screensaver, in the same form as update()."""
        k = animation.CELL
        if self._cover != "saver":
            self._cover = "saver"
            self._cells = self.fb[::k, ::k].copy()
            self.saver.start(self._cells, now)
        cells, due = self.saver.frame(now)
        areas = []
        if cells is not self._cells:
            for x, y, w, h in changed_areas(self._cells, cells):
                area = (x * k, y * k, w * k, h * k)
                self.fb[area[1]:area[1] + area[3], area[0]:area[0] + area[2]] = (
                    cells[y:y + h, x:x + w].repeat(k, axis=0).repeat(k, axis=1))
                areas.append(area)
            self._cells = cells
        return areas, due

    def update(self, view, now):
        """Bring the frame up to date.

        Returns (changed areas as x, y, w, h, seconds until the next change).
        """
        cover = None
        if view.power == "off":
            cover = ("off",)
        elif view.guide:
            cover = ("guide", view.power == "hold")
        elif view.opened:
            cover = (view.question, view.choice)
        if view.saver and not cover:
            return self._save(now)
        if cover:
            if cover == self._cover:
                return [], 1.0
            self._cover = cover
            self.fb[:] = (off_image() if cover[0] == "off" else guide_image(cover[1])
                          if cover[0] == "guide" else question_image(*cover))
            return [(0, 0, WIDTH, HEIGHT)], 1.0
        if self._cover:
            self._cover = None
            self._start_again()

        areas = []
        if self._cells is None:
            areas.append((0, 0, WIDTH, HEIGHT))

        doing = DOING.get(view.activity, "") if view.state == "working" else ""
        header = (view.state, doing, view.project, view.detail, view.clock, view.toast)
        if header != self._header:
            self.fb[:STAGE_Y] = header_image(*header)
            self._header = header
            areas.append((0, 0, WIDTH, STAGE_Y))

        cells, due = self.animator.frame(
            view.play or view.state, view.activity,
            view.play_elapsed if view.play else view.elapsed, now)
        boxes = [(0, 0, animation.CELLS_W, animation.CELLS_H)]
        if self._cells is not None:
            boxes = [] if cells is self._cells else changed_areas(self._cells, cells)
        k = animation.CELL
        for x, y, w, h in boxes:
            pixels = animation.PALETTE[cells[y:y + h, x:x + w]]
            area = (x * k, STAGE_Y + y * k, w * k, h * k)
            self.fb[area[1]:area[1] + area[3], area[0]:area[0] + area[2]] = (
                pixels.repeat(k, axis=0).repeat(k, axis=1))
            areas.append(area)
        self._cells = cells

        foot = "open" if view.question else "answer" if view.ask else "bars"
        if foot != self._foot:
            self._foot = foot
            self.fb[FOOT_Y:] = (open_image() if foot == "open" else answer_image()
                                if foot == "answer" else animation.rgb565(BG))
            for bar in self.bars:
                bar.drawn = ()
            areas.append((0, FOOT_Y, WIDTH, HEIGHT - FOOT_Y))
        for bar, value in zip(self.bars, view.usage):
            bar.set(value, now)
            if view.ask:
                continue
            area = bar.paint(self.fb, now)
            if area:
                areas.append(area)
            if bar.moving(now):
                due = min(due, 1 / SLIDE_FPS)
        if areas and areas[0] == (0, 0, WIDTH, HEIGHT):
            areas = areas[:1]
        return areas, due
