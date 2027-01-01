"""Content + Spec -> a finished image, one function per template.

Every template draws inside the same frame: the site's bar, a title, one or more ruled panes, and a
footer with the scope, notes and credit. The footer is measured first and the panes get what is
left, so a long scope makes the chart smaller and never loses a word. Sizes are in units of `u`,
which is 1 on the 1080 square: nothing in a pane is under 22u and the accent marks one thing.
"""

import io
import math
import re
from dataclasses import dataclass, replace

import theme
from PIL import Image

from studio.draw import CAP, Canvas, fit, glyphs, tokens, width, wrap
from studio.model import SITE, SIZES, SUBTITLE_MAX, TITLE_MAX, Card, Content, Drawn, Figure, Spec, Zone, clean

UNIT = {"square": 1.0, "wide": 1.12, "story": 1.12}
MARGIN = {"square": 44, "wide": 52, "story": 48}
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
MISSING = {"", "nan", "none", "nat", "<na>", "inf", "-inf"}


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class Page:
    """What every template function is given besides the canvas."""
    content: Content
    spec: Spec
    u: float
    m: int

    @property
    def wide(self) -> bool:
        return self.spec.size == "wide"

    @property
    def story(self) -> bool:
        return self.spec.size == "story"


def real(v) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


def said(text) -> str:
    """A number as the source wrote it; a missing one is a dash."""
    t = glyphs(text)
    return "–" if t.lower() in MISSING else t


def number(v: float, fmt: str) -> str:
    """A number for an axis, without a sign on zero."""
    try:
        s = format(v, fmt)
        return s if any(c in "123456789" for c in s) else format(0.0, fmt)
    except (ValueError, TypeError):
        return f"{v:g}"


def common(texts, room: float, hi: float, lo: float, bold: bool = False) -> int:
    """The largest one size at which all of `texts` fit `room`."""
    longest = max(texts, key=lambda s: width(s, 40, bold), default="")
    return fit(longest, room, hi, lo, bold).size


# --- the frame -------------------------------------------------------------------------------------

def _footer(c: Canvas, p: Page) -> float:
    """Scope, notes, date and credit along the bottom, whole. Returns where it starts."""
    u, m, k = p.u, p.m, p.content
    notes = [n for n in map(glyphs, k.notes) if n]
    room = c.w - 2 * m
    limit = 0.30 * c.h
    for size in range(round(20 * u), 9, -1):
        lead = round(size * 1.32)
        # a wide image can set the scope beside its notes, when that takes fewer lines
        layouts = [(room, 0.0)] + ([(room * 0.48, room * 0.52)] if p.wide and notes else [])
        tried = []
        for left, shift in layouts:
            scope = wrap(glyphs(k.scope), size, True, left) if glyphs(k.scope) else []
            lines = [s for n in notes for s in wrap(n, size, False, room - shift)]
            tried.append((max(len(scope), len(lines)) if shift else len(scope) + len(lines), shift, scope, lines))
        body, shift, scope, lines = min(tried, key=lambda q: q[0])
        h = 14 * u + body * lead + 8 * u + lead + 14 * u
        if h <= limit:
            break
    top = c.h - h
    c.hline(0, c.w, top, c.t.border, 2)
    y = top + 14 * u + size * 0.95
    for i, s in enumerate(scope):
        c.text(m, y + i * lead, s, size, c.t.text, True)
    for i, s in enumerate(lines):
        c.text(m + shift, y + (i if shift else i + len(scope)) * lead, s, size, c.t.text2)
    y += body * lead + 8 * u
    c.hline(m, c.w - m, y - size * 0.95 - 4 * u, c.t.line)
    c.text(m, y, k.credit, size, c.t.text2)
    return top


def _head(c: Canvas, p: Page, title_size: float = 62) -> float:
    """The site's bar and the title. Returns where the panes start."""
    u, m = p.u, p.m
    date = glyphs(p.content.updated)
    bar, size = round(50 * u), round(23 * u)
    room = c.w - 2 * m
    tab = m + width(SITE, size, True) + 22 * u
    beside = tab + 30 * u + width(date, size) <= c.w - m
    lines = [] if beside or not date else wrap(date, size, False, room)
    # the site's name is a tab in reverse video, like the current page's in its own bar
    c.rect(0, 0, tab, bar, c.t.text)
    c.text(m, bar / 2 + size * CAP / 2, SITE, size, c.t.bg, True)
    if beside:
        c.text(c.w - m, bar / 2 + size * CAP / 2, date, size, c.t.text2, False, "r")
    c.hline(0, c.w, bar, c.t.border, 2)
    for i, s in enumerate(lines):
        c.text(m, bar + size * 1.3 + i * size * 1.3, s, size, c.t.text2)
    y = bar + len(lines) * size * 1.3 + 32 * u

    k = p.content
    # an edited title with nothing the font can draw leaves the data's own title
    typed, sub = glyphs(clean(p.spec.title, TITLE_MAX)), glyphs(clean(p.spec.subtitle, SUBTITLE_MAX))
    title = typed if typed.strip("□ ") else glyphs(k.title)
    sub = sub if sub.strip("□ ") else glyphs(k.subtitle)
    inset = 26 * u
    if title:
        f = fit(title, room - inset, title_size * u, 0.72 * title_size * u, True)
        if f.cut:
            f = fit(title, room - inset, 0.82 * title_size * u, 0.5 * title_size * u, True, 3)
        c.rect(m, y, m + 10 * u, y + f.height, c.t.accent)
        c.put(m + inset, y, f)
        y += f.height + 20 * u
    if sub:
        f = fit(sub, room - (inset if title else 0), 28 * u, 24 * u, False, 3)
        c.put(m + (inset if title else 0), y, f, c.t.text2)
        y += f.height + 8 * u
    return y + 20 * u


def _bar(c: Canvas, p: Page, x0: float, x1: float, y: float, title: str, hint: str = "") -> float:
    """A pane's title bar from edge to edge. The hint wraps below when there's no room beside."""
    u = p.u
    size = round(22 * u)
    a, b = x0 + (p.m if x0 == 0 else 22 * u), x1 - (p.m if x1 == c.w else 22 * u)
    title, hint = glyphs(title).upper(), glyphs(hint)
    one = not hint or width(title, size, True) + 28 * u + width(hint, size) <= b - a
    f = fit(title, b - a, size, size, True, 2) if title else None
    under = fit(hint, b - a, size, size, False, 3) if not one else None
    h = round(18 * u + (f.height if f else size * CAP) + (under.height + 12 * u if under else 0))
    c.rect(x0, y, x1, y + h, c.t.surface)
    c.hline(x0, x1, y, c.t.border)
    if f:
        c.put(a, y + 9 * u, f)
    if under:
        c.put(a, y + 9 * u + f.height + 12 * u, under, c.t.text2)
    elif hint:
        c.text(b, y + 9 * u + size * CAP, hint, size, c.t.text2, False, "r")
    return y + h


# --- ranked rows -----------------------------------------------------------------------------------

def _shown(rows, more: int, n: int) -> str:
    total = len(rows) + max(more, 0)
    return f"{n:,} of {total:,} shown" if n < total else f"all {total:,} shown" if total > 1 else ""


def _tied(k: Content, i: int) -> int:
    """How many rows after the one at `i` share its rank, the ones that weren't sent included."""
    rank = k.rows[i].rank
    return sum(r.rank == rank for r in k.rows[i + 1:]) + (max(k.more_tied, 0) if k.rows[-1].rank == rank else 0)


def _split_tie(k: Content, n: int) -> str:
    """What the cut hides: rows tied with the last one shown."""
    tied = _tied(k, n - 1) if 0 < n <= len(k.rows) else 0
    return f"+{tied:,} more tied for {theme.ordinal(k.rows[n - 1].rank)}" if tied else ""


def _whole(c: Canvas, text: str, room: float, size: float) -> str:
    """The parts of "RB · CAR · Week 13, 2008 @ GB" that fit, the last dropped first, so none is cut in the
    middle. The one with the year goes last of all: it tells a player's two rows apart."""
    text = whole = glyphs(text)
    parts = text.split(" · ")
    while len(parts) > 1 and width(" · ".join(parts), round(size)) > room:
        undated = [i for i, part in enumerate(parts) if not YEAR.search(part)]
        parts.pop(undated[-1] if undated else -1)
    text = " · ".join(parts)
    if width(text, round(size)) > room and (year := YEAR.search(text)):
        text = text[:year.end()]  # without the opponent
    if text != whole:
        c.drawn.shortened.append(whole)
    return text


def _said_after(label: str, text) -> str:
    """A figure in a line of text: "309 points against", "1 pass TD"."""
    label, text = glyphs(label), said(text)
    first = label.split()[0] if label else ""
    if not any(x.isupper() for x in first[1:]):
        label = label[:1].lower() + label[1:]
    if text == "1" and label.endswith("s") and not label.endswith("ss"):
        label = label[:-1]
    return f"{text} {label}"


def _bars(rows, lower_better: bool = False) -> str:
    """How bars from zero would read: "up", "both" sides of zero, or "" when they'd mislead or say nothing."""
    if lower_better:  # the best would have the shortest bar, and blue would mean worse
        return ""
    v = [r.value for r in rows if real(r.value)]
    if len(v) < 2 or max(v) <= 0:
        return ""
    if min(v) < 0:
        return "both"
    if (max(v) - min(v)) / max(v) < 0.03:  # all alike
        return ""
    return "up"


@dataclass(frozen=True)
class Scale:
    """What every bar of a list shares: how bars read, as in _bars, and the values they run between."""
    kind: str
    low: float
    high: float


def _bar_mark(c: Canvas, x0: float, x1: float, y: float, h: float, v, scale: Scale, color: str) -> None:
    if not scale.kind or not real(v):
        return
    span = scale.high - scale.low
    zero = x0 + (x1 - x0) * (-scale.low / span)
    x = zero + (x1 - x0) * v / span
    if scale.kind == "both":
        c.rect(min(x, zero), y - h / 2, max(x, zero), y + h / 2, c.t.pos if v >= 0 else c.t.neg)
        c.vline(zero, y - h / 2 - 6, y + h / 2 + 6, c.t.axis, 2)
    else:
        c.rect(x0, y - h / 2, x1, y + h / 2, c.t.line)
        c.rect(x0, y - h / 2, max(x, x0 + 3), y + h / 2, color)


def _ink(c: Canvas, row, first: bool, scale: Scale) -> str:
    """A number's colour: its sign where the bars show signs, else the accent for a leader."""
    if scale.kind == "both":
        return c.t.pos if real(row.value) and row.value > 0 else c.t.neg
    return c.t.accent if first else c.t.text


def _with_extras(c: Canvas, p: Page, row, extra, room: float, size: float) -> str:
    """A row's detail, then as many of its other figures as the line still has room for."""
    line = _whole(c, row.detail, room, 22 * p.u)
    for label, text in extra:
        more = " · ".join(filter(None, [line, _said_after(label, text)]))
        if width(more, size) > room:
            break
        line = more
    return line


@dataclass(frozen=True)
class RowType:
    """A row's height and text sizes. Leaders have a larger one, every other row shares one."""
    h: float
    rank: int
    name: float
    detail: int
    number: int
    two: bool  # the detail has a line of its own under the name


@dataclass(frozen=True)
class Columns:
    """Where the parts of a list's rows stand, when a row is one band: name, bar, other figures, number."""
    name_w: float  # the name's, where the detail follows it on the same line
    text_w: float  # the name's and detail's together
    bar: tuple[float, float] | None  # None without room for one
    figures: list[float]  # right edges
    figure_size: int


def _rows(c: Canvas, p: Page, box: Box, rows, lead: int | None, extras: bool = True, among=None) -> None:
    """Rows of rank, swatch, name, detail, bar and number filling `box`. Rows ranked `lead` are drawn
    in the accent and larger. `among` is every row when these are one column of two: both columns
    then share one scale and one set of sizes."""
    u, every = p.u, among or rows
    values = [x.value for x in every if real(x.value)]
    scale = Scale(_bars(every, p.content.rows_lower_better), min([*values, 0]), max([*values, 0]))
    labels = [label for label, _ in rows[0].extra] if extras else []
    if any([label for label, _ in x.extra] != labels for x in rows):
        labels = []

    # leaders get a row half as tall again, unless that squeezes the rest below what can be read
    leaders, grow = sum(x.rank == lead for x in rows), 1.0
    if among is not None or leaders > 2 or leaders == len(rows):
        leaders = 0
    if leaders:
        grow = min(1.55, max(1.0, (box.h - 40 * u * (len(rows) - leaders)) / (40 * u * leaders)))
    r = box.h / (len(rows) + (grow - 1) * leaders)

    # few rows in a tall image get the number on a line of its own, or the bar; otherwise a row is one band
    if r >= 250 * u and not p.wide:
        _tall_rows(c, p, box, rows, lead, r, grow, scale)
        return
    stacked = r >= 112 * u and not p.wide
    large, plain, x, num_w = _row_types(p, box, every, leaders, r, grow, stacked)
    if not stacked:
        cols = _columns(p, box, rows, every, leaders, plain, x, num_w, labels if p.wide else [], bool(scale.kind))
        if not cols.bar:
            scale = replace(scale, kind="")
        for right, label in zip(cols.figures, labels):
            c.text(right, box.y0 - 13 * u, glyphs(label), round(22 * u), c.t.text2, False, "r")
    y = box.y0
    for i, row in enumerate(rows):
        first = row.rank == lead
        size = large if first else plain
        if i:
            c.hline(box.x0, box.x1, y, c.t.line)
        if stacked:
            _stacked_row(c, p, box, x, y, row, size, first, scale, row.extra if labels else ())
        else:
            _band_row(c, p, box, x, y, row, size, first, scale, cols)
        y += size.h


def _row_types(p: Page, box: Box, every, leaders: int, r: float, grow: float, stacked: bool) -> tuple[RowType, RowType, float, float]:
    """The leaders' type and everyone else's, where the names start and how wide the numbers are. Each size
    is the largest the row's height allows at which the longest text fits, so a column is in one size."""
    u = p.u

    def by_height(h: float) -> tuple[float, int, bool]:
        """(largest name, detail, two lines)"""
        if h < 60 * u:
            return max(22 * u, min(h * 0.6, 30 * u)), round(max(22 * u, min(h * 0.5, 24 * u))), False
        return min(h * (0.31 if stacked else 0.40), 64 * u), round(max(22 * u, min(h * (0.17 if stacked else 0.24), 32 * u))), True

    rank = round(max(22 * u, min(r * 0.42, 34 * u)))
    rank_w = max(width(str(x.rank), round(rank * (1.3 if leaders else 1)), True) for x in every) + 16 * u
    x0 = box.x0 + rank_w + (16 * u + 14 * u if any(x.color for x in every) else 0)
    room = box.x1 - x0
    texts = [said(x.text) for x in every]
    number = common(texts, room * 0.4, min(r * 0.52, 66 * u), 22 * u, True)
    largest = common(texts[:leaders], room * 0.42, min(r * grow * 0.52, 92 * u), 22 * u, True) if leaders else number
    num_w = max(width(s, largest if i < leaders else number, True) for i, s in enumerate(texts))

    hi, detail, two = by_height(r)
    left = room - num_w - 24 * u
    # one name much longer than the rest shrinks alone when it is drawn
    name = common([glyphs(x.name) or "–" for x in every], left if two else left * 0.62, hi, max(22 * u, hi * 0.72), True)
    plain = RowType(r, rank, name, detail, number, two)
    hi, detail, two = by_height(r * grow)
    large = RowType(r * grow, round(rank * 1.3), hi if two else name, detail, largest, two) if leaders else plain
    return large, plain, x0, num_w


def _columns(p: Page, box: Box, rows, every, leaders: int, plain: RowType, x0: float, num_w: float, labels, bars: bool) -> Columns:
    """Share out a band's width. Names and details get what the longest needs, then the other figures as long
    as a bar still fits, and the bar the rest."""
    u = p.u
    room = box.x1 - x0 - num_w - 24 * u
    names = [glyphs(x.name) or "–" for x in every]
    name_w = max(width(n, plain.name, True) for n in names)
    detail_w = max(width(glyphs(x.detail), plain.detail) for x in every)
    if plain.two:
        need = max(name_w, detail_w)
        if leaders:  # their larger name may widen the column a little
            need = max(need, min(need * 1.2, max(width(n, round(plain.name * 1.2), True) for n in names[:leaders])))
    else:
        name_w = min(name_w, room * 0.62)
        need = name_w + 18 * u + detail_w + 1  # or rounding cuts the longest
    need = min(need, room)

    end = box.x1 - num_w - 30 * u
    spare = end - (x0 + need) - 24 * u
    size, widths, figures = round(max(22 * u, min(plain.h * 0.42, 28 * u))), [], []
    for i, label in enumerate(labels):
        w = max(width(glyphs(label), round(22 * u)), max(width(said(x.extra[i][1]), size) for x in rows)) + 30 * u
        if spare - w < (190 * u if bars else 0):
            break
        widths.append(w)
        spare -= w
    for w in reversed(widths):
        figures.insert(0, end)
        end -= w
    if bars and spare >= 110 * u:
        return Columns(name_w, need, (x0 + need + 24 * u, end - (6 * u if figures else 0)), figures, size)
    return Columns(name_w, min(room, end - x0 - 8 * u), None, figures, size)


def _stacked_row(c: Canvas, p: Page, box: Box, x: float, y: float, row, size: RowType, first: bool, scale: Scale, extra) -> None:
    """A tall row: name over detail on the left, the number on the right, the bar underneath across the full width."""
    u, t, text = p.u, c.t, said(row.text)
    bar = max(8 * u, min(size.h * 0.11, 26 * u)) if scale.kind else 0
    under = max(14 * u, size.name * 0.32)
    words = size.name * CAP + under + size.detail * CAP
    top = y + (size.h - (words + (20 * u + bar if scale.kind else 0))) / 2
    middle = top + size.name * CAP / 2  # of the name
    free = box.x1 - x - width(text, size.number, True) - 24 * u
    c.text(box.x0, top + size.name * CAP, str(row.rank), min(size.rank, round(size.name)), t.accent if first else t.text2, True)
    c.swatch(x - 16 * u - 14 * u, middle, 16 * u, row.color)
    c.mid(x, middle, fit(row.name or "–", free, size.name, 22 * u, True))
    beside = top + words / 2 if row.detail else middle
    c.text(box.x1, beside + size.number * CAP / 2, text, size.number, _ink(c, row, first, scale), True, "r")
    line = _with_extras(c, p, row, extra, free, size.detail)
    if line:
        c.put(x, top + size.name * CAP + under, fit(line, free, size.detail, 22 * u), t.text2)
    _bar_mark(c, x, box.x1, top + words + 20 * u + bar / 2, bar, row.value, scale, t.accent if first else t.field)


def _band_row(c: Canvas, p: Page, box: Box, x: float, y: float, row, size: RowType, first: bool, scale: Scale, cols: Columns) -> None:
    """A row in one band: everything centred on one line, the detail under the name where the row is tall enough for two."""
    u, t, cy = p.u, c.t, y + size.h / 2
    c.text(box.x0, cy + size.rank * CAP / 2, str(row.rank), size.rank, t.accent if first else t.text2, True)
    c.swatch(x - 16 * u - 14 * u, cy, 16 * u, row.color)
    if size.two:
        name = fit(row.name or "–", cols.text_w, size.name, 22 * u, True)
        detail = fit(_whole(c, row.detail, cols.text_w, 22 * u), cols.text_w, size.detail, 22 * u) if row.detail else None
        # a "g" above and a "/" below reach into the space between
        block = name.height + (max(size.h * 0.13, name.tail + 4 * u) + detail.height if detail else 0)
        c.put(x, cy - block / 2, name)
        if detail:
            c.put(x, cy + block / 2 - detail.height, detail, t.text2)
    else:
        name = fit(row.name or "–", cols.name_w, size.name, 22 * u, True)
        c.mid(x, cy, name)
        left = cols.text_w - cols.name_w - 18 * u
        if row.detail and left > 60 * u:  # on the name's baseline
            detail = fit(_whole(c, row.detail, left, 22 * u), left, size.detail, 22 * u)
            c.put(x + cols.name_w + 18 * u, cy + name.size * CAP / 2 - detail.size * CAP, detail, t.text2)
    if cols.bar:
        _bar_mark(c, *cols.bar, cy, max(10 * u, min(size.h * 0.36, 40 * u)), row.value, scale, t.accent if first else t.field)
    for right, (_, text) in zip(cols.figures, row.extra):
        c.text(right, cy + cols.figure_size * CAP / 2, said(text), cols.figure_size, t.text, False, "r")
    c.text(box.x1, cy + size.number * CAP / 2, said(row.text), size.number, _ink(c, row, first, scale), True, "r")


def _tall_rows(c: Canvas, p: Page, box: Box, rows, lead: int | None, r: float, grow: float, scale: Scale) -> None:
    """A few rows with a tall image to themselves: the number gets a line of its own under the name."""
    u, t = p.u, c.t
    rank_w = max(width(str(x.rank), round(56 * u), True) for x in rows) + 26 * u
    x0, room = box.x0 + rank_w, box.x1 - box.x0 - rank_w
    texts = [said(x.text) for x in rows]
    name_size = common([glyphs(x.name) or "–" for x in rows], room - 44 * u, min(r * 0.17, 80 * u), 30 * u, True)
    num_size = common(texts, room, min(r * 0.34, 190 * u), 40 * u, True)
    y = box.y0
    for i, row in enumerate(rows):
        first = row.rank == lead
        h = r * (grow if first else 1)
        name = fit(row.name or "–", room - 44 * u, name_size * (1.12 if first and grow > 1 else 1), 24 * u, True, 2)
        num = fit(texts[i], room, num_size * (1.25 if first and grow > 1 else 1), 40 * u, True)
        ds = round(min(36 * u, r * 0.13))
        line = _with_extras(c, p, row, row.extra, room, ds)
        det = fit(line, room, ds, 22 * u) if line else None
        bh = 26 * u if scale.kind else 0
        gap = min(34 * u, r * 0.09)
        block = name.height + (gap + det.height if det else 0) + gap * 1.3 + num.height + (max(gap, num.tail + 8 * u) + bh if scale.kind else 0)
        ty = y + (h - block) / 2
        if i:
            c.hline(box.x0, box.x1, y, t.line)
        c.text(box.x0, ty + name.size * CAP, str(row.rank), min(name.size, round(56 * u)), t.accent if first else t.text2, True)
        sw = 28 * u if c.swatch(x0, ty + name.size * CAP / 2, 28 * u, row.color) else 0
        c.put(x0 + (sw + 16 * u if sw else 0), ty, name)
        ty += name.height + gap
        if det:
            c.put(x0, ty, det, t.text2)
            ty += det.height + gap
        ty += gap * 0.3
        c.put(x0, ty, num, _ink(c, row, first, scale))
        ty += num.height + max(gap, num.tail + 8 * u)
        _bar_mark(c, x0, box.x1, ty + bh / 2, bh, row.value, scale, t.accent if first else t.field)
        y += h


def leaderboard(c: Canvas, p: Page, body: Box) -> None:
    k, u = p.content, p.u
    n = min(p.spec.rows, len(k.rows))
    title = f"Ranked by {k.value_label}" if k.value_label else "Ranked"
    heads = p.wide and any(r.extra for r in k.rows)
    # the rows that fit have to be known before the bar that counts them; a tie note takes a line of its own
    room = body.h - (52 + (34 if heads else 0)) * u
    one = int(room // (40 * u))
    fits = one if n <= one or not p.wide else 2 * int((body.h - 52 * u) // (40 * u))  # a wide image has room for two columns
    n = max(1, min(n, fits))
    columns = 2 if n > max(one, 1) else 1
    tie = _split_tie(k, n)
    if tie and n * 40 * u / columns > room - 40 * u:
        n = max(1, n - columns)
        tie = _split_tie(k, n)
    y = _bar(c, p, 0, c.w, body.y0, title, _shown(k.rows, k.more_rows, n))
    foot = 40 * u if tie else 0
    rows, top = k.rows[:n], k.rows[0].rank
    if columns == 2:
        half, mid = math.ceil(n / 2), c.w / 2
        bottom = body.y1 - foot
        _rows(c, p, Box(p.m, y, mid - 28 * u, bottom), rows[:half], top, False, rows)
        right = rows[half:]
        _rows(c, p, Box(mid + 28 * u, y, c.w - p.m, y + (bottom - y) * len(right) / half), right, top, False, rows)
        c.vline(mid, y, bottom, c.t.border)
    else:
        _rows(c, p, Box(p.m, y + (34 * u if heads else 0), c.w - p.m, body.y1 - foot), rows, top)
    if tie:
        c.hline(p.m, c.w - p.m, body.y1 - foot, c.t.line)
        c.text(c.w - p.m, body.y1 - foot / 2 + 22 * u * CAP / 2, tie, round(22 * u), c.t.text, True, "r")


# --- one number ------------------------------------------------------------------------------------

def _standing(k: Content) -> str:
    """Where the first row stands, and who shares the place."""
    first = k.rows[0]
    total = len(k.rows) + max(k.more_rows, 0)
    same = _tied(k, 0)
    place = theme.ordinal(first.rank)
    if same:
        return f"Tied for {place} with {same:,} {'other' if same == 1 else 'others'}"
    return f"{place} of {total:,}" if total > 1 else ""


def stat(c: Canvas, p: Page, body: Box) -> None:
    k, u, t = p.content, p.u, c.t
    if k.rows:
        row = k.rows[0]
        label, value, who, detail, color = k.value_label or "The number", said(row.text), row.name, row.detail, row.color
        note, rest = _standing(k), k.rows[1:]
    else:
        f = k.card.figures[0]
        label, value, who, detail, color, note = f.label, said(f.text), k.card.name, k.card.detail, k.card.color, f.note
        rest = k.card.figures[1:]
    # the number's pane, and what else there is beside it (wide) or below it
    if p.wide:
        split = c.w * 0.58 if rest else c.w
        main = Box(0, body.y0, split, body.y1)
        side = Box(split, body.y0, c.w, body.y1) if rest else None
    else:
        take = min(len(rest), 9 if p.story else 3)
        share = min(0.55, take * (0.075 if p.story else 0.085) + 0.05) if take else 0
        cut = body.y1 - body.h * share
        if body.y1 - cut < 100 * u:
            cut = body.y1
        main = Box(0, body.y0, c.w, cut)
        side = Box(0, cut, c.w, body.y1) if cut < body.y1 else None

    x0, x1 = p.m, main.x1 - (p.m if main.x1 == c.w else 28 * u)
    y = _bar(c, p, 0, main.x1, main.y0, label)
    room = main.y1 - y
    name = fit(who or "–", x1 - x0 - 40 * u, min(88 * u, room * 0.17), 30 * u, True, 2 if room > 330 * u else 1)
    det = fit(detail, x1 - x0, min(36 * u, max(24 * u, room * 0.07)), 24 * u, False, 2 if room > 330 * u else 1) if glyphs(detail) else None
    stand = fit(note, x1 - x0, min(36 * u, max(24 * u, room * 0.07)), 24 * u, True, 2 if room > 330 * u else 1) if glyphs(note) else None
    parts = [f for f in (name, det, stand) if f]
    gap = min(26 * u, room * 0.045)
    under = sum(f.height for f in parts) + gap * len(parts)
    size = min(room - under - 2.6 * gap, 460 * u) / (CAP + (0.2 if "," in value else 0.06))
    num = fit(value, x1 - x0, size if value != "–" else min(size, 200 * u), 40 * u, True)
    y += max(gap, (room - under - num.height - num.tail) / 2)
    # digits this large sit inside their advance, so pull them back to the margin
    c.put(x0 - (num.size * 0.03 if num.size > 120 else 0), y, num, t.accent)
    y += num.height + max(num.tail, num.size * 0.06) + gap
    s = 26 * u
    inset = s + 14 * u if c.swatch(x0, y + name.size * CAP / 2, s, color) else 0
    c.put(x0 + inset, y, name)
    y += name.height + max(gap, name.tail + 10 * u)
    if det:
        c.put(x0, y, det, t.text2)
        y += det.height + gap
    if stand:
        c.put(x0, y, stand, t.text)

    if not side:
        return
    if side.x0:
        c.vline(side.x0, side.y0, side.y1, t.border)
    left, right = side.x0 + (28 * u if side.x0 else p.m), c.w - p.m
    if k.rows:
        n = max(1, min(len(rest), 9 if p.story else 8 if p.wide else 3, int((side.h - 50 * u) // (44 * u))))
        tie = _split_tie(k, n + 1)
        foot = 40 * u if tie else 0
        if tie and (side.h - 50 * u - foot) / n < 40 * u and n > 1:
            n -= 1
            tie = _split_tie(k, n + 1)
            foot = 40 * u if tie else 0
        y = _bar(c, p, side.x0, c.w, side.y0, "Next", _shown(k.rows, k.more_rows, n + 1))
        _rows(c, p, Box(left, y, right, side.y1 - foot), rest[:n], None, False)
        if tie:
            c.text(right, side.y1 - foot / 2 + 22 * u * CAP / 2, tie, round(22 * u), t.text, True, "r")
    else:
        y0 = _bar(c, p, side.x0, c.w, side.y0, "Also")
        n = max(1, min(len(rest), int((side.y1 - y0) // (44 * u))))
        r = min((side.y1 - y0) / n, 130 * u)
        for i, f in enumerate(rest[:n]):
            cy = y0 + r * (i + 0.5)
            c.hline(left, right, y0 + r * i, t.line) if i else None
            _figure_line(c, p, left, right, cy, r, f)


def _figure_line(c: Canvas, p: Page, x0: float, x1: float, cy: float, h: float, f: Figure) -> None:
    """A figure on one line: label, note, number."""
    u = p.u
    size = max(24 * u, min(h * 0.5, 44 * u))
    num = fit(said(f.text), (x1 - x0) * 0.4, size, 22 * u, True)
    room = x1 - x0 - num.width - 20 * u
    lab = fit(f.label, room, min(30 * u, size), 22 * u)
    c.mid(x0, cy, lab, c.t.text2)
    c.mid(x1, cy, num, align="r")
    note = glyphs(f.note)
    if note and lab.width + 20 * u + width(note, round(22 * u)) <= room:
        c.text(x1 - num.width - 20 * u, cy + 22 * u * CAP / 2, note, round(22 * u), c.t.text2, False, "r")


# --- player card and head-to-head ------------------------------------------------------------------

def _block(c: Canvas, x: float, y: float, w: float, h: float, card: Card) -> bool:
    """The jersey number on the team's colour. False when there's neither."""
    num = glyphs(card.number)
    if not c.swatch(x, y + h / 2, h, card.color):
        if not num:
            return False
        c.rect(x, y, x + h, y + h, "", c.t.axis, 2)
        ink = c.t.text
    else:
        ink = theme.text_on(card.color)
    if num:
        f = fit(num, h * 0.84, h * 0.72, 22, True)
        c.mid(x + h / 2, y + h / 2, f, ink, "m")
    return True


def _track(c: Canvas, p: Page, x0: float, x1: float, y: float, pct, h: float) -> None:
    """Where a percentile falls from 0 to 100, with a tick at the middle and the number beside it."""
    if not real(pct):
        return
    u = p.u
    pct = min(max(pct, 0), 100)
    color = c.t.pos if pct >= 50 else c.t.neg
    size = round(24 * u)
    x1 -= width("100", size, True) + 14 * u
    c.hline(x0, x1, y, c.t.axis, 2)
    c.vline(x0 + (x1 - x0) / 2, y - h * 0.35, y + h * 0.35, c.t.axis, 2)
    x = x0 + (x1 - x0 - 12 * u) * pct / 100
    c.rect(x, y - h / 2, x + 12 * u, y + h / 2, color)
    c.text(x1 + 14 * u + width("100", size, True), y + size * CAP / 2, f"{pct:.0f}", size, color, True, "r")


def card(c: Canvas, p: Page, body: Box) -> None:
    u, t, who = p.u, c.t, p.content.card
    figs = who.figures
    if p.wide:
        split = c.w * 0.32
        c.hline(0, c.w, body.y0, t.border)
        side = min(split - p.m - 28 * u, body.h * 0.42)
        x1 = split - 28 * u
        has = bool(glyphs(who.number)) or c.swatch(p.m, body.y0 + 30 * u + 6, 12, who.color)
        name = fit(who.name or "–", x1 - p.m, 74 * u, 30 * u, True, 3, True)
        det = fit(who.detail, x1 - p.m, 28 * u, 23 * u, False, 4) if glyphs(who.detail) else None
        text = name.height + (30 * u + det.height if det else 0)
        side = min(side, body.h - text - 90 * u)
        if side < 60 * u:
            has = False
        y = body.y0 + max(24 * u, (body.h - text - (side + 34 * u if has else 0)) / 2)
        if has:
            c.rect(0, body.y0 + 2, split, body.y1, t.bg)
            _block(c, p.m, y, side, side, who)
            y += side + 34 * u
        c.put(p.m, y, name)
        if det:
            c.put(p.m, y + name.height + 30 * u, det, t.text2)
        grid = Box(split, body.y0, c.w, body.y1)
        c.vline(split, body.y0, body.y1, t.border)
    else:
        h = min(200 * u if p.story else 150 * u, body.h * 0.26)
        c.hline(0, c.w, body.y0, t.border)
        y = body.y0 + 22 * u
        inset = h + 28 * u if _block(c, p.m, y, h, h, who) else 0
        x = p.m + inset
        det = fit(who.detail, c.w - p.m - x, 32 * u, 23 * u, False, 2) if glyphs(who.detail) else None
        left = h - (det.height + 26 * u if det else 0)
        name = fit(who.name or "–", c.w - p.m - x, min(92 * u, left), 40 * u, True)
        if name.cut:
            name = fit(who.name, c.w - p.m - x, min(60 * u, left * 0.62), 30 * u, True, 2)
        text = name.height + (26 * u + det.height if det else 0)
        ty = y + max(0, (h - text) / 2)
        c.put(x, ty, name)
        if det:
            c.put(x, ty + name.height + 26 * u, det, t.text2)
        grid = Box(0, max(y + h, ty + text) + 22 * u, c.w, body.y1)
    if not figs:
        return
    _figures(c, p, grid, figs)


def _figures(c: Canvas, p: Page, box: Box, figs) -> None:
    """Labelled numbers in a ruled grid that fills `box`, each with its note and percentile."""
    u, t = p.u, c.t
    marks = any(real(f.percentile) for f in figs)
    bar = 40 * u
    small = 112 * u if not marks else 128 * u
    cols = (4 if len(figs) in (4, 7, 8) or len(figs) > 9 else 3) if p.wide else 1 if p.story and len(figs) <= 6 else 2
    if cols == 4 and any(width(glyphs(f.label), round(22 * u)) > box.w / 4 - p.m - 26 * u for f in figs):
        cols = 3
    cols = min(cols, len(figs))
    fits = max(1, int((box.h - bar) // small)) * cols
    if fits < len(figs) and not p.wide and cols < 3:
        cols = 3 if (box.w / 3 > 300 * u) else cols
        fits = max(1, int((box.h - bar) // small)) * cols
    n = min(len(figs), fits)
    hint = "marker = percentile, right is better" if marks else ""
    if n < len(figs):
        hint = f"{n} of {len(figs)} shown" + (f" · {hint}" if hint else "")
    y0 = _bar(c, p, box.x0, c.w, box.y0, "Figures", hint)
    rows = math.ceil(n / cols)
    r, w = (box.y1 - y0) / rows, box.w / cols
    single = cols == 1
    # one size for every number keeps the grid even
    num_room = w - 2 * 28 * u if not single else (c.w - 2 * p.m) * 0.36
    values = [said(f.text) for f in figs[:n]]
    size = common(values, num_room, min(r * (0.36 if marks else 0.44), 132 * u), 30 * u, True)
    lab_size = max(23 * u, min(r * 0.13, 34 * u))
    label_size = common([glyphs(f.label) for f in figs[:n]], w - p.m - 26 * u, lab_size, 22 * u)
    note_size = round(max(22 * u, min(r * 0.11, 28 * u)))
    beside = all(width(glyphs(f.note), note_size) + 20 * u + width(v, size, True) <= w - p.m - 26 * u for f, v in zip(figs, values))
    for i, f in enumerate(figs[:n]):
        cx, cy = box.x0 + (i % cols) * w, y0 + (i // cols) * r
        x0 = cx + (p.m if cx == 0 else 26 * u)
        x1 = cx + w - (p.m if cx + w >= c.w - 1 else 26 * u)
        if i // cols:
            c.hline(box.x0 if i % cols == 0 else cx, cx + w, cy, t.line)
        if i % cols:
            c.vline(cx, cy, cy + r, t.line)
        color = t.accent if i == 0 else t.text
        has = real(f.percentile)
        note = glyphs(f.note)
        num = fit(values[i], num_room, size, 22 * u, True)
        if single:
            track = 34 * u if has else 0
            top = fit(f.label, (x1 - x0) * 0.6, min(38 * u, r * 0.2), 23 * u, True, 2)
            sub = fit(note, (x1 - x0) * 0.6, min(28 * u, r * 0.16), 22 * u, False, 2) if note else None
            block = max(top.height + (14 * u + sub.height if sub else 0), num.height)
            gap = min(26 * u, r * 0.12)
            y = cy + (r - block - (gap + track if has else 0)) / 2
            c.put(x0, y, top)
            if sub:
                c.put(x0, y + top.height + 14 * u, sub, t.text2)
            c.mid(x1, y + block / 2, num, color, "r")
            if has:
                _track(c, p, x0, x1, y + block + gap + track / 2, f.percentile, track)
            continue
        lab = fit(f.label, x1 - x0, label_size, 22 * u)
        track = min(38 * u, r * 0.15) if has else 0
        sub = fit(note, x1 - x0, note_size, 22 * u) if note and not beside else None
        gap = min(30 * u, r * 0.085)
        under = max(gap, num.tail + 3)  # a comma hangs below its line
        block = lab.height + gap + num.height + (under + sub.height if sub else 0) + (gap + track if has else 0)
        if sub and block > r - 10 * u and has:  # the marker already says where it stands
            block -= gap + track
            has = False
        y = cy + (r - block) / 2
        c.put(x0, y, lab, t.text2)
        y += lab.height + gap
        c.put(x0, y, num, color)
        if note and beside:
            c.text(x0 + num.width + 20 * u, y + num.size * CAP, note, note_size, t.text2)
        y += num.height + (under if sub else gap)
        if sub:
            c.put(x0, y, sub, t.text2)
            y += sub.height + gap
        if has:
            _track(c, p, x0, x1, y + track / 2, f.percentile, track)


def _better(a: Figure, b: Figure, less: bool) -> int:
    """0 or 1 for the better of a pair, -1 when neither: a tie as printed, a number missing, or a stat
    where more is neither better nor worse."""
    if a.neutral or b.neutral or not real(a.value) or not real(b.value) or a.value == b.value or said(a.text) == said(b.text):
        return -1
    return int((b.value > a.value) != less)


def versus(c: Canvas, p: Page, body: Box) -> None:
    u, t = p.u, c.t
    a, b = p.content.versus
    half = c.w / 2
    h = min(130 * u if p.story else 100 * u, body.h * 0.2)
    c.hline(0, c.w, body.y0, t.border)
    y = body.y0 + 20 * u
    bottom = y + h
    rooms = [half - p.m - 24 * u - (h + 20 * u if glyphs(w.number) or w.color else 0) for w in (a, b)]
    # both names at one size: on one line if that stays readable, else on two
    one = min(fit(w.name or "–", r, 52 * u, 24 * u, True).size for w, r in zip((a, b), rooms))
    deep = 1 if one >= 33 * u else 2
    shared = one if deep == 1 else min(fit(w.name or "–", r, 42 * u, 24 * u, True, 2, True).size for w, r in zip((a, b), rooms))
    for i, who in enumerate((a, b)):
        x0 = p.m if i == 0 else half + 24 * u
        x1 = half - 24 * u if i == 0 else c.w - p.m
        inset = h + 20 * u if _block(c, x0, y, h, h, who) else 0
        x = x0 + inset
        det = fit(who.detail, x1 - x, 26 * u, 22 * u, False, 2) if glyphs(who.detail) else None
        name = fit(who.name or "–", x1 - x, shared, 24 * u, True, deep, deep == 2)
        text = name.height + (20 * u + det.height if det else 0)
        ty = y + max(0, (h - text) / 2)
        c.put(x, ty, name)
        if det:
            c.put(x, ty + name.height + 20 * u, det, t.text2)
        bottom = max(bottom, ty + text)
    y = bottom + 20 * u
    c.vline(half, body.y0, y, t.border)

    pairs = list(zip(a.figures, b.figures))
    small = 40 * u
    n = min(len(pairs), max(1, int((body.y1 - y - 50 * u) // small)))
    wins = [_better(f, g, f.label in p.content.lower_better) for f, g in pairs]
    hint = "▸ marks the better of each pair" if any(w >= 0 for w in wins[:n]) else ""
    if n < len(pairs):
        hint = f"{n} of {len(pairs)} shown" + (f" · {hint}" if hint else "")
    y = _bar(c, p, 0, c.w, y, "Figures", hint)
    if not pairs:
        return
    r = (body.y1 - y) / n
    mid_w = (c.w - 2 * p.m) * (0.30 if p.wide else 0.32)
    side = half - p.m - mid_w / 2 - 52 * u
    values = [said(f.text) for pair in pairs[:n] for f in pair]
    notes = r >= 100 * u  # under the number when rows are tall, else at the outer edge if there's room
    size = common(values, side, min(r * (0.5 if notes else 0.62), 100 * u), 24 * u, True)
    small = round(22 * u)
    apart = max(width(glyphs(f.note), small) + width(said(f.text), size, True) for pair in pairs[:n] for f in pair) + 60 * u <= side
    for i, ((f, g), win) in enumerate(zip(pairs[:n], wins)):
        cy = y + r * (i + 0.5)
        if i:
            c.hline(p.m, c.w - p.m, y + r * i, t.line)
        less = f.label in p.content.lower_better
        lab = fit(f.label, mid_w, min(32 * u, max(23 * u, r * 0.3)), 22 * u, False, 2 if r > 66 * u else 1)
        tail = less and notes
        c.put(half, cy - (lab.height + (34 * u if tail else 0)) / 2, lab, t.text2, "m")
        if tail:
            c.text(half, cy + (lab.height + 34 * u) / 2, "lower is better", round(22 * u), t.text2, False, "m")
        for j, fig in enumerate((f, g)):
            align, x = ("r", half - mid_w / 2 - 18 * u) if j == 0 else ("l", half + mid_w / 2 + 18 * u + 34 * u)
            num = fit(said(fig.text), side, size, 22 * u, True)
            note = fit(fig.note, side, 24 * u, 22 * u) if notes and glyphs(fig.note) else None
            under = max(16 * u, num.tail + 4 * u)
            block = num.height + (under + note.height if note else 0)
            top = cy - block / 2
            color = t.accent if win == j else t.text if win < 0 else t.text2
            c.put(x, top, num, color, align)
            if win == j:
                m = min(26 * u, num.size * 0.5)
                c.marker(x - num.width - 16 * u - m * 0.8 if j == 0 else x - 16 * u - m * 0.8, top + num.height / 2, m, t.accent)
            if note:
                c.put(x, top + num.height + under, note, t.text2, align)
            elif apart and not notes:
                c.text(p.m if j == 0 else c.w - p.m, cy + small * CAP / 2, glyphs(fig.note), small, t.text2, False, "lr"[j])


# --- axes ------------------------------------------------------------------------------------------

def _ticks(lo: float, hi: float, n: int, fmt: str) -> list[float]:
    """Round values from lo to hi, no more than about `n`, that stay different once printed."""
    span = hi - lo
    if not span > 0 or not math.isfinite(span):
        return [lo]
    k = math.floor(math.log10(span / max(n, 1)))
    for step in (m * 10.0 ** e for e in range(k, k + 6) for m in (1, 2, 2.5, 5)):
        if span / step > n:
            continue
        a = math.ceil(lo / step - 1e-9)
        got = [i * step for i in range(a, math.floor(hi / step + 1e-9) + 1)]
        # a step the format would round (2.5 as "2") would print ticks that aren't where they say
        if len({number(v, fmt) for v in got}) == len(got) and all(_exact(v, fmt) for v in got):
            return got
    return []


def _exact(v: float, fmt: str) -> bool:
    try:
        s = format(v, fmt)
        shown = float(s.replace(",", "").rstrip("%"))
    except ValueError:
        return True
    return math.isclose(shown / (100 if s.endswith("%") else 1), v, rel_tol=1e-6, abs_tol=1e-9)


def _domain(values, pad: float = 0.06) -> tuple[float, float]:
    lo, hi = min(values), max(values)
    room = (hi - lo) * pad if hi > lo else abs(hi) * 0.1 or 1.0
    return lo - room, hi + room


def _spread(want: list[tuple[float, float]], lo: float, hi: float) -> list[float]:
    """Centres for labels of (wanted centre, height), moved apart in order and kept inside lo..hi."""
    order = sorted(range(len(want)), key=lambda i: want[i][0])
    at, edge = [0.0] * len(want), lo
    for i in order:
        at[i] = max(want[i][0], edge + want[i][1] / 2)
        edge = at[i] + want[i][1] / 2
    edge = hi
    for i in reversed(order):
        at[i] = min(at[i], edge - want[i][1] / 2)
        edge = at[i] - want[i][1] / 2
    return at


def trend(c: Canvas, p: Page, body: Box) -> None:
    u, t, d = p.u, c.t, p.content.trend
    assert d is not None
    ok = lambda pts: [(x, y) for x, y in pts if real(x) and real(y)]  # noqa: E731
    named = [(line.name, ok(line.points)) for line in d.lines]
    named = [(n, pts) for n, pts in named if pts]
    back = [pts for line in d.background if (pts := ok(line.points))]
    every = [q for _, pts in named for q in pts] + [q for pts in back for q in pts]
    y = _bar(c, p, 0, c.w, body.y0, d.y_title or "Trend", f"{len(back)} others in grey" if back else "")
    if not every:
        _empty(c, p, Box(0, y, c.w, body.y1), "No values to draw")
        return
    inks = [t.accent, t.text, t.text2, t.field]
    ink = lambda i: inks[min(i, 3)]  # noqa: E731

    # a tall image has room for each line's figures under the chart
    table = []
    if p.story and named and body.h > 800 * u:
        table = named[:5]
    th = (52 + 74 * len(table)) * u if table else 0
    x_title = fit(d.x_title, c.w - 2 * p.m, 24 * u, 22 * u, False, 2) if glyphs(d.x_title) else None
    base = body.y1 - th - 16 * u - (x_title.height + 14 * u if x_title else 0) - 38 * u
    top = y + 26 * u

    ylo, yhi = _domain([v for _, v in every])
    if d.zero:
        ylo, yhi = min(ylo, 0), max(yhi, 0)
    xs = [x for x, _ in every]
    xlo, xhi = min(xs), max(xs)
    if xlo == xhi:
        xlo, xhi = xlo - 1, xhi + 1
    small = round(22 * u)
    yt = _ticks(ylo, yhi, max(3, min(8, int((base - top) // (55 * u)))), d.y_fmt)
    left = p.m + max((width(number(v, d.y_fmt), small) for v in yt), default=0) + 14 * u

    ends = []  # (index, name lines, value)
    gutter = 0.0
    lab_room = (c.w - 2 * p.m) * (0.26 if not p.wide else 0.20)
    tall = (base - top) / max(len(named), 1)
    for i, (name, pts) in enumerate(named[:max(1, int((base - top) // (32 * u)))]):
        value = fit(number(pts[-1][1], d.y_fmt), lab_room, 60 * u if i == 0 else 34 * u, 22 * u, True) if tall > 78 * u else None
        # with no room for a line of its own the value follows the name: a line is never named without it
        label = (name or "–") if value else f"{name or '–'} {number(pts[-1][1], d.y_fmt)}"
        f = fit(label, lab_room, 28 * u if i == 0 else 24 * u, 22 * u, i == 0, 2 if tall > 110 * u else 1)
        ends.append((i, f, value))
        gutter = max(gutter, f.width, value.width if value else 0)
    right = c.w - p.m - gutter - 34 * u
    X = lambda x: left + (x - xlo) / (xhi - xlo) * (right - left)  # noqa: E731
    Y = lambda v: base - (v - ylo) / (yhi - ylo) * (base - top)  # noqa: E731

    for v in yt:
        c.hline(left, right, Y(v), t.grid)
        c.text(left - 14 * u, Y(v) + small * CAP / 2, number(v, d.y_fmt), small, t.text2, False, "r")
    if ylo < 0 < yhi and (d.zero or min(v for _, v in every) < 0):
        c.hline(left, right, Y(0), t.axis, 2)
    c.hline(left, right, base, t.axis, 2)
    ticks = [(x, glyphs(s)) for x, s in d.x_labels if real(x) and xlo <= x <= xhi] or \
        [(x, f"{x:g}") for x in _ticks(xlo, xhi, 8, ".0f" if all(x == int(x) for x in xs) else "g") if min(xs) <= x <= max(xs)]
    _xticks(c, p, [(X(x), s) for x, s in ticks], left, right, base, c.w - p.m)
    if x_title:
        c.put(left, base + 38 * u + 14 * u, x_title, t.text2)

    c.lines([[(X(a), Y(b)) for a, b in pts] for pts in back], t.border, 2)
    for i in range(len(named) - 1, -1, -1):
        pts = [(X(a), Y(b)) for a, b in named[i][1]]
        w = (7 if i == 0 else 4) * u
        c.lines([pts], ink(i), w)
        # each value shows as a dot while there are few enough to tell apart
        if i == 0 and len(pts) <= 25:
            c.dots(pts, 8 * u, ink(i))
        c.dots(pts[-1:], (12 if i == 0 else 8) * u, ink(i))

    want = []
    for i, f, value in ends:
        h = f.height + (12 * u + value.height if value else 0) + 20 * u
        want.append((Y(named[i][1][-1][1]), h))
    for (i, f, value), cy, (wy, h) in zip(ends, _spread(want, top - 10 * u, base + 10 * u), want):
        x = right + 34 * u
        ty = cy - h / 2 + 10 * u
        end = X(named[i][1][-1][0])
        if abs(cy - wy) > 14 * u or end < right - 20 * u:
            c.lines([[(end + 14 * u, wy), (max(right + 8 * u, end + 16 * u), wy), (x - 8 * u, cy)]], t.axis, 2)
        if value:
            c.put(x, ty, value, ink(min(i, 2)))
            ty += value.height + 12 * u
        c.put(x, ty, f, t.text if i < 2 else t.text2)

    if table:
        y = _bar(c, p, 0, c.w, body.y1 - th, "From start to finish")
        col = 150 * u
        heads = ["First", "Low", "High", "Last"]
        size = round(28 * u)
        y += 34 * u
        for j, s in enumerate(heads):
            c.text(c.w - p.m - col * (3 - j), y, s, small, t.text2, False, "r")
        r = (body.y1 - y - 12 * u) / len(table)
        for i, (name, pts) in enumerate(table):
            cy = y + 10 * u + r * (i + 0.5)
            c.hline(p.m, c.w - p.m, y + 10 * u + r * i, t.line)
            vals = [v for _, v in pts]
            c.rect(p.m, cy - 3 * u, p.m + 26 * u, cy + 3 * u, ink(i))
            c.mid(p.m + 40 * u, cy, fit(name or "–", c.w - 2 * p.m - 40 * u - col * 4 + 20 * u, 30 * u, 22 * u, True), t.text)
            for j, v in enumerate((vals[0], min(vals), max(vals), vals[-1])):
                c.mid(c.w - p.m - col * (3 - j), cy, fit(number(v, d.y_fmt), col - 14 * u, size, 22 * u, j == 3),
                      ink(min(i, 1)) if j == 3 else t.text, "r")


def _xticks(c: Canvas, p: Page, ticks, left: float, right: float, base: float, limit: float) -> None:
    """Labels under an axis, every second (third...) one when they'd touch; the last is kept if it fits."""
    u = p.u
    size = round(22 * u)
    if not ticks:
        return
    ticks = sorted(ticks)
    step = 1
    gap = 18 * u
    while step < len(ticks):
        kept = ticks[::step]
        if all((width(a[1], size) + width(b[1], size)) / 2 + gap <= b[0] - a[0] for a, b in zip(kept, kept[1:])):
            break
        step += 1
    edge = -math.inf
    for x, s in ticks[::step]:
        w = width(s, size)
        a = min(max(x - w / 2, p.m), limit - w)
        if a < edge + 8 * u or w > limit - p.m:
            continue
        c.vline(x, base, base + 8 * u, c.t.axis, 2)
        c.text(a, base + 14 * u + size * CAP, s, size, c.t.text2)
        edge = a + w


def scatter(c: Canvas, p: Page, body: Box) -> None:
    u, t, d = p.u, c.t, p.content.scatter
    assert d is not None
    pts = [q for q in d.points if real(q.x) and real(q.y)]
    gone = len(d.points) - len(pts)
    named = [q for q in pts if q.named]
    y0 = _bar(c, p, 0, c.w, body.y0, f"{len(pts):,} plotted", " · ".join(filter(None, [
        "dotted lines = median of these dots" if len(pts) > 2 else "", f"{gone} without both numbers" if gone else ""])))
    if not pts:
        _empty(c, p, Box(0, y0, c.w, body.y1), "No values to draw")
        return
    small = round(22 * u)
    flip = lambda up: "" if up else " (lower is better, so the axis is flipped)"  # noqa: E731
    room = c.w - 2 * p.m
    yt = fit(f"↑ {d.y_title}{flip(d.y_up)}", room, 25 * u, 22 * u, True, 2)
    xt = fit(f"{d.x_title}{flip(d.x_up)} →", room, 25 * u, 22 * u, True, 2)
    corner = fit(f"top right = {d.corner}", room, 24 * u, 22 * u, False, 2) if glyphs(d.corner) else None
    y = y0 + 18 * u
    c.put(p.m, y, yt)
    if corner and len(yt.lines) == 1 and yt.width + 30 * u + corner.width <= room:
        c.put(c.w - p.m, y, corner, t.accent, "r")
    elif corner:
        y += yt.height + 14 * u
        c.put(c.w - p.m, y, corner, t.accent, "r")
        yt = corner
    top = y + yt.height + 18 * u
    base = body.y1 - 18 * u - xt.height - 16 * u - 36 * u
    xlo, xhi = _domain([q.x for q in pts])
    ylo, yhi = _domain([q.y for q in pts])
    ys = _ticks(ylo, yhi, max(3, min(8, int((base - top) // (55 * u)))), d.y_fmt)
    left = p.m + max((width(number(v, d.y_fmt), small) for v in ys), default=0) + 14 * u
    right = c.w - p.m
    X = lambda v: left + ((v - xlo) if d.x_up else (xhi - v)) / (xhi - xlo) * (right - left)  # noqa: E731
    Y = lambda v: base - ((v - ylo) if d.y_up else (yhi - v)) / (yhi - ylo) * (base - top)  # noqa: E731
    for v in ys:
        c.hline(left, right, Y(v), t.grid)
        c.text(left - 14 * u, Y(v) + small * CAP / 2, number(v, d.y_fmt), small, t.text2, False, "r")
    xs = _ticks(xlo, xhi, 8 if p.wide else 6, d.x_fmt)
    for v in xs:
        c.vline(X(v), top, base, t.grid)
    c.hline(left, right, base, t.axis, 2)
    c.vline(left, top, base, t.axis, 2)
    _xticks(c, p, [(X(v), number(v, d.x_fmt)) for v in xs], left, right, base, right)
    c.put(right, body.y1 - 18 * u - xt.height, xt, align="r")
    if len(pts) > 2:
        mid = lambda v: (sorted(v)[len(v) // 2] + sorted(v)[(len(v) - 1) // 2]) / 2  # noqa: E731
        mx, my = X(mid([q.x for q in pts])), Y(mid([q.y for q in pts]))
        c.dotted(mx, top, mx, base, t.axis, 2, 10)
        c.dotted(left, my, right, my, t.axis, 2, 10)

    r = (8 if len(pts) <= 120 else 6 if len(pts) <= 400 else 4) * u
    big = r + 4 * u
    c.dots([(X(q.x), Y(q.y)) for q in pts if not q.named], r, t.field)
    at = [(X(q.x), Y(q.y)) for q in named]
    c.dots(at, big + 3, t.bg)
    c.dots(at, big, t.accent)
    left_out = _label(c, p, Box(left + 6, top + 4, right - 4, base - 6), named, at, big, [(X(q.x), Y(q.y)) for q in pts])
    if left_out:
        s = f"{left_out} more names didn't fit"
        room_left = right - left - xt.width - 30 * u
        if len(xt.lines) == 1 and width(s, small) <= room_left:
            c.text(p.m, body.y1 - 18 * u, s, small, t.text2)


def _label(c: Canvas, p: Page, box: Box, points, at, r: float, dots) -> int:
    """Names beside their dots where they cover least, joined by a line when they had to move away.
    Returns how many found no place."""
    u, t = p.u, c.t
    size = round((26 if len(points) <= 12 else 22) * u)
    h = size * 0.98
    taken: list[tuple[float, float, float, float]] = []
    out = 0
    order = sorted(range(len(points)), key=lambda i: (at[i][1], at[i][0]))
    for i in order:
        x, y = at[i]
        f = fit(points[i].name or "–", box.w * 0.55, size, 22 * u, True)
        color = points[i].color
        sw = size * 0.55 if color else 0
        w = f.width + (sw + 8 * u if sw else 0)
        best = None
        near = [(a, b) for a, b in dots if abs(a - x) < w + 200 * u and abs(b - y) < 220 * u and (a, b) != (x, y)]
        others = [q for j, q in enumerate(at) if j != i and q != (x, y)]
        gap = lambda q, a, b: math.hypot(max(q[0] - a, a - q[2], 0), max(q[1] - b, b - q[3], 0))  # noqa: E731
        for far, reach in enumerate((r + 8 * u, r + 34 * u, r + 70 * u, r + 120 * u, r + 180 * u)):
            for dx, dy in ((1, 0), (-1, 0), (0, -1), (0, 1), (1, -1), (-1, -1), (1, 1), (-1, 1)):
                k = 1 if not dx or not dy else 0.75
                cx, cy = x + dx * (reach * k + w / 2), y + dy * (reach * k + h / 2)
                if not dx:
                    cx = min(max(x, box.x0 + w / 2), box.x1 - w / 2)
                q = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                if q[0] < box.x0 or q[2] > box.x1 or q[1] < box.y0 or q[3] > box.y1:
                    continue
                if any(q[0] < b[2] + 8 and q[2] > b[0] - 8 and q[1] < b[3] + 4 and q[3] > b[1] - 4 for b in taken):
                    continue
                if any(q[0] < a + r and q[2] > a - r and q[1] < b + r and q[3] > b - r for a, b in at):
                    continue
                cost = far * 2 + (0.4 if dx and dy else 0) + 3 * sum(gap(q, a, b) < r + 2 for a, b in near)
                own = gap(q, x, y)
                cost += 2.5 * any(gap(q, a, b) < own * 1.3 for a, b in others)  # it would read as that dot's name
                if best is None or cost < best[0]:
                    best = (cost, q, far)
            if best and best[0] <= far * 2 + 2:
                break
        if best is None:
            out += 1
            continue
        _, q, far = best
        taken.append(q)
        if far or any(gap(q, a, b) < gap(q, x, y) * 1.3 for a, b in others):
            tip = (min(max(x, q[0]), q[2]), min(max(y, q[1]), q[3]))
            c.lines([[(x, y), tip]], t.axis, 2)
            c.dots([(x, y)], r, t.accent)
        if sw:
            c.swatch(q[0], (q[1] + q[3]) / 2, sw, color)
        c.text(q[0] + (sw + 8 * u if sw else 0), (q[1] + q[3] + f.size * CAP) / 2, f.lines[0], f.size, t.text, True, halo=round(4 * u))
        if f.cut:
            c.drawn.shortened.append(f.cut)
    return out


# --- passing map -----------------------------------------------------------------------------------

DEPTHS = [("deep", "Deep", "20+ yards"), ("medium", "Medium", "10–19"), ("short", "Short", "0–9"), ("behind", "Behind", "the line")]
SIDES = ["left", "middle", "right"]


def passmap(c: Canvas, p: Page, body: Box) -> None:
    u, t, d = p.u, c.t, p.content.passmap
    assert d is not None
    zones = {(z.depth, z.direction): z for z in d.zones}
    small = round(22 * u)
    y0 = _bar(c, p, 0, c.w, body.y0, d.measure)
    near, far = sorted(abs(s) for s in d.steps)
    digits = 2 if far < 1 else 0 if near == int(near) and far == int(far) else 1
    lo, hi = f"{near:.{digits}f}", f"{far:.{digits}f}"
    gutter = width("20+ yards", small) + 18 * u
    if p.wide:  # the scale stands beside the field
        key_w = 280 * u
        field = Box(p.m + gutter, y0 + 40 * u, c.w - p.m - key_w - 36 * u, body.y1 - 18 * u)
    else:
        field = Box(p.m + gutter, y0 + 40 * u, c.w - p.m, body.y1 - 100 * u)
    r, w = field.h / 4, field.w / 3
    for j, s in enumerate(SIDES):
        c.text(field.x0 + w * (j + 0.5), field.y0 - 12 * u, s.title(), small, t.text2, False, "m")
    for i, (key, name, yards) in enumerate(DEPTHS):
        cy = field.y0 + r * (i + 0.5)
        if r > 64 * u:
            c.text(p.m, cy - 4 * u, name, round(26 * u), t.text, True)
            c.text(p.m, cy + 4 * u + small * 0.95, yards, small, t.text2)
        else:
            c.text(p.m, cy + 26 * u * CAP / 2, name, round(26 * u), t.text, True)
        for j, side in enumerate(SIDES):
            _zone(c, p, Box(field.x0 + w * j + 9 * u, field.y0 + r * i + 7 * u, field.x0 + w * (j + 1) - 9 * u,
                            field.y0 + r * (i + 1) - 7 * u), zones.get((key, side)), near, far)
    # sidelines, a yard line between depths with ticks at the hash marks, and the line of scrimmage
    for i in (1, 2, 3):
        y = field.y0 + r * i
        c.hline(field.x0, field.x1, y, t.text if i == 3 else t.axis, 5 if i == 3 else 1)
    for x in (field.x0, field.x1):
        c.vline(x, field.y0, field.y1, t.text, 4)
    for x in (field.x0 + w, field.x0 + 2 * w):
        for i in range(41):
            if i % 10:
                y = field.y0 + field.h * i / 40
                c.hline(x - 5 * u, x + 5 * u, y, t.axis, 2)

    if p.wide:
        x = c.w - p.m - key_w
        names = [f"{hi} or more above", f"{lo} to {hi} above", f"within {lo}", f"{lo} to {hi} below", f"{hi} or more below"]
        y, step = field.y0 + 6 * u, min(58 * u, (field.h - 80 * u) / 6)
        c.text(x, y + small * CAP, "Against the league", small, t.text, True)
        y += small * CAP + 22 * u
        for name, fill in zip(names, reversed(t.steps)):
            c.rect(x, y, x + 40 * u, y + step * 0.68, fill, t.axis if fill == t.steps[2] else "")
            c.text(x + 56 * u, y + step * 0.34 + small * CAP / 2, name, small, t.text)
            y += step
        c.dashed_box(x, y, x + 40 * u, y + step * 0.68, t.axis)
        c.text(x + 56 * u, y + step * 0.34 + small * CAP / 2, "too few to colour", small, t.text2)
    else:
        y = body.y1 - 78 * u
        few = width("too few", small) + 52 * u
        x0, x1 = p.m, c.w - p.m - few - 28 * u
        s = (x1 - x0) / 5
        for i, fill in enumerate(t.steps):
            c.rect(x0 + s * i, y, x0 + s * (i + 1) - 3, y + 24 * u, fill, t.axis if i == 2 else "")
        base = y + 24 * u + 12 * u + small * CAP
        for i, text in ((1, f"−{hi}"), (2, f"−{lo}"), (3, f"+{lo}"), (4, f"+{hi}")):
            c.text(x0 + s * i, base, text, small, t.text2, False, "m")
        c.text(x0, base, "below", small, t.text2)
        c.text(x1, base, "above", small, t.text2, False, "r")
        c.dashed_box(c.w - p.m - few, y, c.w - p.m - few + 40 * u, y + 24 * u, t.axis)
        c.text(c.w - p.m, y + 12 * u + small * CAP / 2, "too few", small, t.text2, False, "r")


def _zone(c: Canvas, p: Page, b: Box, z: Zone | None, near: float, far: float) -> None:
    u, t = p.u, c.t
    if z is None or z.small or not real(z.gap):
        c.dashed_box(b.x0, b.y0, b.x1, b.y1, t.axis)
        ink = ink2 = t.text2
    else:
        step = 2 if abs(z.gap) < near else (4 if z.gap >= far else 3) if z.gap > 0 else (0 if z.gap <= -far else 1)
        c.rect(b.x0, b.y0, b.x1, b.y1, t.steps[step])
        ink = ink2 = theme.text_on(t.steps[step])
    text = said(z.gap_text) if z else "–"
    lines = [s for s in map(glyphs, z.lines if z else ("no throws",)) if s]
    room = b.w - 24 * u
    size = common(lines, room, min(22 * u + max(0, b.h - 130 * u) * 0.06, 28 * u), 22 * u) if lines else 0
    lead = size * 1.3
    for n in range(min(len(lines), int((b.h - 8 * u) // lead)) if p.wide and lines else 0, min(len(lines), 2) - 1, -1):
        # a wide field has short zones: the gap left, what's behind it right
        left = fit(text, room - max(width(s, size) for s in lines[:n]) - 14 * u, 62 * u, 34 * u, True)
        if left.cut:
            continue
        c.mid(b.x0 + 12 * u, (b.y0 + b.y1) / 2, left, ink)
        y = (b.y0 + b.y1 - (n - 1) * lead + size * CAP) / 2
        for i, s in enumerate(lines[:n]):
            c.text(b.x1 - 12 * u, y + i * lead, s, size, ink2, False, "r")
        return
    lines = lines[:max(0, int((b.h - 70 * u) // lead))] if lines else []
    num = fit(text, room, min(b.h - len(lines) * lead - 26 * u, 78 * u if p.story else 62 * u), 24 * u, True)
    block = num.height + len(lines) * lead + (4 * u if lines else 0)
    y = (b.y0 + b.y1 - block) / 2
    c.put((b.x0 + b.x1) / 2, y, num, ink, "m")
    for i, s in enumerate(lines):
        f = fit(s, room, size, 22 * u)
        c.put((b.x0 + b.x1) / 2, y + num.height + 4 * u + (i + 1) * lead - size * CAP, f, ink2, "m")


# --- win probability -------------------------------------------------------------------------------

def winprob(c: Canvas, p: Page, body: Box) -> None:
    """The final score, the home side's chance play by play, and the plays that moved it most."""
    g = p.content.game
    assert g is not None
    line = [(x, min(max(v, 0), 1)) for x, v in g.line if real(x) and real(v)]
    moments = [q for q in g.moments if real(q[0]) and real(q[1])]
    top = _scoreboard(c, p, body)
    chart, key = _chart_and_key(p, Box(0, top, c.w, body.y1), len(moments))
    # drawn first: only the moments that fit in words get a number on the line
    fitted = _moments(c, p, key, moments) if moments and key.h > 0 else 0
    status = g.status if g.status != "Final" else ""
    y = _bar(c, p, 0, chart.x1, top, "Win probability",
             status if fitted or not moments else f"no room for {len(moments)} numbered moments")
    chart = replace(chart, y0=y)
    if line:
        _chances(c, p, chart, line, moments[:fitted])
    else:
        _empty(c, p, chart, "No win probability for this game")


def _scoreboard(c: Canvas, p: Page, body: Box) -> float:
    """Both names and scores on one line, mirrored about the middle, the winner's score in the accent.
    Returns where it ends."""
    u, t, g = p.u, c.t, p.content.game
    points = [int(s) if (s := glyphs(v)).isascii() and s.isdigit() else None for v in (g.away_score, g.home_score)]
    won = -1 if None in points or points[0] == points[1] else int(points[1] > points[0])
    h = min((150 if p.story else 116) * u, body.h * 0.24)
    cy, half, small = body.y0 + 16 * u + h / 2, c.w / 2, round(22 * u)
    # the scores share one size, and each name gets what its score leaves
    scores = [said(g.away_score), said(g.home_score)]
    size = common(scores, half * 0.42, h * 1.15, 40 * u, True)
    nums = [fit(s, half * 0.42, size, 30 * u, True) for s in scores]
    rooms = [half - 34 * u - n.width - 28 * u - p.m for n in nums]
    names = [g.away or "–", g.home or "–"]
    # so do the names: on one line if that stays readable, else on two
    team, deep = min(fit(s, r, 52 * u, 24 * u, True).size for s, r in zip(names, rooms)), 1
    if team < 30 * u:
        most = min(44 * u, (h - 36 * u) / (1.22 + CAP))
        team, deep = min(fit(s, r, most, 24 * u, True, 2, True).size for s, r in zip(names, rooms)), 2

    c.hline(0, c.w, body.y0, t.border)
    c.hline(half - 14 * u, half + 14 * u, cy, t.axis, 4)
    for i, (color, where) in enumerate(((g.away_color, "away"), (g.home_color, "home"))):
        out, align = (-1, "r") if i == 0 else (1, "l")  # which way is outward from the middle
        ink = t.text2 if won == 1 - i else t.text
        x = half + out * 34 * u
        c.mid(x, cy, nums[i], t.accent if won == i else ink, align)
        x += out * (nums[i].width + 28 * u)
        name = fit(names[i], rooms[i], team, team, True, deep, deep == 2)
        top = cy - (name.height + 20 * u + small * CAP) / 2
        c.put(x, top, name, ink, align)
        y, sw = top + name.height + 20 * u + small * CAP / 2, 18 * u
        if c.swatch(x - sw if i == 0 else x, y, sw, color):
            x += out * (sw + 10 * u)
        c.text(x, y + small * CAP / 2, "neutral field" if g.neutral else where, small, t.text2, False, align)
    return body.y0 + h + 32 * u


def _chart_and_key(p: Page, box: Box, moments: int) -> tuple[Box, Box]:
    """Where the line goes and where its moments do: the right of a wide image, else the lower part."""
    u = p.u
    if p.wide:
        split = box.x1 * 0.54
        return replace(box, x1=split if moments else box.x1), replace(box, x0=split)
    want = min(box.h * (0.48 if p.story else 0.46), (50 + moments * (130 if p.story else 80)) * u) if moments else 0
    if box.h - want < 270 * u:  # the line comes first; what's left may hold a moment or two
        want = max(box.h - 270 * u, 0)
        want = want if want >= 120 * u else 0
    return replace(box, y1=box.y1 - want), replace(box, y0=box.y1 - want)


def _chances(c: Canvas, p: Page, box: Box, line, moments) -> None:
    """The home side's chance as a stepped line over the quarters, filled toward the likelier winner, with
    each moment's number beside it."""
    u, t, g, small = p.u, c.t, p.content.game, round(22 * p.u)
    # each team's name is on the side of the line that means it is winning
    left, right = p.m + width("100%", small) + 14 * u, box.x1 - (p.m if box.x1 == c.w else 30 * u)
    home = fit(f"↑ {g.home} more likely", right - left, 24 * u, 22 * u, True)
    away = fit(f"↓ {g.away} more likely", right - left, 24 * u, 22 * u, True)
    c.put(left, box.y0 + 14 * u, home)
    c.put(left, box.y1 - 14 * u - away.height, away)
    plot = Box(left, box.y0 + 14 * u + home.height + 18 * u, right, box.y1 - 14 * u - away.height - 14 * u - small * CAP - 14 * u)

    quarters = [(x, glyphs(s)) for x, s in g.quarters if real(x)]
    times = [x for x, _ in [*line, *quarters]]
    lo, hi = min(times), max(times)
    hi = hi if hi > lo else lo + 1
    X = lambda x: left + (x - lo) / (hi - lo) * (right - left)  # noqa: E731
    Y = lambda v: plot.y1 - v * plot.h  # noqa: E731

    # a chance holds until the next play changes it, so the line goes across and then up or down
    path = [(X(line[0][0]), Y(line[0][1]))]
    for x, v in line[1:]:
        path += [(X(x), path[-1][1]), (X(x), Y(v))]
    steps = list(zip(path, path[1:]))
    for (a, y), (b, _) in steps:
        c.rect(a, min(y, Y(0.5)), b, max(y, Y(0.5)), t.grid)
    for v, least in ((0, 30), (0.25, 120), (0.5, 60), (0.75, 120), (1, 30)):  # the height each label needs
        c.hline(left, right, Y(v), t.axis if v == 0.5 else t.grid, 2 if v == 0.5 else 1)
        if plot.h > least * u:
            c.text(left - 14 * u, Y(v) + small * CAP / 2, f"{v:.0%}", small, t.text2, False, "r")
    _quarters(c, p, plot, [(X(x), s) for x, s in quarters])
    r = 2.5 * u
    for (a, y), (b, z) in steps or [(path[0], path[0])]:
        c.rect(min(a, b) - r, min(y, z) - r, max(a, b) + r, max(y, z) + r, t.accent)

    tag = 30 * u
    at = [(X(min(max(x, lo), hi)), Y(min(max(v, 0), 1))) for x, v, _, _ in moments]
    for i, (point, spot) in enumerate(zip(at, _tag_spots(at, steps, plot, tag, u)), 1):
        if spot:
            x, y = spot
            c.lines([[point, spot]], t.text2, 2)
            c.dots([point], 7 * u, t.text)
            c.rect(x - tag / 2, y - tag / 2, x + tag / 2, y + tag / 2, t.text)
            c.text(x, y + small * CAP / 2, str(i), small, t.bg, True, "m")


def _quarters(c: Canvas, p: Page, plot: Box, starts) -> None:
    """A dotted line where each quarter starts and its name under the middle of it, if it clears the one before."""
    u, small = p.u, round(22 * p.u)
    edge = -math.inf
    for (x, s), (end, _) in zip(starts, [*starts[1:], (plot.x1, "")]):
        if x > plot.x0:
            c.dotted(x, plot.y0, x, plot.y1, c.t.axis, 2, 10)
        w = width(s, small)
        a = min(max((x + end) / 2 - w / 2, plot.x0), plot.x1 - w)
        if a > edge + 10 * u:
            c.text(a, plot.y1 + 14 * u + small * CAP, s, small, c.t.text2)
            edge = a + w


def _tag_spots(points, steps, plot: Box, tag: float, u: float) -> list[tuple[float, float] | None]:
    """A centre for each point's numbered tag, None where there's no room. 96 spots in six rings around the
    point are tried: one outside the plot or on another tag is out, and of the rest the cheapest wins. Distance
    costs a little; covering the line, a point or another tag's lead costs more than any distance saves."""
    half = tag / 2 + 5 * u  # a tag with some air around it
    near = lambda a, b, d: abs(a[0] - b[0]) < d and abs(a[1] - b[1]) < d  # noqa: E731
    ring = [(d * tag * math.cos(k * math.pi / 8), d * tag * math.sin(k * math.pi / 8))
            for d in (1.3, 1.9, 2.6, 3.4, 4.4, 5.6) for k in range(16)]
    spots, leads = [], []  # leads: points along the lines from tags to their moments
    for x, y in points:
        taken = [s for s in spots if s]
        best = None
        for dx, dy in ring:
            spot = (x + dx, y + dy)
            if not (plot.x0 + half <= spot[0] <= plot.x1 - tag / 2 and plot.y0 + half <= spot[1] <= plot.y1 - half):
                continue
            if any(near(spot, s, tag + 6) for s in taken):
                continue
            lead = [(x + dx * k / 12, y + dy * k / 12) for k in range(13)]
            on_line = any(min(a[0], b[0]) < spot[0] + half and max(a[0], b[0]) > spot[0] - half
                          and min(a[1], b[1]) < spot[1] + half and max(a[1], b[1]) > spot[1] - half for a, b in steps)
            on_points = sum(near(spot, q, half + 7 * u) for q in points)
            crosses = any(near(q, s, half) for q in lead for s in taken)
            crossed = any(near(q, spot, half) for q in leads)
            cost = math.hypot(dx, dy) / tag + 6 * on_line + 6 * on_points + 4 * crosses + 4 * crossed
            if best is None or cost < best[0]:
                best = (cost, spot, lead)
        spots.append(best[1] if best else None)
        leads += best[2] if best else []
    return spots


def _moments(c: Canvas, p: Page, box: Box, moments) -> int:
    """The numbered plays in words. Returns how many fit."""
    u, t = p.u, c.t
    left = box.x0 + (28 * u if box.x0 else p.m)
    right = c.w - p.m
    small = round(22 * u)
    tag = 30 * u
    if box.x0:
        c.vline(box.x0, box.y0, box.y1, t.border)
    clock_w = max(width(glyphs(q[2]), small, True) for q in moments) + 20 * u
    stacked = p.wide or p.story  # the clock above the words, or beside them
    x_words = left + tag + 16 * u + (0 if stacked else clock_w)
    free = box.h - 44 * u
    for lines in (3, 2, 1):
        words = [fit(q[3], right - x_words, 26 * u if p.story else 24 * u, 22 * u, False, lines) if glyphs(q[3]) else None for q in moments]
        heights = [(f.height if f else small * CAP) + (small * CAP + 12 * u if stacked else 0) + 22 * u for f in words]
        n = 0
        while n < len(moments) and sum(heights[:n + 1]) <= free:
            n += 1
        # a few whole moments say more than many cut short
        if n == len(moments) or n >= (2 if p.wide else 3) and (lines == 2 or not any(f and f.cut for f in words[:n])):
            break
    if not n:
        return 0
    y = _bar(c, p, box.x0, c.w, box.y0, "Biggest moments", f"{n} of {len(moments)} shown" if n < len(moments) else "numbered on the line")
    extra = min((box.y1 - y - sum(heights[:n])) / n, 40 * u)
    for i in range(n):
        h = heights[i] + extra
        cy = y + h / 2
        if i:
            c.hline(left, right, y, t.line)
        f = words[i]
        top = cy - (heights[i] - 22 * u) / 2
        ty = top + small * CAP / 2 if stacked or (f and len(f.lines) > 1) else cy
        c.rect(left, ty - tag / 2, left + tag, ty + tag / 2, t.text)
        c.text(left + tag / 2, ty + small * CAP / 2, str(i + 1), small, t.bg, True, "m")
        c.text(left + tag + 16 * u, ty + small * CAP / 2, glyphs(moments[i][2]), small, t.text2, True)
        if f:
            c.put(x_words, top + (small * CAP + 12 * u if stacked else 0), f, t.text)
        y += h
    return n


# --- putting it together ---------------------------------------------------------------------------

def _empty(c: Canvas, p: Page, box: Box, text: str) -> None:
    c.mid((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, fit(text, c.w - 2 * p.m, 40 * p.u, 24 * p.u, True, 2), c.t.text2, "m")


DRAW = {"stat": stat, "leaderboard": leaderboard, "card": card, "versus": versus, "trend": trend, "scatter": scatter,
        "map": passmap, "winprob": winprob}
# templates with a name or a score larger than the title
QUIET_TITLE = {"card": 44, "stat": 48, "winprob": 50, "versus": 52}


def render(content: Content, spec: Spec) -> tuple[Image.Image, Drawn]:
    """The graphic, and what was drawn on it. A template the content can't fill becomes its best one."""
    can = content.templates()
    name = spec.template if spec.template in can else can[0] if can else ""
    size = spec.size if spec.size in SIZES else "square"
    spec = replace(spec, size=size, rows=max(int(spec.rows), 1))
    _, w, h = SIZES[size]
    c = Canvas((w, h), tokens(spec.mode, spec.accent))
    p = Page(content, spec, UNIT[size], MARGIN[size])
    foot = _footer(c, p)
    body = Box(0, _head(c, p, QUIET_TITLE.get(name, 62)), w, foot)
    if name:
        DRAW[name](c, p, body)
    else:
        c.hline(0, w, body.y0, c.t.border)
        _empty(c, p, body, "Nothing to draw for this selection")
    return c.im, c.drawn


def png(content: Content, spec: Spec) -> bytes:
    return encode(render(content, spec)[0])


def encode(im: Image.Image) -> bytes:
    """The image as a PNG file. The image is closed."""
    out = io.BytesIO()
    im.save(out, "PNG", compress_level=6)
    im.close()
    return out.getvalue()
