"""The drawing surface: fonts, colours, and text that is measured before it is drawn.

Every text goes through Canvas.text, which logs what was drawn and the box its ink covers, so a
test can check that nothing is clipped or overlaps. Shapes with slanted edges are drawn three times
too large in a mask no bigger than they need, then reduced: Pillow has no smoothing of its own.
"""

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import theme
from PIL import Image, ImageDraw, ImageFont

from studio.model import ACCENTS, Drawn

FONTS = Path(__file__).parent / "fonts"
CAP = 0.735  # height of a capital or a digit, per unit of font size
SS = 3       # how many times too large smoothed shapes are drawn

# characters the font has; anything else would draw as an empty box or a wrong glyph
HAS = [(0x20, 0x7E), (0xA0, 0xAC), (0xAE, 0x17F), (0x2010, 0x2015), (0x2018, 0x201D), (0x2022, 0x2022), (0x2026, 0x2026),
       (0x2032, 0x2032), (0x2190, 0x2193), (0x2212, 0x2212), (0x2248, 0x2248), (0x2264, 0x2265), (0x2500, 0x257F),
       (0x2581, 0x2588), (0x25A0, 0x25CF)]


@dataclass(frozen=True)
class Tokens:
    bg: str
    surface: str      # pane bars
    border: str
    line: str         # rules between rows
    text: str
    text2: str
    field: str        # everyone else: context dots, lines and bars
    grid: str
    axis: str
    pos: str
    neg: str
    accent: str
    steps: tuple[str, ...]  # five fills, furthest below to furthest above


def tokens(mode: str, accent: str) -> Tokens:
    dark, light = ACCENTS.get(accent, ACCENTS["blue"])
    if mode == "light":
        # the same five signs on paper: pale steps take dark ink, and all clear 4.5:1
        return Tokens("#FAFAFA", "#E6E6E6", "#ABABAB", "#DADADA", "#141414", "#4F4F4F", "#8C8C8C", "#E0E0E0", "#7D7D7D",
                      "#1259A8", "#A84300", light, ("#B34E0B", "#F2C7A5", "#E3E3E3", "#B5D3F0", "#1A66B0"))
    return Tokens(theme.BG, theme.SURFACE, theme.BORDER, theme.LINE, theme.TEXT, theme.TEXT_2, theme.FIELD, theme.GRID,
                  theme.AXIS, theme.POS, theme.NEG, dark, tuple(f for _, f in theme.PCT_SCALE))


@lru_cache(maxsize=256)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    # BASIC everywhere: the other layout engine is only in some Pillow builds and turns on ligatures
    return ImageFont.truetype(str(FONTS / f"iosevka-charon-mono-{'bold' if bold else 'regular'}.ttf"), size,
                              layout_engine=ImageFont.Layout.BASIC)


def _has(ch: str) -> bool:
    return any(a <= ord(ch) <= b for a, b in HAS)


def glyphs(text) -> str:
    """`text` with only characters the font can draw. A letter it lacks becomes its base letter
    (ș -> s), or a hollow square when it has none; emoji and other symbols are dropped."""
    out = []
    for ch in unicodedata.normalize("NFC", str(text or "")):
        if ch.isspace():
            out.append(" ")
        elif _has(ch):
            out.append(ch)
        else:
            base = "".join(c for c in unicodedata.normalize("NFKD", ch) if _has(c) and not unicodedata.combining(c))
            out.append(base or ("□" if unicodedata.category(ch)[0] in "LN" else ""))
    return re.sub(r" +", " ", "".join(out)).strip()


@lru_cache(maxsize=512)
def _pitch(size: int, bold: bool) -> float:
    return font(size, bold).getlength("0")


def width(text: str, size: int, bold: bool = False) -> float:
    # one width for every character, except the long dashes, the ellipsis and some shapes
    return len(text) * _pitch(size, bold) if text.isascii() or max(text) < "\u2014" else font(size, bold).getlength(text)


def wrap(text: str, size: int, bold: bool, room: float) -> list[str]:
    """Lines no wider than `room`; a word longer than a line is broken inside."""
    lines, line = [], ""
    # a separator stays with the words before it, so no line starts with a dot
    for word in (w.replace("\u00a0", " ") for w in text.replace(" · ", "\u00a0· ").split(" ")):
        trial = f"{line} {word}" if line else word
        if width(trial, size, bold) <= room:
            line = trial
            continue
        if line:
            lines.append(line)
        while width(word, size, bold) > room and len(word) > 1:
            n = max(1, int(room // width("0", size, bold)))
            while n > 1 and width(word[:n], size, bold) > room:
                n -= 1
            lines.append(word[:n])
            word = word[n:]
        line = word
    return [*lines, line] if line or not lines else lines


@dataclass(frozen=True)
class Fit:
    """Text that has been measured: `height` is what its lines take, `cut` that it lost words."""
    lines: tuple[str, ...]
    size: int
    bold: bool
    cut: str = ""

    @property
    def lead(self) -> int:
        return round(self.size * 1.22)

    @property
    def height(self) -> int:
        """Top of the first capital to the last baseline."""
        return round(self.size * CAP) + self.lead * (len(self.lines) - 1)

    @property
    def width(self) -> float:
        return max(width(s, self.size, self.bold) for s in self.lines)

    @property
    def tail(self) -> int:
        """How far a comma or a descender in the last line hangs below its baseline."""
        return round(self.size * 0.23) if any(c in ",;gjpqy()" for c in self.lines[-1]) else 0


def fit(text, room: float, hi: float, lo: float, bold: bool = False, lines: int = 1, stack: bool = False) -> Fit:
    """`text` at the largest size from `hi` to `lo` that fits one line, then the largest that fits
    `lines` lines, then cut with "…" at `lo`. With `stack` more lines come before a smaller size."""
    text, hi, lo, room = glyphs(text), round(hi), round(lo), max(room, 1)
    hi = max(hi, lo)
    sizes = [*range(hi, lo, -2 if hi - lo < 60 else -4), lo]
    for s in sizes:
        if width(text, s, bold) <= room:
            return Fit((text,), s, bold)
        if stack and all(width(w, s, bold) <= room for w in text.split(" ")) and len(got := wrap(text, s, bold, room)) <= lines:
            return Fit(tuple(got), s, bold)
    for s in sizes if lines > 1 else ():
        got = wrap(text, s, bold, room)
        if len(got) <= lines:
            return Fit(tuple(got), s, bold)
    got = wrap(text, lo, bold, room) if lines > 1 else [text]
    last = got[lines - 1]
    while last and width(last + "…", lo, bold) > room:
        last = last[:-1]
    return Fit((*got[:lines - 1], last.rstrip(" ·,.") + "…"), lo, bold, text)


class Canvas:
    def __init__(self, size: tuple[int, int], tok: Tokens):
        self.w, self.h = size
        self.t = tok
        self.im = Image.new("RGB", size, tok.bg)
        self.d = ImageDraw.Draw(self.im)
        self.drawn = Drawn()

    # --- text ---

    def text(self, x: float, base: float, s: str, size: int, color: str = "", bold: bool = False, align: str = "l",
             halo: int = 0) -> float:
        """One line on its baseline; `align` l, m or r says which part of it `x` is. A `halo` of background
        keeps it readable over marks. Returns its width."""
        if not s:
            return 0
        f = font(size, bold)
        w = f.getlength(s)
        x = round(x - {"l": 0, "m": w / 2, "r": w}[align])
        base = round(base)
        self.d.text((x, base), s, font=f, fill=color or self.t.text, anchor="ls", stroke_width=halo, stroke_fill=self.t.bg)
        a, b, c, d = f.getbbox(s, anchor="ls")
        self.drawn.texts.append((s, (x + a, base + b, x + c, base + d)))
        return w

    def put(self, x: float, top: float, f: Fit, color: str = "", align: str = "l") -> float:
        """Fitted lines with the first capital's top at `top`. Returns the last baseline."""
        if f.cut:
            self.drawn.shortened.append(f.cut)
        base = top + f.size * CAP
        for i, s in enumerate(f.lines):
            self.text(x, base + i * f.lead, s, f.size, color, f.bold, align)
        return base + (len(f.lines) - 1) * f.lead

    def mid(self, x: float, y: float, f: Fit, color: str = "", align: str = "l") -> None:
        """Fitted lines centred on `y`."""
        self.put(x, y - f.height / 2, f, color, align)

    # --- shapes ---

    def rect(self, x0: float, y0: float, x1: float, y1: float, color: str = "", outline: str = "", width: int = 1) -> None:
        if x1 - x0 >= 0.5 and y1 - y0 >= 0.5:
            box = [round(x0), round(y0), max(round(x1) - 1, round(x0)), max(round(y1) - 1, round(y0))]
            self.d.rectangle(box, fill=color or None, outline=outline or None, width=width)

    def hline(self, x0: float, x1: float, y: float, color: str = "", w: int = 1) -> None:
        self.rect(x0, round(y - w / 2), x1, round(y - w / 2) + w, color or self.t.line)

    def vline(self, x: float, y0: float, y1: float, color: str = "", w: int = 1) -> None:
        self.rect(round(x - w / 2), y0, round(x - w / 2) + w, y1, color or self.t.line)

    def dotted(self, x0: float, y0: float, x1: float, y1: float, color: str, w: int = 2, gap: int = 8) -> None:
        """A dotted horizontal or vertical line."""
        n = int(max(x1 - x0, y1 - y0) // gap) + 1
        for i in range(n):
            x, y = (x0 + i * gap, y0) if x1 > x0 else (x0, y0 + i * gap)
            self.rect(x, y, x + w, y + w, color)

    def dashed_box(self, x0: float, y0: float, x1: float, y1: float, color: str, w: int = 2) -> None:
        for x in range(round(x0), round(x1), 14):
            for y in (y0, y1 - w):
                self.rect(x, y, min(x + 8, x1), y + w, color)
        for y in range(round(y0), round(y1), 14):
            for x in (x0, x1 - w):
                self.rect(x, y, x + w, min(y + 8, y1), color)

    def _smooth(self, box, color: str, paint) -> None:
        x0, y0, x1, y1 = (max(math.floor(box[0]), 0), max(math.floor(box[1]), 0),
                          min(math.ceil(box[2]), self.w), min(math.ceil(box[3]), self.h))
        if x1 <= x0 or y1 <= y0:
            return
        big = Image.new("L", ((x1 - x0) * SS, (y1 - y0) * SS))
        paint(ImageDraw.Draw(big), lambda p: ((p[0] - x0) * SS, (p[1] - y0) * SS))
        mask = big.reduce(SS)
        big.close()
        self.im.paste(color, (x0, y0, x1, y1), mask)
        mask.close()

    def lines(self, paths, color: str, w: float) -> None:
        """Smoothed lines through lists of points, all in one colour."""
        paths = [p for p in paths if len(p) > 1]
        if not paths:
            return
        xs, ys = [x for p in paths for x, _ in p], [y for p in paths for _, y in p]

        def paint(d, at):
            for p in paths:
                d.line([at(q) for q in p], fill=255, width=max(round(w * SS), 1), joint="curve")
        self._smooth((min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w), color, paint)

    def area(self, points, color: str) -> None:
        if len(points) > 2:
            xs, ys = [x for x, _ in points], [y for _, y in points]
            self._smooth((min(xs), min(ys), max(xs) + 1, max(ys) + 1), color, lambda d, at: d.polygon([at(p) for p in points], fill=255))

    def dots(self, points, r: float, color: str) -> None:
        points = list(points)
        if not points:
            return

        def paint(d, at):
            for x, y in points:
                a, b = at((x, y))
                d.ellipse((a - r * SS, b - r * SS, a + r * SS, b + r * SS), fill=255)
        xs, ys = [x for x, _ in points], [y for _, y in points]
        self._smooth((min(xs) - r - 1, min(ys) - r - 1, max(xs) + r + 1, max(ys) + r + 1), color, paint)

    def marker(self, x: float, y: float, size: float, color: str) -> None:
        """A triangle pointing right, its left edge at `x`: the better of two."""
        self.area([(x, y - size / 2), (x + size * 0.8, y), (x, y + size / 2)], color)

    def swatch(self, x: float, y: float, size: float, color: str) -> bool:
        """A team's colour as a small square centred on `y`, ringed when it is close to the background."""
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color or ""):
            return False
        near = theme.contrast(color, self.t.bg) < 3
        self.rect(x, y - size / 2, x + size, y + size / 2, color, self.t.axis if near else "", 2)
        return True
