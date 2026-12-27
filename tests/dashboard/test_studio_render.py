"""The Studio's images, checked from what the renderer reports it drew: texts and their boxes."""

import io
import itertools
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import theme  # noqa: E402
from studio import draw, model, templates  # noqa: E402
from studio.model import (Card, Content, Figure, Game, Line, PassMap, Point, Row, Scatter, Spec, Trend,  # noqa: E402
                          Zone)

NAN = float("nan")
LONG = "Equanimeous Tristan Imhotep J. St. Brown-Vanderbilt III"
NAMES = ["Patrick Mahomes", "Amon-Ra St. Brown", "Equanimeous St. Brown", "Ja'Marr Chase", "Tom Brady", "Josh Allen",
         "Drew Brees", "Peyton Manning", "Jameis Winston", "Ben Roethlisberger", "Joe Burrow", "José Núñez", "Dak Prescott",
         "Lamar Jackson", "Jared Goff", "Brock Purdy", "Jordan Love", "Daniel Jones"]


def board(values, names=NAMES, fmt="{:,}", extra=True):
    ranks = [1 + sum(real(w) and real(v) and w > v for w in values) for v in values]
    return tuple(Row(r, names[i % len(names)], f"KC · Week {i + 1}, 2012 vs JAX", v, fmt.format(v), "#002244",
                     (("Cmp/att", f"{i + 20}/40"), ("TD", f"{i + 101}")) if extra else ())
                 for i, (r, v) in enumerate(zip(ranks, values)))


def real(v):
    return isinstance(v, (int, float)) and math.isfinite(v)


def person(name, shift=0, n=8):
    labels = ["Passing yards", "Passing TDs", "EPA per dropback", "Completion %", "Interception %", "Sack %", "Rushing yards",
              "Yards per attempt", "First downs", "Success %", "Air yards", "Games"]
    return Card(name, "Kansas City Chiefs · QB · 2023",
                tuple(Figure(s, f"{4183 - i * 311 + shift:,}", f"{i + 1}th of 32 QBs", 4183.0 - i * 311 + shift, 97.0 - 8 * i)
                      for i, s in enumerate(labels[:n])), "#E31837", "15")


def zones(gap=0.12):
    got = []
    for i, (d, s) in enumerate(itertools.product(["deep", "medium", "short", "behind"], ["left", "middle", "right"])):
        g = None if i == 9 else gap * (i - 5)
        got.append(Zone(d, s, g, "–" if g is None else f"{g:+.2f}", (f"{i * 7} throws", f"{30 + i}% complete", "+0.21 EPA each"), i == 1))
    return tuple(got)


BASE = Content(
    "Most passing yards in a season", "Every quarterback season since 1999", "Regular season · 1999–2026 · minimum 14 attempts per team game",
    "Data through week 15 of 2026", ("Seasons had 16 games through 2020 and 17 since 2021.",), "Passing yards",
    rows=board([5477 - 37 * i for i in range(18)]), more_rows=745, card=person("Patrick Mahomes"),
    versus=(person("Patrick Mahomes"), person("Josh Allen", 12)), lower_better=frozenset({"Interception %", "Sack %"}),
    trend=Trend(tuple(Line(n, tuple((w, 9.0 * w / (k + 1) + (w * 7 % 5)) for w in range(1, 16))) for k, n in enumerate(NAMES[:3])),
                "Week", "Cumulative EPA", ".0f", tuple((w, f"W{w}") for w in range(1, 16)),
                tuple(Line("", tuple((w, w * (k - 9) * 0.6) for w in range(1, 16))) for k in range(20)), True),
    scatter=Scatter(tuple(Point(NAMES[i % 18], 1 + (i * 37 % 29) / 10, (i * 53 % 31) / 100 - 0.1, i < 9, "#0076B6") for i in range(34)),
                    "Interception %", "EPA per dropback", ".1f", "+.2f", False, True, "efficient and careful"),
    passmap=PassMap(zones(), "EPA per attempt, against the league", (0.10, 0.35)),
    game=Game("New England Patriots", "Atlanta Falcons", "34", "28",
              tuple((x * 20, min(1.0, max(0.0, 0.5 + 0.45 * math.sin(x / 28)))) for x in range(190)),
              ((0, "Q1"), (900, "Q2"), (1800, "Q3"), (2700, "Q4"), (3600, "OT")),
              tuple((x, 0.5 + 0.45 * math.sin(x / 560), f"Q{i + 1} 0:57", "T.Brady pass short left to J.Edelman to ATL 25 for 15 yards. " * k)
                    for i, (x, k) in enumerate([(3543, 2), (3700, 1), (941, 1), (3760, 2), (3790, 1)])), "#002244", "#A71930"),
)
EVERY = list(itertools.product(model.TEMPLATES, model.SIZES))


def joined(texts):
    return " ".join(s for s, _ in texts)


def check(content, spec):
    """Render, and hold what's true of every graphic. Returns what was drawn."""
    im, drawn = templates.render(content, spec)
    _, w, h = model.SIZES[spec.size]
    assert im.size == (w, h) and im.mode == "RGB"
    m = templates.MARGIN[spec.size]
    for s, (x0, y0, x1, y1) in drawn.texts:
        # Pillow's box starts at the pen, a little left of a large digit's ink
        assert x0 >= m - 3 - 0.06 * (y1 - y0) and x1 <= w - m + 3 and y0 >= 0 and y1 <= h - 4, f"{s!r} leaves the margins: {x0, y0, x1, y1}"
    for (s, a), (t, b) in itertools.combinations(drawn.texts, 2):
        assert not (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]), f"{s!r} overlaps {t!r}"
    everything = joined(drawn.texts)
    for needed in (content.scope, *content.notes, content.updated, model.SITE, content.credit):
        # a long unbroken word is split over lines, so compare without spaces
        assert draw.glyphs(needed).replace(" ", "") in everything.replace(" ", ""), needed
        assert draw.glyphs(needed) not in drawn.shortened
    im.close()
    return drawn


@pytest.mark.parametrize("mode", model.MODES)
@pytest.mark.parametrize("template,size", EVERY)
def test_every_template(template, size, mode):
    drawn = check(BASE, Spec(template=template, size=size, mode=mode))
    assert BASE.title in joined(drawn.texts) and BASE.subtitle in joined(drawn.texts)


def test_accents_and_png():
    for accent in model.ACCENTS:
        data = templates.png(BASE, Spec(template="stat", accent=accent))
        with Image.open(io.BytesIO(data)) as im:
            assert im.size == (1080, 1080) and im.format == "PNG"
            want = tuple(int(model.ACCENTS[accent][0][i:i + 2], 16) for i in (1, 3, 5))
            assert want in {rgb for _, rgb in im.getcolors(1 << 20)}


def test_unfillable_template_falls_back():
    only = replace(BASE, game=None, passmap=None, versus=(), card=None)
    a, b = (templates.render(only, Spec(template=t))[1].texts for t in ("winprob", "leaderboard"))
    assert a == b


@pytest.mark.parametrize("size", model.SIZES)
def test_numbers_are_the_contents(size):
    texts = [s for s, _ in check(BASE, Spec(template="leaderboard", size=size, rows=10)).texts]
    assert [s for s in texts if s in {r.text for r in BASE.rows}] == [r.text for r in BASE.rows[:10]]
    texts = [s for s, _ in check(BASE, Spec(template="versus", size=size)).texts]
    assert {f.text for c in BASE.versus for f in c.figures} <= set(texts)
    texts = [s for s, _ in check(BASE, Spec(template="map", size=size)).texts]
    assert all(texts.count(z.gap_text) >= 1 for z in BASE.passmap.zones)
    texts = [s for s, _ in check(BASE, Spec(template="winprob", size=size)).texts]
    assert {"34", "28"} <= set(texts)


@pytest.mark.parametrize("template,size", EVERY)
def test_nothing_is_too_small_to_read(template, size, monkeypatch):
    sizes = []
    plain = draw.Canvas.text
    monkeypatch.setattr(draw.Canvas, "text", lambda self, x, b, s, n, *a, **k: sizes.append((n, b, s)) or plain(self, x, b, s, n, *a, **k))
    templates.render(BASE, Spec(template=template, size=size))
    credit = next(b for _, b, s in sizes if s == model.CREDIT)
    for n, base, s in sizes:
        footer = base > credit - 140
        assert n >= (20 if footer else 22) * templates.UNIT[size] - 1, (n, s)


# --- titles people type ---------------------------------------------------------------------------

HOSTILE = ["<script>alert(1)</script><b>x</b>", "a\u202eevil\u202c \u200b\u2066b", "x" * 500, "W" * 90, "🏈🔥 Fire 🔥", "日本語のタイトル",
           "nul\x00here\n\ttab", "🏈", "  ", "Ω≈ç√ ≥ ▸ é ñ ’ – −", "e\u0301\u0327" * 60, "ﷺ" * 40, "%s {0} \\n", "Two words " * 9]


@pytest.mark.parametrize("title", HOSTILE)
def test_typed_titles_are_safe_and_change_nothing_else(title):
    # built without parse(), so render's own cleaning is what's tested
    for template in ("leaderboard", "card"):
        plain = check(BASE, Spec(template=template))
        got = check(BASE, Spec(template=template, title=title, subtitle=title))
        rest = lambda d: {s for s, _ in d.texts} - {BASE.title, BASE.subtitle}  # noqa: E731
        numbers = {r.text for r in BASE.rows[:10]} if template == "leaderboard" else {f.text for f in BASE.card.figures}
        assert numbers <= rest(got) and {model.CREDIT, BASE.scope, BASE.updated} <= rest(got)
        assert rest(plain) - rest(got) == set()
        assert all(draw.glyphs(s) == s for s, _ in got.texts if not s.startswith(" "))


def test_title_replaces_only_the_title():
    got = check(BASE, Spec(template="leaderboard", title="My headline"))
    assert "My headline" in joined(got.texts) and BASE.title not in joined(got.texts) and BASE.subtitle in joined(got.texts)
    assert BASE.title in joined(check(BASE, Spec(title="🏈🏈")).texts)  # nothing left to draw


def test_glyphs():
    assert draw.glyphs("José Núñez’s – −3 ≥ ▸ …") == "José Núñez’s – −3 ≥ ▸ …"
    assert draw.glyphs("Ștefan") == "Stefan" and draw.glyphs("ok 🏈") == "ok" and draw.glyphs("日本") == "□□"
    blank = draw.font(40).getmask("\U0010ffff").getbbox(), bytes(draw.font(40).getmask("\U0010ffff"))
    for a, b in draw.HAS:
        for ch in map(chr, range(a, b + 1)):
            for bold in (False, True):
                assert ch.isspace() or bytes(draw.font(40, bold).getmask(ch)) != blank[1], hex(ord(ch))


def test_fit():
    f = draw.fit("Patrick Mahomes", 400, 80, 22, True)
    assert f.lines == ("Patrick Mahomes",) and f.width <= 400 and not f.cut
    f = draw.fit("x" * 300, 400, 40, 22, False, 2)
    assert len(f.lines) == 2 and f.lines[1].endswith("…") and f.cut and f.width <= 400
    assert " ".join(draw.wrap("one two · three four", 22, False, 90)) == "one two · three four"


# --- ties, counts and bars ------------------------------------------------------------------------

@pytest.mark.parametrize("size", model.SIZES)
def test_a_cut_through_a_tie_says_so(size):
    k = replace(BASE, rows=board([9, 8, 7, 7, 6, 6, 6, 6, 5]), more_rows=0)
    text = joined(check(k, Spec(template="leaderboard", size=size, rows=6)).texts)
    assert "+2 more tied for 5th" in text and "6 of 9 shown" in text
    assert "tied" not in joined(check(k, Spec(template="leaderboard", size=size, rows=4)).texts)
    k = replace(k, rows=board([9, 8, 7, 7, 7]), more_rows=30, more_tied=12)  # ties among the rows that weren't sent count too
    assert "+13 more tied for 3rd" in joined(check(k, Spec(template="leaderboard", size=size, rows=4)).texts)
    assert "+12 more tied for 3rd" in joined(check(k, Spec(template="leaderboard", size=size, rows=5)).texts)
    assert "tied" not in joined(check(replace(k, more_tied=0), Spec(template="leaderboard", size=size, rows=5)).texts)


def test_stat_says_when_first_is_shared():
    k = replace(BASE, rows=board([4, 4, 4, 3]), more_rows=0)
    assert "Tied for 1st with 2 others" in joined(check(k, Spec(template="stat")).texts)
    assert "Tied for 1st with 11 others" in joined(check(replace(k, rows=k.rows[:3], more_rows=40, more_tied=9), Spec(template="stat")).texts)
    assert "1st of 763" in joined(check(BASE, Spec(template="stat")).texts)


def test_bars_only_where_they_mean_something():
    assert templates._bars(board([5, 3, 1])) == "up"
    assert templates._bars(board([5, 3, -1])) == "both"
    assert templates._bars(board([5, 5, 5])) == templates._bars(board([5000, 4990, 4980])) == ""
    assert templates._bars(board([-1, -2])) == templates._bars(board([5])) == ""
    # where less is better the best would have the shortest bar, and a blue bar would mean worse
    assert templates._bars(board([1, 2, 3]), True) == templates._bars(board([-1, 2, 3]), True) == ""


@pytest.mark.parametrize("size", model.SIZES)
def test_fifteen_rows(size):
    texts = joined(check(BASE, Spec(template="leaderboard", size=size, rows=15)).texts)
    assert "15 of 763 shown" in texts


def test_a_wide_row_keeps_its_detail():
    for detail in ("CLE · 2025", "LV/MIN · 15 games", "KC · Week 11, 2012 v JAX"):
        k = replace(BASE, rows=tuple(replace(r, detail=detail) for r in BASE.rows))
        assert not check(k, Spec(template="leaderboard", size="wide", rows=9)).shortened


def test_a_detail_loses_whole_parts():
    """ "GB · 16 g…" says less than "GB"."""
    parts = ["LV/MIN", "Conference championship, 2016 v KC", "quarterback", "16 games"]
    k = replace(BASE, rows=tuple(replace(r, detail=" · ".join(parts), extra=()) for r in BASE.rows))
    for size, rows in itertools.product(model.SIZES, (3, 10, 15)):
        drawn = check(k, Spec(template="leaderboard", size=size, rows=rows))
        texts = [s for s, _ in drawn.texts]
        assert not any("…" in s for s in texts)
        got = [s for s in texts if "2016" in s]  # the year is on every row, whatever else had to go
        assert len(got) == len([s for s in texts if s in {r.text for r in k.rows}])
        whole = {" · ".join(p) for n in (1, 2, 3, 4) for p in itertools.combinations(parts, n)}
        assert set(got) <= whole | {"Conference championship, 2016"}
        assert bool(drawn.shortened) == any(s != " · ".join(parts) for s in got)


def test_figures_in_a_sentence():
    said = templates._said_after
    assert said("Points against", "309") == "309 points against" and said("Pass TDs", "1") == "1 pass TD"
    assert said("TFL", "12") == "12 TFL" and said("Tackles for loss", "1") == "1 tackles for loss" and said("EPA/play", "0.1") == "0.1 EPA/play"


def test_versus_marks():
    f = lambda v, s=None: Figure("x", s or f"{v}", "", v)  # noqa: E731
    assert templates._better(f(2.0), f(1.0), False) == 0 and templates._better(f(2.0), f(1.0), True) == 1
    assert templates._better(f(2.0), f(2.0), False) == -1 and templates._better(f(NAN), f(2.0), False) == -1
    assert templates._better(f(8.12, "8.1"), f(8.14, "8.1"), False) == -1  # a tie as printed
    assert templates._better(replace(f(2.0), neutral=True), f(1.0), False) == -1


@pytest.mark.parametrize("size", model.SIZES)
def test_a_neutral_field_has_no_home_team(size):
    plain = [s for s, _ in check(BASE, Spec(template="winprob", size=size)).texts]
    assert {"home", "away"} <= set(plain) and "neutral field" not in plain
    k = replace(BASE, game=replace(BASE.game, neutral=True, status="Final/OT"))
    texts = [s for s, _ in check(k, Spec(template="winprob", size=size)).texts]
    assert not {"home", "away"} & set(texts) and texts.count("neutral field") == 2 and "Final/OT" in texts


# --- shapes the data can take ---------------------------------------------------------------------

def _one(x=1.0, y=2.0):
    return Trend((Line("Only One", ((x, y),)),), "Week", "EPA", ".1f")


NOTES = tuple(f"Note {i}: " + "tackles for loss were not recorded in these seasons, so players from then are missing. " * 2 for i in range(4))
FLAT = Trend((Line("A", ((1, 5.0), (2, 5.0))), Line("B", ((1, 5.0), (2, 5.0))), Line(LONG, ((1, 5.0), (2, 5.0)))), "Week", "EPA", ".0f")
EDGES = {
    "long names": replace(BASE, rows=board([9000 - i * 500 for i in range(15)], [LONG, "Bo Nix"]), card=person(LONG),
                          versus=(person(LONG), person("W" * 44)), trend=replace(BASE.trend, lines=tuple(replace(q, name=LONG) for q in BASE.trend.lines)),
                          scatter=replace(BASE.scatter, points=tuple(replace(q, name=LONG) for q in BASE.scatter.points)),
                          game=replace(BASE.game, away="The Washington Football Team of Landover", home=LONG)),
    "missing values": replace(BASE, rows=tuple(replace(r, value=NAN, text="nan") for r in BASE.rows[:4]),
                              card=replace(BASE.card, figures=tuple(replace(f, text="None", value=None, percentile=NAN) for f in BASE.card.figures)),
                              versus=tuple(replace(c, figures=tuple(replace(f, value=None, text="") for f in c.figures)) for c in BASE.versus),
                              trend=Trend((Line("A", ((1, NAN), (2, 3.0), (3, NAN))),), "Week", "EPA"),
                              scatter=replace(BASE.scatter, points=(*BASE.scatter.points[:3], Point("Gone", NAN, 1.0, True))),
                              passmap=replace(BASE.passmap, zones=BASE.passmap.zones[:5]),
                              game=replace(BASE.game, away_score="", home_score="None", line=((0, NAN), (5, 0.4)), moments=())),
    "nothing inside": replace(BASE, card=replace(BASE.card, figures=(), color="", number="", detail=""), versus=(Card("", "", ()), Card("", "", ())),
                              trend=Trend((), "", ""), scatter=Scatter((), "x", "y", "", ""), passmap=PassMap((), "", (0.1, 0.3)),
                              game=Game("", "", "", "", (), (), ())),
    "one of each": replace(BASE, rows=BASE.rows[:1], more_rows=0, card=person("Patrick Mahomes", n=1), versus=(person("A", n=1), person("B", n=1)),
                           trend=_one(), scatter=replace(BASE.scatter, points=(Point("Only One", 1.0, 1.0, True),)), game=replace(BASE.game, line=((0, 0.5),))),
    "two rows": replace(BASE, rows=BASE.rows[:2], more_rows=0),
    "no notes": replace(BASE, notes=(), subtitle="", value_label=""),
    "all equal": replace(BASE, rows=board([3] * 18), trend=FLAT, versus=(BASE.versus[0], BASE.versus[0]),
                         scatter=replace(BASE.scatter, points=tuple(Point(n, 2.0, 0.0, True) for n in NAMES[:8]))),
    "negative": replace(BASE, rows=board([0.5 - 0.1 * i for i in range(12)], fmt="{:+.3f}"), trend=_one(3, -4.0)),
    "crowd": replace(BASE, scatter=replace(BASE.scatter, points=tuple(Point(NAMES[i % 18], i % 7 / 9, i % 5 / 9, i < 40) for i in range(900))),
                     card=person("Patrick Mahomes", n=12), versus=(person("A", n=12), person("B", 3, n=12)),
                     trend=replace(BASE.trend, lines=tuple(Line(f"Player {i}", ((1, i / 10), (2, i / 9))) for i in range(9)))),
}


TOUCHES = {"two rows": ["leaderboard", "stat"], "no notes": ["leaderboard", "stat", "trend"],
           "negative": ["leaderboard", "stat", "trend"], "crowd": ["scatter", "card", "versus", "trend"]}


@pytest.mark.parametrize("edge,template", [(e, t) for e in EDGES for t in TOUCHES.get(e, model.TEMPLATES)])
@pytest.mark.parametrize("size", model.SIZES)
def test_edges(edge, template, size):
    drawn = check(EDGES[edge], Spec(template=template, size=size, rows=15))
    assert not any(s.lower() in ("nan", "none") for s, _ in drawn.texts)


@pytest.mark.parametrize("template,size", EVERY)
def test_a_long_scope_and_four_notes_are_whole(template, size):
    k = replace(BASE, scope=" · ".join(["minimum 200 attempts and at least one start on the road"] * 7), notes=NOTES,
                updated="Data through week 15 of 2026, exported 2026-12-24 17:36 UTC, projections excluded from every figure")
    check(k, Spec(template=template, size=size, rows=15, title="W" * 90, subtitle="w" * 140))


@pytest.mark.parametrize("size", model.SIZES)
def test_empty_content(size):
    drawn = check(Content("", "", "", ""), Spec(size=size))
    assert "Nothing to draw for this selection" in joined(drawn.texts)


# --- colour, threads ------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", model.MODES)
def test_colours_are_readable(mode):
    for accent in model.ACCENTS:
        t = draw.tokens(mode, accent)
        for ink in (t.text, t.text2, t.pos, t.neg, t.accent):
            assert theme.contrast(ink, t.bg) >= 4.5, ink
        assert theme.contrast(t.text2, t.surface) >= 4.5
        assert all(theme.contrast(theme.text_on(s), s) >= 4.5 for s in t.steps)


def test_many_threads_draw_the_same_images():
    specs = [Spec(template=t, size="square", mode=m) for t in model.TEMPLATES for m in model.MODES]
    alone = [templates.png(BASE, s) for s in specs]
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda s: templates.png(BASE, s), specs * 2)) == alone * 2


@pytest.mark.parametrize("size", model.SIZES)
@pytest.mark.parametrize("lines", [1, 3, 5])
def test_every_named_line_prints_its_last_value(size, lines):
    names = ["Al Short", "Bo Middle", "Cy Long-Hyphenated", "Di Fourth", "Ed Fifth"][:lines]
    trend = Trend(tuple(Line(n, ((1, 1.0), (2, 137.0 - 11 * k))) for k, n in enumerate(names)), "Week", "EPA")
    im, drawn = templates.render(replace(BASE, trend=trend), Spec(template="trend", size=size))
    im.close()
    words = " ".join(t for t, _ in drawn.texts)
    for k, n in enumerate(names):
        assert n in words and str(137 - 11 * k) in words
