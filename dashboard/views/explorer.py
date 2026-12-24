"""Explorer: any two season metrics as a scatter, above a sortable leaderboard.

Percentile shading compares each value with the NFL-qualified players at the position
that season, whatever the filters show, so a cell's colour doesn't change when the
team filter does. Selecting a row or a dot opens that player's page.
"""

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

import components as ui
import metrics
import theme
from warehouse import season_table, teams

DEFAULT_XY = {"QB": ("epa_per_dropback", "pass_yds_pg"), "RB": ("rush_epa_per_carry", "rush_yds_pg"),
              "WR": ("rec_epa_per_target", "targets_pg"), "TE": ("rec_epa_per_target", "targets_pg")}
MAX_LABELS = 8

st.title("Explorer")
seasons = season_table()
team_info = teams()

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
    # a player who moved mid-season counts for every team he played for
    shown = shown[shown["teams"].str.split("/").map(lambda ts: bool(set(ts) & set(team_filter)))]

if shown.empty:
    st.info("No players match these filters. Lower the minimum or clear the team filter.")
    st.stop()

keys = metrics.POSITION_METRICS[group]
label_of = {k: metrics.METRICS[k].label for k in keys}


def open_player(pid: str) -> None:
    st.switch_page("views/player.py", query_params={"player": pid, "season": str(season)})


# --- scatter -------------------------------------------------------------------
dx, dy = DEFAULT_XY[group]
c1, c2 = st.columns(2)
x_key = c1.selectbox("X axis", keys, index=keys.index(dx), format_func=label_of.get, key=f"ex_x_{group}")
y_key = c2.selectbox("Y axis", keys, index=keys.index(dy), format_func=label_of.get, key=f"ex_y_{group}")

d = shown.dropna(subset=[x_key, y_key]).copy()
d["dot"] = [theme.identity_color(team_info.at[t, "color"], team_info.at[t, "color2"])
            if t in team_info.index else theme.TEXT_2 for t in d["team"]]
mx, my = d[x_key].median(), d[y_key].median()
# standouts: farthest from the median point in standard units, plus each axis leader
zx = (d[x_key] - mx) / (d[x_key].std() or 1)
zy = (d[y_key] - my) / (d[y_key].std() or 1)
sign_x = 1 if metrics.METRICS[x_key].higher_is_better else -1
sign_y = 1 if metrics.METRICS[y_key].higher_is_better else -1
standouts = set(np.hypot(zx, zy).nlargest(MAX_LABELS - 2).index)
standouts |= {(sign_x * d[x_key]).idxmax(), (sign_y * d[y_key]).idxmax()}
d["label"] = np.where(d.index.isin(standouts), d["player_name"], "")


def axis_title(k):
    m = metrics.METRICS[k]
    return m.label + ("" if m.higher_is_better else " (lower is better)")


pick = alt.selection_point(fields=["player_id"], name="pick")
tip = [alt.Tooltip("player_name:N", title="Player"), alt.Tooltip("teams:N", title="Team"),
       alt.Tooltip("games:Q", title="Games"), alt.Tooltip(f"{vol_col}:Q", title=vol_col.capitalize()),
       alt.Tooltip(f"{x_key}:Q", title=label_of[x_key], format=metrics.METRICS[x_key].fmt),
       alt.Tooltip(f"{y_key}:Q", title=label_of[y_key], format=metrics.METRICS[y_key].fmt)]
base = alt.Chart(d)
x = alt.X(f"{x_key}:Q", title=axis_title(x_key), scale=alt.Scale(zero=False, nice=True))
y = alt.Y(f"{y_key}:Q", title=axis_title(y_key), scale=alt.Scale(zero=False, nice=True))
dots = base.mark_circle(size=110, opacity=0.95, stroke=theme.BG, strokeWidth=1.5).encode(
    x=x, y=y, color=alt.Color("dot:N", scale=None), tooltip=tip).add_params(pick)
labels = base.transform_filter("datum.label != ''").mark_text(
    align="left", dx=8, dy=-7, fontSize=11, color=theme.TEXT).encode(x=x, y=y, text="label:N")
rules = alt.Chart(pd.DataFrame({"x": [mx], "y": [my]}))
vline = rules.mark_rule(color=theme.TEXT_2, strokeDash=[5, 4], opacity=0.7).encode(x="x:Q")
hline = rules.mark_rule(color=theme.TEXT_2, strokeDash=[5, 4], opacity=0.7).encode(y="y:Q")
event = st.altair_chart((vline + hline + dots + labels).properties(height=420), theme=None,
                        width="stretch", on_select="rerun", key=f"ex_scatter_{group}")
picked = event.selection.get("pick") if event and event.selection else None
if picked:
    open_player(picked[0]["player_id"])
st.caption(f"{len(d)} {metrics.GROUP_NAMES[group]} · dashed lines are the medians of the players "
           f"shown ({label_of[x_key]} {metrics.METRICS[x_key].fmt_value(mx)}, {label_of[y_key]} "
           f"{metrics.METRICS[y_key].fmt_value(my)}). Dot colour is the player's team; names label "
           "the standouts only. Click a dot to open the player.")

# --- leaderboard ---------------------------------------------------------------
first = metrics.METRICS[keys[0]]
table = shown.sort_values(keys[0], ascending=not first.higher_is_better)
# metrics right after the name, so a phone shows a shaded column before scrolling
table = table[["player_id", "player_name", "teams"] + keys + ["games", vol_col]].reset_index(drop=True)
table = table.rename(columns={"player_name": "Player", "teams": "Team", "games": "G",
                              vol_col: vol_col.capitalize(), **label_of})
pct_of = {label_of[k]: (lambda v, k=k: metrics.percentile(v, ref[k], metrics.METRICS[k].higher_is_better))
          for k in keys}
formats = {label_of[k]: metrics.METRICS[k].fmt for k in keys}
formats.update({"G": ".0f", vol_col.capitalize(): ".0f"})
styled = ui.shade_percentiles(table, pct_of, formats)
sel = st.dataframe(styled, hide_index=True, width="stretch", height=min(38 + 35 * len(table), 560),
                   column_order=[c for c in table.columns if c != "player_id"],
                   column_config={"Player": st.column_config.TextColumn(pinned=True)},
                   on_select="rerun", selection_mode="single-row", key=f"ex_table_{group}_{season}")
if sel and sel.selection.rows:
    open_player(table.at[sel.selection.rows[0], "player_id"])
st.caption(f"Cells show value · percentile against the **{len(ref)} qualified "
           f"{metrics.GROUP_NAMES[group]}** in {season} (NFL qualifier: "
           f"{metrics.qualifier_text(group)}). Rates are season totals divided by season totals. "
           "Click a column to sort, or a row to open the player.")
ui.percentile_legend()
