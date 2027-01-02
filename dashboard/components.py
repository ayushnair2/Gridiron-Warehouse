"""Reusable page pieces. Each renders HTML styled by theme.CSS; every string is escaped.

Pages are stacks of ruled panes: page() states what the page is, one focal piece follows
(player_header, hero, race or a chart), then section() panes in order of importance.
Pages carry no styling of their own.
"""

import re
from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from typing import Callable
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import streamlit as st

import glossary
import theme
from warehouse import latest_snapshot, season_table

REPO_URL = "https://github.com/ayushnair2/Gridiron-Warehouse"


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def apply_theme() -> None:
    _html(theme.CSS)


# --- shell ---------------------------------------------------------------------------

def top_bar(groups: dict[str, list], current, state: str) -> None:
    """Brand, the groups of pages, and what the data covers; under it, the current group's pages.
    page_link keeps the session, so moving between pages doesn't reload the app. On a phone
    every page is in one menu, under its group's name."""
    def link(p, label, here):
        if here:
            _html(f'<div class="here" aria-current="page">{escape(label)}</div>')
        else:
            st.page_link(p, label=label)
    here = next((g for g, items in groups.items() if any(p.title == current.title for p in items)), None)
    with st.container(key="bar", horizontal=True, vertical_alignment="center", gap=None):
        _html('<div class="brand">GRIDIRON WAREHOUSE</div>')
        with st.container(key="links", horizontal=True, gap=None):
            for name, items in groups.items():
                link(items[0], name, name == here)
            st.page_link(REPO_URL, label="Code")
        with st.container(key="menu"):
            # keyed by page, so choosing one remounts it closed
            with st.popover("Menu", key=f"menu-{current.url_path or 'home'}"):
                single = [p for items in groups.values() if len(items) == 1 for p in items]
                for n, (name, items) in enumerate([("", single), *((g, i) for g, i in groups.items() if len(i) > 1)]):
                    if name:
                        st.caption(name)
                    with st.container(key=f"group{n}", horizontal=True, gap=None):
                        for p in items:
                            link(p, p.title, p.title == current.title)
                        if not name:
                            st.page_link(REPO_URL, label="Code")
        _html(f'<div class="state">{escape(state)}</div>')
    if here and len(groups[here]) > 1:
        with st.container(key="sub", horizontal=True, gap=None):
            for p in groups[here]:
                link(p, p.title, p.title == current.title)


def footer(data_date: str) -> None:
    """How to read the page, attribution, source and the data date, at the foot of every page."""
    _html('<div class="gw-foot gw-bleed">'
          '<span>Words with a dotted underline explain themselves: hover or tap</span>'
          '<span>Data: <a href="https://github.com/nflverse" target="_blank">nflverse</a>, '
          '<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank">CC BY 4.0</a></span>'
          f'<span>{escape(data_date)}</span>'
          '<span>Projections and award probabilities are model estimates, not certainties</span>'
          f'<span><a href="{REPO_URL}" target="_blank">Source on GitHub</a></span></div>')


# --- words -----------------------------------------------------------------------------

def define(text: str, term: str | None = None, definition: str | None = None) -> str:
    """HTML for a term that explains itself on hover, focus or tap. Unknown terms stay plain.

    The definition appears in a line fixed to the foot of the screen, so a scrolling table
    can't clip it and it reads the same on a phone.
    """
    term = term or glossary.find(text)
    if definition is None:
        if term is None:
            return escape(text)
        definition = glossary.TERMS[term]
    return (f'<span class="gw-def" tabindex="0">{escape(text)}'
            f'<span class="gw-tip" role="tooltip">{escape(definition)}</span></span>')


def explain(text: str) -> str:
    """Escaped prose where [[words]] or [[words|term]] become definitions."""
    parts = re.split(r"\[\[(.+?)\]\]", text)
    out = []
    for i, part in enumerate(parts):
        words, _, term = part.partition("|") if i % 2 else (part, "", "")
        out.append(define(words, term or None) if i % 2 else escape(part))
    return "".join(out)


def page(title: str, lead: str, kicker: str = "") -> None:
    """The page's name, one plain sentence on what it answers, and what it shows right now.

    `lead` takes [[term]] definitions; `kicker` is trusted HTML.
    """
    st.title(title)
    _html(f'<div class="gw-lead">{explain(lead)}</div>' + f'<div class="gw-kicker">{kicker}</div>')


def note(text: str) -> None:
    """A caption under a pane. Takes [[term]] definitions, **bold** and [words](page) links."""
    body = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", explain(text))
    body = re.sub(r"\[([^\[\]]+)\]\((https://)?([\w./?=&;%-]+)\)",
                  lambda m: f'<a href="{m[2] or ""}{m[3]}" target="{"_blank" if m[2] else "_self"}">{m[1]}</a>', body)
    _html(f'<div class="gw-note">{body}</div>')


def graphic(source: str, **params) -> str:
    """The Studio address that draws this stat. `source` and its parameters are read by studio/sources.py;
    `t` picks a template. Pass it to section(graphic=...) or graphic_link()."""
    return link("studio", src=source, **params)


def ranks_note(pid: str, name: str) -> None:
    """The way from a player's page to everything they stand out in."""
    note(f"[Where {name} ranks]({link('ranks', player=pid)}): every stat checked for a top 10 place.")


def _make(url: str) -> str:
    return f'<a class="gw-make" href="{escape(url)}" target="_self">Make graphic</a>'


def graphic_link(url: str) -> None:
    """The "Make graphic" button where there is no pane header to hold it."""
    _html(f'<div class="gw-make-row">{_make(url)}</div>')


def section(title: str, note: str = "", term: str | None = None, graphic: str = "") -> None:
    """A pane's header: its name, and on the right what it holds or how to read it. `graphic` is a
    graphic() address, for the button that opens the Studio with this pane's data."""
    name = define(title, term) if term else define(title)
    if graphic:
        name = f"<span>{name}</span>{_make(graphic)}"  # two parts, so the button can drop below a long name on a phone
    _html(f'<div class="gw-section gw-bleed"><div class="t">{name}</div>'
          f'{f"<span class=n>{explain(note)}</span>" if note else ""}</div>')


@contextmanager
def controls(key: str = ""):
    """The page's inputs, as one command line above the data they change."""
    with st.container(key=f"cmd{key}"):
        yield


# Streamlit answers Back by running the page with the settings it is leaving. A reload reads the address
_BACK = """<script>
if (!window.gwBack) {
  window.gwBack = true;
  const host = window.parent, prefix = host === window ? "" : "/~/+";  // Community Cloud runs the app in a frame
  if (prefix) {  // its page keeps an address and a history of its own: keep one step for each change, and the right address
    host.history.replaceState(host.history.state, "", location.href.replace(prefix, ""));
    history.pushState = history.replaceState;
  }
  host.addEventListener("popstate", () => {
    if (!host.location.hash) location.replace(prefix + host.location.pathname + host.location.search);
  });
}
</script>"""


def arrive(page: str) -> None:
    """Called by app.py before a page runs: makes Back and Forward work, and marks a page just opened."""
    st.html(_BACK, unsafe_allow_javascript=True)
    if st.session_state.get("_page") != page:
        st.session_state.update(_page=page, _shown=None)


def keep_address(**shown) -> None:
    """Keep the page's settings in its address, so it can be shared, from the first change on. Writing them
    when a page opens would add a step to the browser's history, and Back would land on the same page."""
    shown = {k: str(v) for k, v in shown.items() if v}
    if st.session_state.get("_shown") not in (None, shown):
        st.query_params.from_dict(shown)
    st.session_state["_shown"] = shown


def go(**address) -> None:
    """Open another view of the same page, as a link to it would."""
    st.query_params.from_dict({k: str(v) for k, v in address.items() if v})
    st.session_state["_shown"] = None
    st.rerun()


def link(page: str, **params) -> str:
    """A same-tab link to a page with query params; the target page reads them."""
    return f"{page}?{urlencode({k: v for k, v in params.items() if v is not None})}"


# --- focal pieces ------------------------------------------------------------------------

def team_swatch(team: str, teams: pd.DataFrame) -> str:
    if team not in teams.index:
        return ""
    c = theme.identity_color(teams.at[team, "color"], teams.at[team, "color2"])
    return f'<i class="gw-sw" style="background:{c}"></i>'


def player_header(name: str, number, team: str, team_row: pd.Series | None, meta: str, href: str = "") -> None:
    """Name, a jersey-number badge in team colours, and one line of context. `href` is the team's page."""
    if team_row is not None:
        fill = team_row["color"]
        ink = theme.text_on(fill)
        # navy or black badges vanish on the black page; ring them in a visible team colour
        ring = (theme.identity_color(team_row["color"], team_row["color2"])
                if theme.contrast(fill, theme.BG) < 3 else fill)
        team_name = team_row["team_name"]
    else:
        fill, ink, ring, team_name = theme.SURFACE, theme.TEXT, theme.BORDER, team
    club = f'<a href="{escape(href)}" target="_self">{escape(team_name)}</a>' if href else escape(team_name)
    digits = "–" if pd.isna(number) else str(int(number))
    badge = (f'<div class="gw-badge" style="background:{fill};color:{ink};border:3px solid {ring}" '
             f'aria-label="Jersey number {digits}">{digits}</div>')
    _html(f'<div class="gw-header gw-bleed">{badge}<div><div class="gw-name" role="heading" aria-level="1">{escape(name)}</div>'
          f'<div class="gw-meta"><b>{club}</b> · {escape(meta)}</div></div></div>')


def picked(name: str, facts: str, href: str, action: str) -> None:
    """What a tapped dot is, under its chart. Named here rather than opened at once: a tap has no
    hover to say which dot it is."""
    _html(f'<div class="gw-lead" role="status"><b>{escape(name)}</b> · {escape(facts)} · '
          f'<a href="{escape(href)}" target="_self">{escape(action)}</a></div>')


def _ranked(sub: str) -> str:
    """Escaped, with a leading ordinal ("3rd of 29 QBs") bolded."""
    head, _, rest = escape(sub).partition(" ")
    if head[:1].isdigit() and head[-2:] in ("st", "nd", "rd", "th"):
        return f"<b>{head}</b> {rest}"
    return escape(sub) or "&nbsp;"


def hero(items: list[tuple[str, str, str]]) -> None:
    """(label, value, sub). The first is the page's headline figure, the rest support it. A number
    never breaks across lines; a name does, or it would run off a phone."""
    def kind(value):
        return ' class="words"' if " " in value and value[0].isalpha() else ""
    _html('<div class="gw-hero gw-bleed">' + "".join(
        f'<div><small>{define(label)}</small><strong{kind(value)}>{escape(value)}</strong><em>{_ranked(sub)}</em></div>'
        for label, value, sub in items) + "</div>")


def race(rows: list[tuple[str, str, float, str]]) -> None:
    """(name, detail, share 0-1, link) in order. Bars run on a 0-100% scale, so a lead looks
    as big as it is; the first row is the page's focal point."""
    out = []
    for i, (name, detail, share, href) in enumerate(rows):
        who = f'<a href="{escape(href)}" target="_self">{escape(name)}</a>' if href else escape(name)
        out.append(f'<div class="{"first" if i == 0 else ""}"><span class="who">{who} <i>{escape(detail)}</i></span>'
                   f'<span class="p">{share:.1%}</span><span class="b"><i style="width:{100 * share:.1f}%"></i></span></div>')
    _html(f'<div class="gw-race gw-bleed">{"".join(out)}</div>')


def stat_tiles(tiles: list[tuple[str, str, str]]) -> None:
    """(label, value, sub) figures in one ruled strip that wraps to two columns on a phone.

    A sub that starts with an ordinal ("3rd of 29 QBs") gets the ordinal bolded.
    """
    cells = "".join(
        f'<div class="gw-tile"><div class="gw-tile-label">{define(label)}</div>'
        f'<div class="gw-tile-value">{escape(value)}</div>'
        f'<div class="gw-tile-sub">{_ranked(sub)}</div></div>'
        for label, value, sub in tiles)
    _html(f'<div class="gw-tiles gw-bleed">{cells}</div>')


def sign_class(v: float, middle: float = 0) -> str:
    """Blue at or above the middle, orange below. The number itself is always printed."""
    return "" if pd.isna(v) else "pos" if v >= middle else "neg"


def peers(rows: list[tuple[str, str, float, float, pd.Series, bool]]) -> None:
    """(label, formatted value, value, percentile, every qualified peer's value, higher is better).

    One tick per peer, so the whole field shows and not just a rank; the block is this
    player. Lower-is-better stats are flipped, so right is always better.
    """
    out = []
    for label, text, value, pct, ref, up in rows:
        ref = ref.dropna()
        marks = ""
        if len(ref) and not pd.isna(value):
            lo, hi = min(ref.min(), value), max(ref.max(), value)

            def at(x, lo=lo, hi=hi, up=up):
                f = (x - lo) / ((hi - lo) or 1) * 100
                return f if up else 100 - f
            color = theme.POS if pct >= 50 else theme.NEG
            marks = ("".join(f'<i class="tk" style="left:{at(x):.1f}%"></i>' for x in ref)
                     + f'<i class="me" style="left:{at(value):.1f}%;background:{color}"></i>')
        num = "–" if pd.isna(pct) else str(int(round(pct)))
        out.append(f'<div class="gw-bar"><span class="gw-bar-label">{define(label)}</span>'
                   f'<span class="gw-bar-value">{escape(text)}</span><span class="gw-trk">{marks}</span>'
                   f'<span class="gw-bar-pct {sign_class(pct, 50)}" title="percentile">{num}</span></div>')
    _html(f'<div class="gw-peers gw-bleed">{"".join(out)}</div>')


def range_strip(rows: list[tuple[str, str, str, float, float, float, float]], fmt: str, first: str = "Player") -> None:
    """(name HTML, detail, link, so far, projected finish, low, high), drawn on one scale that includes zero.

    The bar is what is already banked, the box is the 80% range and the block is the projected
    finish. Every value is printed beside its marks.
    """
    lo, hi = min(0, *(min(r[3], r[5]) for r in rows)), max(0, *(max(r[3], r[6]) for r in rows))
    size = (hi - lo) or 1
    step = 10 ** np.floor(np.log10(size / 2))
    step *= next(m for m in (1, 2, 5, 10) if size / (step * m) <= 6)

    def at(v):
        return (v - lo) / size * 100
    ticks = [k * step for k in range(int(np.ceil(lo / step)), int(np.floor(hi / step)) + 1)]
    grid = "".join(f'<i class="g{" zero" if v == 0 else ""}" style="left:{at(v):.2f}%"></i>' for v in ticks)
    axis = "".join(f'<span class="t{" end" if at(v) > 95 else ""}" style="left:{at(v):.2f}%">{v:{",.0f" if step >= 1 else ".1f"}}</span>' for v in ticks)
    out = [f'<div class="hd"><span class="who">{escape(first)}</span><span class="trk">{axis}</span><span class="v">So far</span>'
           f'<span class="f">Projected</span><span class="r">{define("80% range")}</span></div>']
    for name, detail, href, now, finish, a, b in rows:
        z, w = sorted((at(0), at(now)))
        out.append(
            f'<div><span class="who"><a href="{escape(href)}" target="_self">{name}</a> <em>{escape(detail)}</em></span>'
            f'<span class="trk" aria-hidden="true">{grid}<i class="sofar" style="left:{z:.2f}%;width:{w - z:.2f}%"></i>'
            f'<i class="box" style="left:{at(a):.2f}%;width:{at(b) - at(a):.2f}%"></i>'
            f'<i class="fin" style="left:{at(finish):.2f}%"></i></span>'
            f'<span class="v"><small>so far </small>{now:{fmt}}</span><span class="f">{finish:{fmt}}</span>'
            f'<span class="r"><small>range </small>{span(a, b, fmt)}</span></div>')
    _html(f'<div class="gw-ranges gw-bleed">{"".join(out)}</div>')


def steps(items: list[tuple[str, str]]) -> None:
    """(name, one or two sentences): a process in order, numbered, in one ruled strip."""
    _html('<ol class="gw-steps gw-bleed">' + "".join(
        f"<li><b>{i} {escape(name)}</b><span>{explain(text)}</span></li>"
        for i, (name, text) in enumerate(items, start=1)) + "</ol>")


def percentile_legend() -> None:
    labels = ["under 10", "10–29", "30–69", "70–89", "90 and up"]
    items = "".join(f'<span><i class="pct" style="background:{theme.tint(fill)}"></i>{lab}</span>'
                    for (_, fill), lab in zip(theme.PCT_SCALE, labels))
    _html(f'<div class="gw-legend"><span>{define("Percentile")}</span>{items}</div>')


def allows_missed_games(proj: pd.DataFrame) -> bool:
    """Whether published projections allow for missed games. Those before proj-ridge-v3 assume none,
    and lack the column (or have it empty, if an older version was rolled back to)."""
    return "EXPECTED_GAMES" in proj and bool(proj["EXPECTED_GAMES"].notna().all())


def coverage_note() -> str:
    """What projected totals assume about missed games, with measured coverage."""
    totals_bt = latest_snapshot("PROJECTION_BACKTEST_TOTALS")
    coverage = ""
    if not totals_bt.empty:
        lo_cov, hi_cov = totals_bt["COVERAGE_80"].min(), totals_bt["COVERAGE_80"].max()
        sides = ", some under the 80% they aim for and some over" if lo_cov < 0.8 < hi_cov else ", against an aim of 80%"
        coverage = (f" In past seasons the 80% ranges contained the real season total {lo_cov:.0%}–{hi_cov:.0%} of the time, "
                    f"depending on the position and stat{sides}.")
    if allows_missed_games(latest_snapshot("PLAYER_PROJECTIONS")):
        return ("Season totals = stats to date + projected per-game rate × the number of remaining games the player is "
                "expected to play, so **they allow for missed games**." + coverage)
    return ("Season totals = stats to date + projected per-game rate × the team's remaining "
            "regular-season games, so **they assume the player misses no games**. A player who does miss some "
            "tends to finish below the projection." + coverage)


TD_FLOOR_NOTE = ("Touchdowns already scored can't be lost, so a touchdown range is shown from the total so far even where the "
                 "model's own low end is under it. Yards and EPA can fall as well as rise.")


def season_range(row: pd.Series, key: str) -> tuple[float, float]:
    """The published 80% range for a season total (key: YARDS, TDS, EPA), as pages show it (see TD_FLOOR_NOTE)."""
    lo, hi = row[f"PROJ_{key}_TOTAL_LO"], row[f"PROJ_{key}_TOTAL_HI"]
    return (max(lo, row[f"TOTAL_{key}"]) if key == "TDS" else lo), hi


def full_names(d: pd.DataFrame, season: int) -> pd.DataFrame:
    """Rows keyed on PLAYER_ID with the names and teams the Explorer shows: the full name, every team
    of a player who moved in TEAM, and the one played most for in MAIN_TEAM."""
    s = season_table()
    who = s[s["season"] == season].set_index("player_id")
    return d.assign(PLAYER_NAME=d["PLAYER_ID"].map(who["player_name"]).fillna(d["PLAYER_NAME"]),
                    TEAM=d["PLAYER_ID"].map(who["teams_then"]).fillna(d["TEAM"]),
                    MAIN_TEAM=d["PLAYER_ID"].map(who["team"]).fillna(d["TEAM"]))


def range_coverage(group: str) -> dict[str, float]:
    """How often past 80% season-total ranges held for a projection group, by target."""
    bt = latest_snapshot("PROJECTION_BACKTEST_TOTALS")
    if bt.empty:
        return {}
    return bt[bt["POSITION_GROUP"] == group].set_index("TARGET")["COVERAGE_80"].dropna().to_dict()


def span(lo, hi, fmt: str) -> str:
    """A range as "a–b", or "a to b" when a minus sign would sit next to the dash."""
    a, b = format(lo, fmt), format(hi, fmt)
    return f"{a} to {b}" if lo < 0 or hi < 0 else f"{a}–{b}"


@dataclass(frozen=True)
class Col:
    """One column. `kind` is how the cell is drawn:

    ""       the formatted value
    "sign"   the value with its sign, blue above zero and orange below
    "div"    a bar from zero, blue right and orange left; pair it with a number column. With a
             label, zero is the middle of the cell and the label is centred over it
    "bar"    a plain bar from zero for a value that can't be negative
    "dim"    secondary: grey
    "pair"   two texts for what helps and what hurts: side by side, stacked on a phone. The
             value is a (help, hurt) tuple and the label is "help|hurt"
    `phone` keeps the column on a phone; without any, the first four stay. The rest are one
    tap away. `term` names a glossary entry when the label alone doesn't find one.
    `define` lets a text cell explain itself, as a header does. `full` is the value that fills
    a "bar" (1 for a 0-100% scale) or either side of a "div", so two tables can share a scale;
    without it the longest bar does.
    """
    key: str
    label: str
    fmt: str | Callable = ""
    left: bool = False
    kind: str = ""
    phone: bool = False
    term: str | None = None
    define: bool = False
    full: float | None = None
    href: str | None = None  # the df column holding this cell's link


PHONE_COLUMNS = 4


def _fmt(v, fmt) -> str:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "–"
    if callable(fmt):
        return fmt(v)
    text = format(v, fmt) if fmt else str(v)
    # a value that rounds to zero has no sign to show
    return text.lstrip("-") if text.startswith("-") and not text.strip("-0.,%") else text


def _bar_cell(v: float, lo: float, hi: float) -> str:
    lo, hi = min(lo, 0), max(hi, 0)
    z, w = -lo / ((hi - lo) or 1) * 100, abs(v) / ((hi - lo) or 1) * 100
    color = theme.POS if v >= 0 else theme.NEG
    return (f'<span class="gw-div" style="--z:{z:.1f}%"><i style="left:{z if v >= 0 else z - w:.1f}%;width:{w:.1f}%;'
            f'background:{color}"></i></span>')


def table(df: pd.DataFrame, cols: list[Col], *, pct: pd.DataFrame | None = None,
          links: pd.Series | None = None, swatches: pd.Series | None = None,
          highlight: pd.Series | None = None, rank: str | pd.Series | None = None, bold: pd.DataFrame | None = None,
          phone_rows: int | None = None) -> None:
    """A dense HTML table, sorted by the caller.

    - on a phone it shows a few columns first and the rest on a tap; the first column sticks
      while the full table scrolls sideways
    - headers with a glossary entry define themselves
    - `links` (same index) turns the first column into links, e.g. to a player page
    - `pct` (same index, columns named by Col.key) tints a cell by its percentile and
      prints the percentile beside the value
    - `swatches` (same index) holds pre-rendered team swatches for the first column
    - `phone_rows` is how many rows a phone shows before the tap
    - `rank` numbers the rows by the column it names, and rows that print the same value share a
      place; a Series (same index) gives the numbers instead
    - `highlight` (same index) reverses a row; `bold` marks single cells
    """
    ranks = rank
    if isinstance(rank, str):
        fmt = next(c.fmt for c in cols if c.key == rank and c.kind not in ("div", "bar"))
        shown = [_fmt(v, fmt) for v in df[rank]]
        ranks = pd.Series([shown.index(s) + 1 for s in shown], index=df.index)
    chosen = [i for i, c in enumerate(cols) if c.phone] or list(range(PHONE_COLUMNS))
    hidden = {i for i in range(1, len(cols)) if i not in chosen}
    if len(hidden) == 1:  # a button to reveal one column costs more than the column
        hidden = set()

    def cls(i, c, *extra):
        names = ["l" if c.left else "", "stick" if i == 0 else "", "wide" if i in hidden else "",
                 "bar" if c.kind in ("div", "bar") else "", "mid" if c.kind == "div" and c.label else "",
                 "dim" if c.kind == "dim" else "", *extra]
        return " ".join(n for n in names if n)

    def pair(a, b):
        return f'<span class="gw-pair"><span>{a}</span><span>{b}</span></span>'
    head = ('<th class="rk">#</th>' if ranks is not None else "") + "".join(
        f'<th class="{cls(i, c)}">{pair(*map(escape, c.label.split("|"))) if c.kind == "pair" else define(c.label, c.term)}</th>' for i, c in enumerate(cols))

    def limits(c):
        lo, hi = df[c.key].min(), df[c.key].max()
        if c.kind == "div" and c.full:
            return -c.full, c.full
        if c.kind == "div" and c.label:
            return -max(abs(lo), abs(hi)), max(abs(lo), abs(hi))
        return lo, c.full or hi
    limits = {i: limits(c) for i, c in enumerate(cols) if c.kind in ("div", "bar")}
    rows = []
    for n, (idx, r) in enumerate(df.iterrows(), start=1):
        cells = [f'<td class="rk">{ranks[idx]}</td>'] if ranks is not None else []
        for i, c in enumerate(cols):
            v = r[c.key]
            style, extra, names = "", "", []
            if c.kind in ("div", "bar"):
                text = "" if pd.isna(v) else _bar_cell(v, *limits[i])
                if c.kind == "bar":
                    text = text.replace(theme.POS, "#9A9A9A")
            elif c.kind == "pair":
                text = pair(f"+ {escape(v[0])}", f"− {escape(v[1])}")
            else:
                text = (define if c.define else escape)(_fmt(v, c.fmt))
                # a value that prints as zero is neither above nor below
                if c.kind == "sign" and not pd.isna(v) and _fmt(v, c.fmt).strip("+-0.,%"):
                    names.append(sign_class(v))
            if i == 0:
                if links is not None and pd.notna(links.get(idx)):
                    text = f'<a href="{escape(links[idx])}" target="_self">{text}</a>'
                if swatches is not None:
                    text = swatches.get(idx, "") + text
            elif c.href and isinstance(r[c.href], str):
                text = f'<a href="{escape(r[c.href])}" target="_self">{text}</a>'
            if pct is not None and c.key in pct.columns and pd.notna(pct.at[idx, c.key]):
                p = pct.at[idx, c.key]
                names.append("tinted")
                style = f' style="background:{theme.tint(theme.pct_fill(p))}"'
                extra = f'<span class="p">{int(round(p))}</span>'  # the cell's tint carries the side
            elif pct is not None and c.key in pct.columns and pct[c.key].notna().any():
                names.append("tinted")  # no percentile here: only keeps the value in line with the rest
                extra = '<span class="p"></span>'
            if bold is not None and c.key in bold.columns and bool(bold.at[idx, c.key]):
                text = f"<b>{text}</b>"
            cells.append(f'<td class="{cls(i, c, *names)}"{style}>{text}{extra}</td>')
        marks = " ".join(m for m in ["hl" if highlight is not None and bool(highlight.get(idx, False)) else "",
                                     "late" if phone_rows and n > phone_rows else ""] if m)
        rows.append(f"<tr{f' class={chr(34)}{marks}{chr(34)}' if marks else ''}>{''.join(cells)}</tr>")
    extra_rows = max(len(df) - phone_rows, 0) if phone_rows else 0
    what = " and ".join([f"{len(hidden)} columns"] * bool(hidden) + [f"{extra_rows} rows"] * bool(extra_rows))
    fewer = " and ".join(["columns"] * bool(hidden) + ["rows"] * bool(extra_rows))
    slide = '<div class="gw-slide">slide the table sideways to see every column</div>' if hidden else ""
    more = (f'<details class="gw-more"><summary><span class="more">+ {what}</span><span class="less">− fewer {fewer}</span>'
            f"</summary></details>" if what else "")
    _html(f'<div class="gw-table-wrap gw-bleed">{slide}<div class="gw-scroll"><table class="gw-table"><thead><tr>{head}</tr></thead>'
          f'<tbody>{"".join(rows)}</tbody></table></div>{more}</div>')
