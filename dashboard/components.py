"""Reusable page pieces. Each renders HTML styled by theme.CSS; every string is escaped."""

from dataclasses import dataclass
from html import escape
from typing import Callable
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

import theme
from warehouse import latest_snapshot


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def apply_theme() -> None:
    _html(theme.CSS)


REPO_URL = "https://github.com/ayushnair2/Gridiron-Warehouse"


def footer(data_date: str) -> None:
    """Attribution, source and the data date, at the foot of every page."""
    _html('<div class="gw-footer">'
          '<span>Data: <a href="https://github.com/nflverse" target="_blank">nflverse</a>, '
          '<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank">CC BY 4.0</a></span>'
          f'<span>{escape(data_date)}</span>'
          '<span>Projections and award probabilities are model estimates, not certainties</span>'
          f'<span><a href="{REPO_URL}" target="_blank">Source on GitHub</a></span></div>')


def page_header(title: str, kicker: str = "") -> None:
    """Page title and one line saying what the page shows right now (kicker is trusted HTML)."""
    st.title(title)
    if kicker:
        _html(f'<div class="gw-kicker">{kicker}</div>')


def section(title: str, note: str = "") -> None:
    _html(f'<div class="gw-section"><div class="t">{escape(title)}</div>'
          f'{f"<span>{escape(note)}</span>" if note else ""}</div>')


def link(page: str, **params) -> str:
    """A same-tab link to a page with query params; the target page reads them."""
    return f"{page}?{urlencode({k: v for k, v in params.items() if v is not None})}"


def team_swatch(team: str, teams: pd.DataFrame) -> str:
    if team not in teams.index:
        return ""
    c = theme.identity_color(teams.at[team, "color"], teams.at[team, "color2"])
    return f'<i class="gw-sw" style="background:{c}"></i>'


def player_header(name: str, number, team: str, team_row: pd.Series | None, meta: str) -> None:
    """Name, a jersey-number badge in team colours, and one line of context."""
    if team_row is not None:
        fill = team_row["color"]
        ink = theme.text_on(fill)
        # navy or black badges vanish on the dark page; ring them in a visible team colour
        ring = (theme.identity_color(team_row["color"], team_row["color2"])
                if theme.contrast(fill, theme.BG) < 3 else fill)
        team_name = team_row["team_name"]
    else:
        fill, ink, ring, team_name = theme.SURFACE, theme.TEXT, theme.BORDER, team
    digits = "–" if pd.isna(number) else str(int(number))
    badge = (f'<div class="gw-badge" style="background:{fill};color:{ink};border:3px solid {ring}" '
             f'aria-label="Jersey number {digits}">{digits}</div>')
    _html(f'<div class="gw-header">{badge}<div><div class="gw-name">{escape(name)}</div>'
          f'<div class="gw-meta"><b>{escape(team_name)}</b> · {escape(meta)}</div></div></div>')


def stat_tiles(tiles: list[tuple[str, str, str]]) -> None:
    """(label, value, sub) tiles in one ruled strip that wraps to two columns on a phone.

    A sub that starts with an ordinal ("3rd of 29 QBs") gets the ordinal bolded.
    """
    def sub_html(sub: str) -> str:
        if not sub:
            return "&nbsp;"
        head, _, rest = escape(sub).partition(" ")
        if head[:1].isdigit() and head[-2:] in ("st", "nd", "rd", "th"):
            return f"<b>{head}</b> {rest}"
        return escape(sub)
    cells = "".join(
        f'<div class="gw-tile"><div class="gw-tile-label">{escape(label)}</div>'
        f'<div class="gw-tile-value">{escape(value)}</div>'
        f'<div class="gw-tile-sub">{sub_html(sub)}</div></div>'
        for label, value, sub in tiles)
    _html(f'<div class="gw-tiles">{cells}</div>')


def percentile_bars(rows: list[tuple[str, str, float]]) -> None:
    """(label, formatted value, percentile) rows. The percentile number is always shown."""
    out = []
    for label, value, pct in rows:
        if pd.isna(pct):
            bar, num = "", "–"
        else:
            bar = (f'<div class="gw-bar-fill" style="width:{max(pct, 2):.0f}%;'
                   f'background:{theme.pct_fill(pct)}"></div>')
            num = str(int(round(pct)))
        out.append(f'<div class="gw-bar"><div class="gw-bar-label">{escape(label)}</div>'
                   f'<div class="gw-bar-value">{escape(value)}</div>'
                   f'<div class="gw-bar-track">{bar}<div class="gw-bar-mid"></div></div>'
                   f'<div class="gw-bar-pct" title="percentile">{num}</div></div>')
    _html(f'<div class="gw-bars">{"".join(out)}</div>')


def percentile_legend() -> None:
    labels = ["<10", "10–29", "30–69", "70–89", "90+"]
    items = "".join(f'<span><i style="background:{fill}"></i>{lab}</span>'
                    for (_, fill), lab in zip(theme.PCT_SCALE, labels))
    _html(f'<div class="gw-legend"><span>Percentile</span>{items}</div>')


def coverage_note() -> str:
    """The every-game assumption beside projected totals, with measured coverage."""
    totals_bt = latest_snapshot("PROJECTION_BACKTEST_TOTALS")
    coverage = ""
    if not totals_bt.empty:
        lo_cov, hi_cov = totals_bt["COVERAGE_80"].min(), totals_bt["COVERAGE_80"].max()
        coverage = (f" Because players do miss games, these 80% ranges contained the actual "
                    f"season total only {lo_cov:.0%}–{hi_cov:.0%} of the time in past seasons.")
    return ("Season totals = stats to date + projected per-game rate × the team's remaining "
            "regular-season games, so **they assume the player misses no games**." + coverage)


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
    key: str
    label: str
    fmt: str | Callable = ""
    left: bool = False


def _fmt(v, fmt) -> str:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "–"
    if callable(fmt):
        return fmt(v)
    return format(v, fmt) if fmt else str(v)


def table(df: pd.DataFrame, cols: list[Col], *, pct: pd.DataFrame | None = None,
          links: pd.Series | None = None, swatches: pd.Series | None = None,
          highlight: pd.Series | None = None, rank: bool = False,
          max_height: int | None = None, bold: pd.DataFrame | None = None) -> None:
    """A dense HTML table, sorted by the caller.

    - the first column sticks while the table scrolls sideways on a phone
    - `links` (same index) turns the first column into links, e.g. to a player page
    - `pct` (same index, columns named by Col.key) tints a cell by its percentile and
      prints the percentile beside the value
    - `swatches` (same index) holds pre-rendered team swatches for the first column
    - `bold` (same index, columns named by Col.key) marks cells to emphasise
    """
    head = ('<th class="rk">#</th>' if rank else "") + "".join(
        f'<th class="{"l " if c.left else ""}{"stick" if i == 0 else ""}">{escape(c.label)}</th>'
        for i, c in enumerate(cols))
    rows = []
    for n, (idx, r) in enumerate(df.iterrows(), start=1):
        cells = [f'<td class="rk">{n}</td>'] if rank else []
        for i, c in enumerate(cols):
            text = escape(_fmt(r[c.key], c.fmt))
            style, extra = "", ""
            if i == 0:
                if links is not None and pd.notna(links.get(idx)):
                    text = f'<a href="{escape(links[idx])}" target="_self">{text}</a>'
                if swatches is not None:
                    text = swatches.get(idx, "") + text
            if pct is not None and c.key in pct.columns and pd.notna(pct.at[idx, c.key]):
                p = pct.at[idx, c.key]
                style = f' style="background:{theme.tint(theme.pct_fill(p))}"'
                extra = f'<span class="p">{int(round(p))}</span>'
            if bold is not None and c.key in bold.columns and bool(bold.at[idx, c.key]):
                text = f"<b>{text}</b>"
            cls = " ".join(x for x in ["l" if c.left else "", "stick" if i == 0 else ""] if x)
            cells.append(f'<td class="{cls}"{style}>{text}{extra}</td>')
        hl = ' class="hl"' if highlight is not None and bool(highlight.get(idx, False)) else ""
        rows.append(f"<tr{hl}>{''.join(cells)}</tr>")
    height = f' style="max-height:{max_height}px"' if max_height else ""
    _html(f'<div class="gw-table-wrap"{height}><table class="gw-table"><thead><tr>{head}</tr></thead>'
          f'<tbody>{"".join(rows)}</tbody></table></div>')
