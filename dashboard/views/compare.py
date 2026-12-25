"""Compare 2-4 player-seasons at one position: side by side, percentiles, and EPA trend.

The URL carries ?pos=QB&p=<player_id>:<season>,..., so a comparison can be shared.
"""

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
from components import Col
from warehouse import game_log, season_table

MAX = 4
ROLLING = 4
COUNTS = {
    "QB": [("passing_yards", "Pass yards", ",.0f"), ("passing_tds", "Pass TD", ".0f"),
           ("interceptions", "INT", ".0f"), ("rushing_yards", "Rush yards", ",.0f")],
    "RB": [("rushing_yards", "Rush yards", ",.0f"), ("rushing_tds", "Rush TD", ".0f"),
           ("receptions", "Receptions", ".0f"), ("receiving_yards", "Rec yards", ",.0f")],
    "WR": [("receptions", "Receptions", ".0f"), ("receiving_yards", "Rec yards", ",.0f"),
           ("receiving_tds", "Rec TD", ".0f"), ("targets", "Targets", ".0f")],
}
COUNTS["TE"] = COUNTS["WR"]
# counting stats where fewer is better
FEWER = {"interceptions"}

ui.page("Compare", "Two to four player-seasons at one position, side by side: who was better, and at what. "
        "Any seasons since 1999 can meet, and the same player can meet a younger self.")
seasons = season_table()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
keyed = seasons[seasons["group"].notna()].copy()
keyed["key"] = keyed["player_id"] + ":" + keyed["season"].astype(str)
keyed = keyed.set_index("key", drop=False)

requested = [k for k in (st.query_params.get("p") or "").split(",") if k]
known = [k for k in requested if k in keyed.index]
pos_param = st.query_params.get("pos")
default_pos = pos_param if pos_param in metrics.GROUPS else (keyed.at[known[0], "group"] if known else "QB")
with ui.controls():
    pos_box, sel_box = st.columns([1, 3])
with pos_box:
    pos = st.segmented_control("Position", metrics.GROUPS, default=default_pos, key="cmp_pos") or default_pos

pool = keyed[keyed["group"] == pos].sort_values(["season", "plays"], ascending=[False, False])
label = pool["player_name"] + " · " + pool["last_team"] + " " + pool["season"].astype(str)
dup = label.duplicated(keep=False)
label[dup] = label[dup] + " · " + pool.loc[dup, "player_id"]
labels = label.to_dict()

valid = [k for k in known if k in pool.index][:MAX]
if len(valid) < len(requested):
    st.warning(f"Some players in the link aren't {metrics.GROUP_NAMES[pos]} with games that season, "
               "so they were left out. A comparison stays within one position.")
with sel_box:
    sel = st.multiselect("Player-seasons", pool.index.tolist(), default=valid, max_selections=MAX,
                         format_func=labels.get, key=f"cmp_sel_{pos}",
                         placeholder="Add 2 to 4: type a name, then pick the season")
st.query_params.update({"pos": pos, "p": ",".join(sel)})
if len(sel) < 2:
    st.info(f"Pick 2 to {MAX} {metrics.GROUP_NAMES[pos]} to compare. The same player in two seasons works too.")
    st.stop()

rows = pool.loc[sel]
names = {k: labels[k].split(" · ")[0] + f" {rows.at[k, 'season']}" for k in sel}
if len(set(names.values())) < len(names):
    names = {k: labels[k] for k in sel}
colors = dict(zip(sel, charts.SERIES))
refs = {k: metrics.comparison_group(seasons, rows.at[k, "season"], pos) for k in sel}

keys = metrics.POSITION_METRICS[pos]


def side_by_side():
    """Each stat as a row, the best of it marked: with an arrow, not only by weight."""
    ui.section("Side by side", "▸ = best in the row")
    spec = ([("games", "Games", ".0f", True)] + [(c, lab, f, c not in FEWER) for c, lab, f in COUNTS[pos]]
            + [(k, metrics.METRICS[k].label, metrics.METRICS[k].fmt, metrics.METRICS[k].higher_is_better) for k in keys])
    # the season and team are rows of their own, so a phone fits four short headings
    cells = {"Season": rows["season"].astype(str).to_dict(), "Team": rows["teams"].to_dict()}
    best = pd.DataFrame(False, index=["Season", "Team", *(lab for _, lab, _, _ in spec)], columns=sel)
    for col, lab, fmt, up in spec:
        vals = rows[col]
        if vals.nunique() > 1:  # a row where everyone is level has no best
            best.loc[lab] = (vals == (vals.max() if up else vals.min())).reindex(sel).to_numpy()
        cells[lab] = {k: "–" if pd.isna(vals[k]) else ("▸" if best.at[lab, k] else "") + format(vals[k], fmt)
                      for k in sel}
    table = pd.DataFrame.from_dict(cells, orient="index", columns=sel)
    table.insert(0, "stat", table.index)
    short = rows["player_name"].str.split(n=1).str[-1]
    # two people who share a last name need their first; one person twice is told apart by the season row
    people = rows.groupby(short)["player_id"].transform("nunique")
    short = short.where(people == 1, rows["player_name"])
    ui.table(table, [Col("stat", "", left=True)] + [Col(k, short[k], phone=True) for k in sel], bold=best)
    lower = [lab for _, lab, _, up in spec if not up]
    ui.note((f"For {' and '.join([', '.join(lower[:-1]), lower[-1]] if len(lower) > 1 else lower)}, lower is better. "
             if lower else "") + "Rates are season totals over season totals; counting stats depend on games played.")


def against_peers(k: str):
    r, ref = rows.loc[k], refs[k]
    ui.section(names[k], f"among the {len(ref)} [[qualified]] {metrics.GROUP_NAMES[pos]} of {r['season']}")
    pcts = metrics.percentiles(rows.loc[[k]], ref, keys).iloc[0]
    ui.peers([(metrics.METRICS[m].label, metrics.METRICS[m].fmt_value(r[m]), r[m], pcts[m], ref[m],
               metrics.METRICS[m].higher_is_better) for m in keys])
    if not r["qualified"]:
        ui.note(f"**Below the qualifier** in {r['season']} ({metrics.qualifier_text(pos)}), so this compares "
                "against a group the player isn't in.")


READING = ("**One tick = one player that season, block = the player named**, blue at or above the middle, orange below. "
           "Right is always better, so stats where lower is better are flipped. The number is the [[percentile]].")
if len(sel) == 2:  # two columns of figures would sit far apart across the page
    left, right = st.columns([44, 56])
    with left:
        side_by_side()
    with right:
        for k in sel:
            against_peers(k)
        ui.note(READING)
else:
    side_by_side()
    per_row = 3 if len(sel) == 3 else 2
    for i in range(0, len(sel), per_row):
        for k, box in zip(sel[i:i + per_row], st.columns(per_row)):
            with box:
                against_peers(k)
    ui.note(READING)

ui.section("EPA trend", f"average [[EPA]] of the last {ROLLING} games, regular season")
frames = []
for k in sel:
    g = game_log(rows.at[k, "player_id"], int(rows.at[k, "season"]))
    if not g.empty:
        g = g[g["season_type"] == "REG"].reset_index(drop=True)
    if g.empty:
        continue
    g["game_no"] = range(1, len(g) + 1)
    g["rolling"] = g["epa"].rolling(ROLLING, min_periods=1).mean()
    g["series"] = names[k]
    g["opp"] = g["venue"] + " " + g["opponent"]
    frames.append(g[["game_no", "week", "opp", "epa", "rolling", "series"]])
if not frames:
    ui.note("No regular-season games found for these player-seasons.")
else:
    d = pd.concat(frames)
    order = [names[k] for k in sel]
    tip = [alt.Tooltip("series:N", title="Player"), alt.Tooltip("week:Q", title="Week"),
           alt.Tooltip("opp:N", title="Opponent"), alt.Tooltip("epa:Q", title="Game EPA", format=".1f"),
           alt.Tooltip("rolling:Q", title=f"{ROLLING}-game avg", format=".1f")]
    st.altair_chart(charts.trend(d, "game_no", "rolling", "series", order, "Game number", "EPA per game",
                                 tip), theme=None, width="stretch")
    st.markdown(charts.legend_html([(colors[k], escape(names[k])) for k in sel]), unsafe_allow_html=True)
