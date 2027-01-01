"""Explorer: any two season metrics as a scatter, the page's focal point, above a ranked leaderboard.

Percentile tints compare each value with the NFL-qualified players at the position
that season, whatever the filters show, so a cell's colour doesn't change when the
team filter does. Names link to the player page; a dot names its player and offers the same link.
"""

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
import theme
from components import Col
from warehouse import season_table, team_then, teams

DEFAULT_XY = {"QB": ("epa_per_dropback", "pass_yds_pg"), "RB": ("rush_epa_per_carry", "rush_yds_pg"),
              "WR": ("rec_epa_per_target", "targets_pg"), "TE": ("rec_epa_per_target", "targets_pg")}
MAX_LABELS = 10

# a phone shows the player, the sorted metric and the first of these that isn't it
PHONE_METRICS = {"QB": ("epa_per_dropback", "total_epa"), "RB": ("rush_epa_per_carry", "total_tds"),
                 "WR": ("rec_epa_per_target", "rec_yds_pg"), "TE": ("rec_epa_per_target", "rec_yds_pg")}
LEAD = ("Plot any two stats against each other to see who stands out, then rank the whole position below. "
        "A good start is quality ([[EPA]], points added) against volume.")

top = st.container()  # the title states the filters' result, so it is written once they are read
seasons = season_table()
team_info = teams()
if seasons.empty:
    ui.page("Explorer", LEAD)
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()

with ui.controls():
    c = st.columns([1, 1.7, 1.7, 1.8, 1.7, 1.7], vertical_alignment="bottom")
years = sorted(seasons["season"].unique(), reverse=True)
asked = {str(y): i for i, y in enumerate(years)}.get(st.query_params.get("season"), 0)
season = c[0].selectbox("Season", years, index=asked, key="ex_season")
asked = st.query_params.get("pos") if st.query_params.get("pos") in metrics.GROUPS else "QB"
group = c[1].segmented_control("Position", metrics.GROUPS, default=asked, key="ex_group") or "QB"
team_filter = c[2].multiselect("Team", sorted(team_info.index), placeholder="All teams", key="ex_team", wrap=True,
                              format_func=lambda t: team_then(t, season))
vol_col, rate = metrics.QUALIFIER[group]
min_rate = c[3].slider(f"Min. {vol_col} per team game", 0.0, round(rate * 3, 2), rate, step=rate / 8,
                       key=f"ex_min_{group}", help=f"NFL qualifier: {metrics.qualifier_text(group)}")
keys = metrics.POSITION_METRICS[group]
label_of = {k: metrics.METRICS[k].label for k in keys}
up = {k: metrics.METRICS[k].higher_is_better for k in keys}
dx, dy = DEFAULT_XY[group]
x_key = c[4].selectbox("Across (X)", keys, index=keys.index(dx), format_func=label_of.get, key=f"ex_x_{group}")
y_key = c[5].selectbox("Up (Y)", keys, index=keys.index(dy), format_func=label_of.get, key=f"ex_y_{group}")

pool = seasons[(seasons["season"] == season) & (seasons["group"] == group)]
ref = metrics.comparison_group(seasons, season, group)
shown = pool[pool[vol_col] >= min_rate * pool["team_games"]]
if team_filter:
    # a player who moved mid-season counts for every team played for
    shown = shown[shown["teams"].str.split("/").map(lambda ts: bool(set(ts) & set(team_filter)))]

names = metrics.GROUP_NAMES[group]
with top:
    ui.page("Explorer", LEAD,
            f"<b>{season}</b> regular season · <b>{len(shown)}</b> {names} shown · percentiles compare with the "
            f"<b>{len(ref)}</b> qualified ({metrics.qualifier_text(group)})")

if shown.empty:
    st.info("No players match these filters. Lower the minimum or clear the team filter.")
    st.stop()

# what the graphics below are drawn from: this position and season, and any filter that isn't the default
drawn = dict(pos=group, season=season, team=",".join(team_filter) or None, min=None if min_rate == rate else min_rate)

# --- scatter -------------------------------------------------------------------
better = f"{'Up' if up[y_key] else 'Down'} and {'right' if up[x_key] else 'left'} is better"
ui.section(f"{label_of[y_key]} against {label_of[x_key]}", f"{better} · dashed lines are the middle player · select a dot to name it",
           graphic=ui.graphic("leaders", **drawn, x=x_key, y=y_key, t="scatter"))

d = shown.dropna(subset=[x_key, y_key]).copy()
named = charts.standouts(d, x_key, y_key, MAX_LABELS, up[x_key], up[y_key])


def readable(points: pd.DataFrame) -> list:
    """The standouts whose names fit: one too close to a name already placed stays unlabelled."""
    if points.empty:
        return []
    spots = pd.DataFrame({k: (d[k] - d[k].median()) / ((d[k].max() - d[k].min()) or 1) for k in {x_key, y_key}}).loc[points.index]
    best = [points[k].idxmax() if up[k] else points[k].idxmin() for k in (y_key, x_key)]
    order = best + [i for i in (spots ** 2).sum(axis=1).sort_values(ascending=False).index if i not in best]
    kept = []
    for i in dict.fromkeys(order):
        x, y = spots.at[i, x_key], spots.at[i, y_key]
        # names run rightwards, up to two fifths of a phone's plot
        if all(abs(y - spots.at[j, y_key]) > 0.06 or abs(x - spots.at[j, x_key]) > 0.4 for j in kept):
            kept.append(i)
    return kept


named = readable(d.loc[list(named)])
d["label"] = [r["player_name"] if i in named else "" for i, r in d.iterrows()]
d["dot"] = [theme.TEXT if n else theme.FIELD for n in d["label"]]


def axis_title(k):
    return label_of[k] + ("" if up[k] else " (lower is better)")


pick = alt.selection_point(fields=["player_id"], name="pick", nearest=True)  # a dot is too small for a thumb
tip = [alt.Tooltip("player_name:N", title="Player"), alt.Tooltip("teams_then:N", title="Team"),
       alt.Tooltip("games:Q", title="Games"), alt.Tooltip(f"{vol_col}:Q", title=vol_col.capitalize()),
       alt.Tooltip(f"{x_key}:Q", title=label_of[x_key], format=metrics.METRICS[x_key].fmt),
       alt.Tooltip(f"{y_key}:Q", title=label_of[y_key], format=metrics.METRICS[y_key].fmt)]
chart = charts.scatter(d, x_key, y_key, axis_title(x_key), axis_title(y_key), "dot", "label", tip,
                       select=pick, height=440)
event = st.altair_chart(chart, theme=None, width="stretch", on_select="rerun", key=f"ex_scatter_{group}")
picked = event.selection.get("pick") if event and event.selection else None
if picked and (dot := d[d["player_id"] == picked[0]["player_id"]]).shape[0]:
    p = dot.iloc[0]
    ui.picked(p["player_name"], f"{p['teams_then']} · " + ", ".join(
        f"{label_of[k]} {metrics.METRICS[k].fmt_value(p[k])}" for k in dict.fromkeys((y_key, x_key))),
        ui.link("player", player=p["player_id"], season=season), "open the player page")

ui.note("Each dot is one player; the bright, named ones stand out most from the middle. Select a dot to name its player and get a link to the page. "
        "The dashed lines are the medians of the players shown.")

# --- leaderboard ---------------------------------------------------------------
sort_key = st.session_state.get(f"ex_sort_{group}", keys[0])  # the control is under the header
ui.section("Leaderboard", "each cell is the value, then its [[percentile]] · names open the player",
           graphic=ui.graphic("leaders", **drawn, by=sort_key))
with ui.controls("sort"):
    sort_box, legend = st.columns([1, 3], vertical_alignment="bottom")
sort_key = sort_box.selectbox("Sort by", keys, index=0, format_func=label_of.get, key=f"ex_sort_{group}")
with legend:
    ui.percentile_legend()
table = shown.sort_values(sort_key, ascending=not up[sort_key], na_position="last").set_index("player_id", drop=False)
pct = metrics.percentiles(table, ref, keys)
phone = {sort_key, next(k for k in PHONE_METRICS[group] if k != sort_key)}
ui.table(
    table,
    [Col("player_name", "Player", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim")]
    + [Col(k, label_of[k], metrics.METRICS[k].fmt, phone=k in phone) for k in keys]
    + [Col("games", "G", ".0f", kind="dim"), Col(vol_col, vol_col.capitalize(), ",.0f", kind="dim")],
    pct=pct, rank=sort_key,
    links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in table.index}),
    swatches=pd.Series({pid: ui.team_swatch(t, team_info) for pid, t in table["team"].items()}),
    phone_rows=15,
)
ui.note("A higher percentile is always better: INT % and sack % are flipped. Rates are season totals divided by season "
        "totals. Players who moved mid-season show every team, in order; the swatch is the team they played most for.")
