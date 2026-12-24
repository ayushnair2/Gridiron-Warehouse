"""Explorer: any two season metrics as a scatter, above a ranked leaderboard.

Percentile tints compare each value with the NFL-qualified players at the position
that season, whatever the filters show, so a cell's colour doesn't change when the
team filter does. Names link to the player page; clicking a dot opens it too.
"""

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
import theme
from components import Col
from warehouse import season_table, teams

DEFAULT_XY = {"QB": ("epa_per_dropback", "pass_yds_pg"), "RB": ("rush_epa_per_carry", "rush_yds_pg"),
              "WR": ("rec_epa_per_target", "targets_pg"), "TE": ("rec_epa_per_target", "targets_pg")}
MAX_LABELS = 8

st.title("Explorer")
kicker = st.empty()
seasons = season_table()
team_info = teams()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()

f1, f2, f3, f4 = st.columns([1, 1.5, 2, 2], vertical_alignment="bottom")
season = f1.selectbox("Season", sorted(seasons["season"].unique(), reverse=True), key="ex_season")
group = f2.segmented_control("Position", metrics.GROUPS, default="QB", key="ex_group") or "QB"
team_filter = f3.multiselect("Team", sorted(team_info.index), placeholder="All teams", key="ex_team")
vol_col, rate = metrics.QUALIFIER[group]
min_rate = f4.slider(f"Min. {vol_col} per team game", 0.0, round(rate * 3, 2), rate, step=rate / 8,
                     key=f"ex_min_{group}", help=f"NFL qualifier: {metrics.qualifier_text(group)}")

pool = seasons[(seasons["season"] == season) & (seasons["group"] == group)]
ref = metrics.comparison_group(seasons, season, group)
shown = pool[pool[vol_col] >= min_rate * pool["team_games"]]
if team_filter:
    # a player who moved mid-season counts for every team played for
    shown = shown[shown["teams"].str.split("/").map(lambda ts: bool(set(ts) & set(team_filter)))]

names = metrics.GROUP_NAMES[group]
kicker.markdown(
    f'<div class="gw-kicker"><b>{season}</b> regular season · <b>{len(shown)}</b> {names} shown · '
    f'percentiles vs the <b>{len(ref)}</b> qualified ({metrics.qualifier_text(group)})</div>',
    unsafe_allow_html=True)

if shown.empty:
    st.info("No players match these filters. Lower the minimum or clear the team filter.")
    st.stop()

keys = metrics.POSITION_METRICS[group]
label_of = {k: metrics.METRICS[k].label for k in keys}
up = {k: metrics.METRICS[k].higher_is_better for k in keys}

# --- scatter -------------------------------------------------------------------
dx, dy = DEFAULT_XY[group]
ui.section("Scatter", "dashed lines are medians of the players shown · click a dot to open the player")
c1, c2, _ = st.columns([1, 1, 1])
x_key = c1.selectbox("X axis", keys, index=keys.index(dx), format_func=label_of.get, key=f"ex_x_{group}")
y_key = c2.selectbox("Y axis", keys, index=keys.index(dy), format_func=label_of.get, key=f"ex_y_{group}")

d = shown.dropna(subset=[x_key, y_key]).copy()
d["dot"] = [theme.identity_color(team_info.at[t, "color"], team_info.at[t, "color2"])
            if t in team_info.index else theme.TEXT_2 for t in d["team"]]
named = charts.standouts(d, x_key, y_key, MAX_LABELS, up[x_key], up[y_key])
d["label"] = [r["player_name"] if i in named else "" for i, r in d.iterrows()]


def axis_title(k):
    return label_of[k] + ("" if up[k] else " (lower is better)")


pick = alt.selection_point(fields=["player_id"], name="pick")
tip = [alt.Tooltip("player_name:N", title="Player"), alt.Tooltip("teams:N", title="Team"),
       alt.Tooltip("games:Q", title="Games"), alt.Tooltip(f"{vol_col}:Q", title=vol_col.capitalize()),
       alt.Tooltip(f"{x_key}:Q", title=label_of[x_key], format=metrics.METRICS[x_key].fmt),
       alt.Tooltip(f"{y_key}:Q", title=label_of[y_key], format=metrics.METRICS[y_key].fmt)]
chart = charts.scatter(d, x_key, y_key, axis_title(x_key), axis_title(y_key), "dot", "label", tip,
                       select=pick, height=380)
event = st.altair_chart(chart, theme=None, width="stretch", on_select="rerun", key=f"ex_scatter_{group}")
picked = event.selection.get("pick") if event and event.selection else None
if picked:
    st.switch_page("views/player.py", query_params={"player": picked[0]["player_id"], "season": str(season)})

# --- leaderboard ---------------------------------------------------------------
head, sort_box = st.columns([3, 1], vertical_alignment="bottom")
with head:
    ui.section("Leaderboard", "cell = value + percentile · names open the player")
sort_key = sort_box.selectbox("Sort by", keys, index=0, format_func=label_of.get, key=f"ex_sort_{group}")
table = shown.sort_values(sort_key, ascending=not up[sort_key], na_position="last").set_index("player_id", drop=False)
pct = metrics.percentiles(table, ref, keys)
ui.table(
    table,
    [Col("player_name", "Player", left=True), Col("teams", "Team", left=True)]
    + [Col(k, label_of[k], metrics.METRICS[k].fmt) for k in keys]
    + [Col("games", "G", ".0f"), Col(vol_col, vol_col.capitalize(), ",.0f")],
    pct=pct, rank=True,
    links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in table.index}),
    swatches=pd.Series({pid: ui.team_swatch(t, team_info) for pid, t in table["team"].items()}),
)
ui.percentile_legend()
st.caption("Higher percentile is always better (INT % and sack % are flipped). Rates are season "
           "totals divided by season totals. Players who moved mid-season show every team, in "
           "order; the swatch is the team they played most for.")
