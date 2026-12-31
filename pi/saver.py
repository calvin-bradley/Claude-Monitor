"""Full-screen animations for when nothing has happened for a while.

Drawn at half size (160x120 cells) and doubled up by screen.py, like the stage.
Unlike the critter's clips these never repeat, so they are worked out as they go:
each scene keeps the slow parts ready made and only looks things up per frame.

A scene is a class whose `frame(t)` returns a 120x160 array of RGB565 colours.
"""

import math

import numpy as np

from animation import INDEX, PALETTE, ZED, Canvas, critter, rgb565, scatter

W, H = 160, 120
FPS = 12
SCENE_FOR = 60.0            # seconds before moving on to the next scene
DISSOLVE = 0.8


# ---------------------------------------------------------------- helpers

def mix(a, b, p):
    """A colour part way from '#RRGGBB' a to b."""
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - p) + int(b[i:i + 2], 16) * p):02X}"
                         for i in (1, 3, 5))


def ramp(*stops, size=256):
    """A table of colours running evenly through the stops."""
    out = []
    for i in range(size):
        p = i / (size - 1) * (len(stops) - 1)
        k = min(int(p), len(stops) - 2)
        out.append(rgb565(mix(stops[k], stops[k + 1], p - k)))
    return np.array(out, dtype=np.uint16)


def sprite(draw, recolour=None):
    """Draw on a spare canvas and cut out just what was drawn: (mask, colours)."""
    c = Canvas("bg", decorated=False)
    draw(c)
    mask = c.cells != INDEX["bg"]
    ys, xs = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    box = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    palette = PALETTE.copy()
    for name, colour in (recolour or {}).items():
        palette[INDEX[name]] = rgb565(colour)
    return mask[box], palette[c.cells[box]]


def paste(fb, picture, x, y, colour=None):
    """Put a sprite on the frame, cut off at the edges."""
    mask, pixels = picture
    x, y = int(x), int(y)
    h, w = mask.shape
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if x0 >= x1 or y0 >= y1:
        return
    cut = np.s_[y0 - y:y1 - y, x0 - x:x1 - x]
    fb[y0:y1, x0:x1][mask[cut]] = pixels[cut][mask[cut]] if colour is None else colour


def smooth_noise(rng, step):
    """Soft random clouds, 0 to 1, the size of the screen."""
    grid = rng.random((H // step + 2, W // step + 2))
    ys, xs = np.mgrid[0:H, 0:W] / step
    y, x = ys.astype(int), xs.astype(int)
    fy, fx = ys - y, xs - x
    fy, fx = fy * fy * (3 - 2 * fy), fx * fx * (3 - 2 * fx)
    return ((grid[y, x] * (1 - fx) + grid[y, x + 1] * fx) * (1 - fy)
            + (grid[y + 1, x] * (1 - fx) + grid[y + 1, x + 1] * fx) * fy)


# ---------------------------------------------------------------- scenes

class Space:
    """Flying through the stars in a helmet and jet pack."""

    STARS, STREAK = 170, 5

    def __init__(self, rng):
        clouds = smooth_noise(rng, 40) * 0.65 + smooth_noise(rng, 16) * 0.35
        clouds = np.clip((clouds - 0.35) * 2.2, 0, 1)
        self.sky = ramp("#05060F", "#0C1030", "#231347", "#43205C")[(clouds * 255).astype(int)]
        angle, far = rng.random(self.STARS) * 2 * math.pi, 0.15 + rng.random(self.STARS)
        self.x, self.y = np.cos(angle) * far, np.sin(angle) * far
        self.z = rng.random(self.STARS)
        tints = (ramp("#10142A", "#8FA3C8", "#FFFFFF"), ramp("#10142A", "#6FB7FF", "#FFFFFF"),
                 ramp("#10142A", "#FFB07A", "#FFF4DC"))
        self.tints = np.stack(tints)
        self.tint = rng.integers(0, 3, self.STARS)
        self.flyers = [[sprite(lambda c: self.flyer(c, eye, flame)) for flame in (0, 1)]
                       for eye in ("open", "shut", "happy")]

    @staticmethod
    def flyer(c, eye, flame):
        critter(c, 26, -1, eye, 0, "out", "out", mouth="smile", hat=False)
        for row in range(-20, 21):                  # the helmet
            y = row / 2
            half = 13.5 * math.sqrt(1 - (y / 10.25) ** 2)
            inner = 13 * math.sqrt(max(0, 1 - (y / 9.75) ** 2))
            c.rect(40 - half, 12 + y, max(half - inner, 0.5), 0.5, "blue")
            c.rect(40 + inner, 12 + y, max(half - inner, 0.5), 0.5, "blue")
        c.rect(31, 5, 3, 0.5, "white")
        c.rect(30, 5.5, 1, 1.5, "white")
        for x in (32, 43):                          # jet flames under the feet
            c.rect(x, 23, 5, 1.5, "steel")
            c.rect(x + 0.5, 24.5, 4, 2, "amber")
            c.rect(x + 1, 26.5, 3, 1 + flame, "red")
            c.rect(x + 1.5, 24.5, 2, 1 + flame / 2, "white")

    def frame(self, t):
        fb = self.sky.copy()
        z = (self.z - t * 0.16) % 1.0
        for k in range(self.STREAK, -1, -1):        # far end of each streak first
            depth = z + k * 0.006 + 0.02
            x = (W / 2 + self.x * 16 / depth).astype(int)
            y = (H / 2 + self.y * 16 / depth).astype(int)
            ok = (x >= 0) & (x < W - 1) & (y >= 0) & (y < H - 1)
            level = np.clip((1.05 - z) * 255 * (1 - k / (self.STREAK + 2)), 0, 255).astype(int)
            colour = self.tints[self.tint, level]
            fb[y[ok], x[ok]] = colour[ok]
            near = ok & (z < 0.3)
            fb[y[near], x[near] + 1] = colour[near]
            fb[y[near] + 1, x[near]] = colour[near]
        mood = 1 if t % 4.3 < 0.17 else 2 if t % 17 > 14 else 0
        paste(fb, self.flyers[mood][int(t * 8) % 2],
              51 + 13 * math.sin(t * 0.7), 31 + 7 * math.sin(t * 1.1))
        return fb


class Rain:
    """Falling symbols, with the critter showing through in Claude's orange."""

    COLS, ROWS, GW, GH = 40, 20, 4, 6

    def __init__(self, rng):
        glyphs = np.zeros((48, self.GH, self.GW), dtype=bool)
        glyphs[:, :5, :3] = rng.random((48, 5, 3)) < 0.55
        self.glyphs = glyphs
        self.base = rng.integers(0, 48, (self.ROWS, self.COLS))
        self.flicker = rng.integers(0, 40, (self.ROWS, self.COLS))
        self.speed = 5 + rng.random(self.COLS) * 9
        self.tail = 7 + rng.random(self.COLS) * 12
        self.phase = rng.random(self.COLS) * 60
        self.rows = np.arange(self.ROWS)[:, None]
        self.back = ramp("#04100C", "#0D4A35", "#2FA874", "#5AD19A", "#E6FFF3")
        self.front = ramp("#4A2015", "#A8502F", "#D97757", "#FFB48F", "#FFF1E8")
        self.masks = [self.outline(eye) for eye in ("open", "shut")]

    @staticmethod
    def outline(eye):
        """Where the critter is, twice its usual size: (body, eyes)."""
        mask, pixels = sprite(lambda c: critter(c, 26, 5, eye, 0, "out", "out", hat=False))
        eyes = pixels == rgb565("#2A1712")
        out = []
        for part in (mask & ~eyes, eyes):
            big = part.repeat(2, axis=0).repeat(2, axis=1)
            full = np.zeros((H, W), dtype=bool)
            y, x = (H - big.shape[0]) // 2, (W - big.shape[1]) // 2
            full[y:y + big.shape[0], x:x + big.shape[1]] = big
            out.append(full)
        return out

    def frame(self, t):
        length = self.ROWS + self.tail + 6
        behind = (self.speed * t + self.phase) % length - self.rows
        level = np.where(behind >= 0, 1 - behind / self.tail, 0)
        level = np.clip(level * 215, 0, 215)
        level[(behind >= 0) & (behind < 1)] = 255
        level = level.astype(np.uint8).repeat(self.GH, axis=0).repeat(self.GW, axis=1)
        which = (self.base + (int(t * 10) + self.flicker) // 40 * 7) % 48
        ink = self.glyphs[which].transpose(0, 2, 1, 3).reshape(H, W)
        body, eyes = self.masks[1 if t % 5 < 0.2 else 0]
        fb = np.where(ink, self.back[level], self.back[0])
        # the critter fades in and out, so it seems to form out of the rain
        shown = min(max(0.75 - 0.75 * math.cos(2 * math.pi * t / 20), 0), 1)
        if shown > 0.02:
            floor = int(105 * shown)
            fb[body] = np.where(ink, self.front[np.maximum(level, floor)],
                                self.front[0] if shown > 0.5 else self.back[0])[body]
            if shown > 0.5:
                fb[eyes] = self.back[0]
        return fb


class Night:
    """Asleep on a hill under the northern lights."""

    SKY = 96                    # rows the lights can reach

    def __init__(self, rng):
        self.cols = np.arange(W, dtype=np.float32)
        self.rows = np.arange(self.SKY)[:, None]
        # colours by how far above the lower edge (0-127) and how bright (0-31)
        table = []
        for d in range(128):
            up = d - 12
            glow = math.exp(-up / 24) if up >= 0 else max(0, 1 + up / 7)
            hue = mix("#4DF0A0", "#8A5BE0", min(max(up, 0) / 45, 1))
            table.append(ramp("#0A0F26", mix("#0A0F26", hue, min(glow, 1) * 0.9), size=32))
        self.table = np.stack(table)
        x = np.arange(W)
        hill = (99 + 7 * np.cos((x - 75) / 26) * -1 + 3 * np.sin(x / 13)).astype(int)
        back = (90 + 6 * np.sin(x / 17 + 2) + 3 * np.sin(x / 7)).astype(int)
        ys = np.arange(H)[:, None]
        self.hills = ((ys >= hill) | (ys >= back))
        self.land = np.where(ys >= hill, rgb565("#0C1512"), rgb565("#0A1220")).astype(np.uint16)
        self.land[ys[:, 0][:, None] == hill] = rgb565("#1F3A2C")
        self.sx, self.sy = rng.integers(2, W - 2, 70), rng.integers(1, 80, 70)
        self.twinkle = rng.random(70) * 6
        self.star = ramp("#2A3357", "#8FA3C8", "#FFFFFF", size=8)
        self.sleepers = [sprite(lambda c: critter(c, 26, 5, "shut", 0, "low", "low",
                                                  squash=s, sit=4, hat=False))
                         for s in (2, 2.5, 3, 3.5)]
        self.zeds = [sprite(lambda c: c.glyph(5, 5, ZED, "zzz", size)) for size in (0.5, 1.0)]
        self.ground = int(hill[60:100].min()) + 6

    def frame(self, t):
        x = self.cols
        edge = 52 + 13 * np.sin(x / 27 + t * 0.23) + 7 * np.sin(x / 11 - t * 0.37)
        shine = (0.62 + 0.38 * np.sin(x / 5.5 + 3 * np.sin(x / 19 + t * 0.4) + t * 0.8)) * (
            0.62 + 0.38 * np.sin(x / 37 - t * 0.31))
        up = np.clip(edge.astype(int) - self.rows + 12, 0, 127)
        fb = np.full((H, W), self.table[0, 0], dtype=np.uint16)
        fb[:self.SKY] = self.table[up, (shine * 31).astype(int)]
        level = (3.5 + 3.5 * np.sin(t * 1.7 + self.twinkle * 5)).astype(int)
        fb[self.sy, self.sx] = self.star[level]
        n, age = int(t // 7), t % 7 - 2                 # a shooting star now and then
        if 0 < age < 0.9:
            for k in range(14):
                sx = int(20 + scatter(n) * 90 + age * 95 - k * 1.6)
                sy = int(4 + scatter(n + 50) * 22 + age * 38 - k * 0.64)
                if 0 <= sx < W and 0 <= sy < 80 and age * 95 > k * 1.6:
                    fb[sy, sx] = self.star[max(7 - k // 2, 0)]
        np.copyto(fb, self.land, where=self.hills)
        nap = self.sleepers[int((0.5 - 0.5 * math.cos(math.pi * t / 2)) * 3.99)]
        paste(fb, nap, 52, self.ground - nap[0].shape[0])
        for i in range(2):
            p = (t / 5 + i / 2) % 1.0
            if p < 0.88:
                paste(fb, self.zeds[p > 0.45], 104 + 13 * p + 2 * math.sin(p * 9),
                      self.ground - 28 - 28 * p)
        return fb


class Bounce:
    """Round and round the screen, changing colour at every wall."""

    COATS = (("#D97757", "#B85C3F", "#E89274"), ("#5AD19A", "#3A9A6E", "#8BE8BB"),
             ("#6FB7FF", "#4A86C8", "#A5D3FF"), ("#FF7FA5", "#C9557A", "#FFAEC6"),
             ("#FFC83D", "#C9962A", "#FFDE86"), ("#B79CFF", "#8A6FD0", "#D5C6FF"))
    VX, VY = 23.0, 17.0

    def __init__(self, rng):
        self.x0, self.y0 = rng.random() * 90, rng.random() * 60
        self.looks = []
        for body, shade, light in self.COATS:
            coat = {"body": body, "shade": shade, "light": light}
            self.looks.append([sprite(lambda c: critter(
                c, 26, 5, eye, look, "out", "out", mouth="smile", step=step, hat=False,
                blush=eye == "happy"), coat)
                for eye, look, step in (("happy", 0, None), ("open", 1.5, 0), ("open", 1.5, 1),
                                        ("open", -1.5, 0), ("open", -1.5, 1))])
        self.ghosts = [[rgb565(mix("#0B0D16", body, p)) for p in (0.1, 0.17, 0.26, 0.38)]
                       for body, _, _ in self.COATS]
        self.h, self.w = self.looks[0][0][0].shape
        self.back = np.full((H, W), rgb565("#0B0D16"), dtype=np.uint16)
        self.back[4::8, 4::8] = rgb565("#1E2336")

    def at(self, t):
        """(x, y, walls hit so far, heading right, seconds since the last wall)."""
        out, hits, since = [], 0, 99.0
        for start, speed, room in ((self.x0, self.VX, W - self.w), (self.y0, self.VY, H - self.h)):
            total = start + speed * max(t, 0)
            legs, part = divmod(total, room)
            out.append(room - part if legs % 2 else part)
            hits += int(legs)
            since = min(since, part / speed if legs else 99.0)
            out.append(legs % 2 == 0)
        return out[0], out[2], hits, out[1], since

    def frame(self, t):
        fb = self.back.copy()
        for k in range(4):
            x, y, hits, _, _ = self.at(t - (4 - k) * 0.17)
            coat = hits % len(self.COATS)
            paste(fb, self.looks[coat][0], x, y, self.ghosts[coat][k])
        x, y, hits, right, since = self.at(t)
        pose = 0 if since < 0.6 else (1 if right else 3) + int(t * 5) % 2
        paste(fb, self.looks[hits % len(self.COATS)][pose], x, y)
        return fb


SCENES = {"space": Space, "rain": Rain, "night": Night, "bounce": Bounce}


class Saver:
    """Plays the scenes one after another, starting with a different one each time."""

    def __init__(self, seed=None):
        rng = np.random.default_rng(seed)
        self.scenes = [scene(rng) for scene in SCENES.values()]
        self._first = int(rng.integers(len(self.scenes))) - 1
        self._order = rng.random((H // 4, W // 4)).repeat(4, axis=0).repeat(4, axis=1)
        self._began, self._place, self._last = 0.0, -1, -1
        self._from = self._shown = None

    def start(self, cells, now):
        """Begin, dissolving out of whatever is on the screen."""
        self._first = (self._first + 1) % len(self.scenes)
        self._began, self._place, self._last = now, -1, -1
        self._shown = cells.copy()

    def frame(self, now):
        """Return (cells, seconds until the next one). Same object if nothing changed."""
        t = max(now - self._began, 0.0)
        n = int(t * FPS + 1e-6)
        due = max((n + 1) / FPS - t, 0.001)
        if n == self._last:
            return self._shown, due
        self._last = n
        t = n / FPS
        place = int(t // SCENE_FOR)
        if place != self._place:
            self._place, self._from = place, self._shown
        part = t - place * SCENE_FOR
        # t rather than part, so a scene carries on instead of starting over next time
        cells = self.scenes[(self._first + place) % len(self.scenes)].frame(t)
        if self._from is not None:
            if part < DISSOLVE:
                cells = np.where(self._order < part / DISSOLVE, cells, self._from)
            else:
                self._from = None
        self._shown = cells
        return cells, due
