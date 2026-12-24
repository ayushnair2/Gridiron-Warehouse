"""Reusable page pieces. Each renders HTML styled by theme.CSS; names are escaped."""

from html import escape

import pandas as pd
import streamlit as st

import theme
from warehouse import latest_snapshot


def _html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def apply_theme() -> None:
    _html(theme.CSS)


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
          f'<div class="gw-meta"><b>{escape(team_name)}</b> · {meta}</div></div></div>')


def stat_tiles(tiles: list[tuple[str, str, str]], wide: bool = False) -> None:
    """(label, value, sub) tiles in a grid that wraps to two columns on a phone."""
    cells = "".join(
        f'<div class="gw-tile"><div class="gw-tile-label">{escape(label)}</div>'
        f'<div class="gw-tile-value">{escape(value)}</div>'
        f'<div class="gw-tile-sub">{escape(sub) if sub else "&nbsp;"}</div></div>'
        for label, value, sub in tiles)
    _html(f'<div class="gw-tiles{" wide" if wide else ""}">{cells}</div>')


def percentile_bars(rows: list[tuple[str, str, float]]) -> None:
    """(label, formatted value, percentile) rows. The percentile number is always shown."""
    out = []
    for label, value, pct in rows:
        if pd.isna(pct):
            bar, chip = "", '<div class="gw-bar-pct" style="background:none;color:inherit">–</div>'
        else:
            p = int(round(pct))
            fill = theme.pct_fill(pct)
            bar = f'<div class="gw-bar-fill" style="width:{max(pct, 2):.0f}%;background:{fill}"></div>'
            chip = (f'<div class="gw-bar-pct" style="background:{fill}" '
                    f'title="{theme.ordinal(p)} percentile">{p}</div>')
        out.append(f'<div class="gw-bar"><div class="gw-bar-label">{escape(label)}</div>'
                   f'<div class="gw-bar-track">{bar}<div class="gw-bar-mid"></div></div>'
                   f'<div class="gw-bar-value">{escape(value)}</div>{chip}</div>')
    _html(f'<div class="gw-bars">{"".join(out)}</div>')


def percentile_legend() -> None:
    labels = ["below 10th", "10th–29th", "30th–69th", "70th–89th", "90th+"]
    items = "".join(f'<span><i style="background:{fill}"></i>{lab}</span>'
                    for (_, fill), lab in zip(theme.PCT_SCALE, labels))
    _html(f'<div class="gw-legend">{items}<span>· higher is always better '
          f'(INT % and sack % are flipped)</span></div>')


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


def shade_percentiles(df: pd.DataFrame, pct_of: dict, formats: dict[str, str]):
    """Style a leaderboard: metric cells shaded by percentile and shown as "value · pct".

    `pct_of[col]` maps a value to its percentile against the comparison group, which
    depends only on the value, so one formatter per column covers every row. Cells
    keep their numeric value underneath, so column sorting stays numeric.
    """
    def cell_style(col):
        if col.name not in pct_of:
            return [""] * len(col)
        out = []
        for v in col:
            p = pct_of[col.name](v)
            out.append(f"background-color:{theme.pct_fill(p)};color:{theme.PCT_TEXT}"
                       if pd.notna(p) else "")
        return out

    def text(fmt, fn=None):
        def f(v):
            if pd.isna(v):
                return "–"
            p = fn(v) if fn else None
            return format(v, fmt) + ("" if p is None or pd.isna(p) else f" · {int(round(p))}")
        return f

    return df.style.apply(cell_style, axis=0).format(
        {col: text(fmt, pct_of.get(col)) for col, fmt in formats.items()})
