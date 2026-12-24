"""Compare 2-4 player-seasons at one position: side by side, percentiles, and EPA trend.

The URL carries ?pos=QB&p=<player_id>:<season>,..., so a comparison can be shared.
"""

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

st.title("Compare")
kicker = st.empty()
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
sel = st.multiselect("Player-seasons", pool.index.tolist(), default=valid, max_selections=MAX,
                     format_func=labels.get, key=f"cmp_sel_{pos}",
                     placeholder="Add 2 to 4: type a name, then pick the season")
st.query_params.update({"pos": pos, "p": ",".join(sel)})
kicker.markdown(f'<div class="gw-kicker"><b>{metrics.GROUP_NAMES[pos]}</b> · any seasons · percentiles '
                f'compare each player with the qualified {metrics.GROUP_NAMES[pos]} of their own season</div>',
                unsafe_allow_html=True)
if len(sel) < 2:
    st.info(f"Pick 2 to {MAX} {metrics.GROUP_NAMES[pos]} to compare. The same player in two seasons works too.")
    st.stop()

rows = pool.loc[sel]
names = {k: labels[k].split(" · ")[0] + f" {rows.at[k, 'season']}" for k in sel}
if len(set(names.values())) < len(names):
    names = {k: labels[k] for k in sel}
colors = dict(zip(sel, charts.SERIES))
refs = {k: metrics.comparison_group(seasons, rows.at[k, "season"], pos) for k in sel}

ui.section("Side by side", "bold = best in the row · small number = percentile in that player's season")
keys = metrics.POSITION_METRICS[pos]
spec = ([("games", "Games", ".0f", True)] + [(c, lab, f, c not in FEWER) for c, lab, f in COUNTS[pos]]
        + [(k, metrics.METRICS[k].label, metrics.METRICS[k].fmt, metrics.METRICS[k].higher_is_better) for k in keys])
cells = pd.DataFrame(index=[lab for _, lab, _, _ in spec], columns=sel, dtype=object)
pct = pd.DataFrame(index=cells.index, columns=sel, dtype=float)
best = pd.DataFrame(False, index=cells.index, columns=sel)
for col, lab, fmt, up in spec:
    vals = rows[col]
    for k in sel:
        cells.at[lab, k] = "–" if pd.isna(vals[k]) else format(vals[k], fmt)
        if col in metrics.METRICS and col in keys:
            pct.at[lab, k] = metrics.percentile(vals[k], refs[k][col], up)
    if vals.notna().any():
        target = vals.max() if up else vals.min()
        best.loc[lab] = (vals == target).reindex(sel).fillna(False).to_numpy()
cells.insert(0, "stat", cells.index)
ui.table(cells, [Col("stat", "", left=True)] + [Col(k, names[k]) for k in sel], pct=pct, bold=best)
team_line = " · ".join(f"{names[k]}: {rows.at[k, 'teams']}" for k in sel)
st.caption(f"Teams — {team_line}. Rates are season totals over season totals; counting stats "
           "depend on games played.")

ui.section("Percentiles", "each vs the qualified players of their own season")
for chunk in [sel[i:i + 2] for i in range(0, len(sel), 2)]:
    for k, col in zip(chunk, st.columns(2, gap="large")):
        with col:
            st.markdown(charts.legend_html([(colors[k], names[k])]), unsafe_allow_html=True)
            r = rows.loc[k]
            pcts = metrics.percentiles(rows.loc[[k]], refs[k], keys).iloc[0]
            ui.percentile_bars([(metrics.METRICS[m].label, metrics.METRICS[m].fmt_value(r[m]), pcts[m])
                                for m in keys])
            if not r["qualified"]:
                st.caption(f"Below the qualifier in {r['season']} ({metrics.qualifier_text(pos)}).")
ui.percentile_legend()

ui.section("EPA trend", f"{ROLLING}-game rolling average of EPA per game, by game number in the regular season")
frames = []
for k in sel:
    g = game_log(rows.at[k, "player_id"])
    g = g[(g["season"] == rows.at[k, "season"]) & (g["season_type"] == "REG")].sort_values("week").reset_index(drop=True)
    if g.empty:
        continue
    g["game_no"] = range(1, len(g) + 1)
    g["rolling"] = g["epa"].rolling(ROLLING, min_periods=1).mean()
    g["series"] = names[k]
    g["opp"] = g["venue"] + " " + g["opponent"]
    frames.append(g[["game_no", "week", "opp", "epa", "rolling", "series"]])
if not frames:
    st.info("No regular-season games found for these player-seasons.")
else:
    d = pd.concat(frames)
    order = [names[k] for k in sel]
    tip = [alt.Tooltip("series:N", title="Player"), alt.Tooltip("week:Q", title="Week"),
           alt.Tooltip("opp:N", title="Opponent"), alt.Tooltip("epa:Q", title="Game EPA", format=".1f"),
           alt.Tooltip("rolling:Q", title=f"{ROLLING}-game avg", format=".1f")]
    st.altair_chart(charts.trend(d, "game_no", "rolling", "series", order, "Game number", "EPA per game",
                                 tip), theme=None, width="stretch")
    st.markdown(charts.legend_html([(colors[k], names[k]) for k in sel]), unsafe_allow_html=True)
