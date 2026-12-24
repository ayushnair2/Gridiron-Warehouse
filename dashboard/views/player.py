"""One player: header, season stats, percentiles, game-by-game EPA, career and projection.

Everything is keyed on player_id; the URL carries ?player=<id>&season=<year>, so a
page can be shared or opened from the explorer.
"""

import re

import altair as alt
import pandas as pd
import streamlit as st

import components as ui
import metrics
import theme
from warehouse import game_log, latest_snapshot, season_table, snapshot_caption, teams

ROLLING = 4

seasons = season_table()
index = metrics.player_index(seasons)
team_info = teams()

requested = st.query_params.get("player")
options = index.index.tolist()
search, season_box = st.columns([3, 1], vertical_alignment="bottom")
with search:
    pid = st.selectbox("Find a player", options,
                       index=options.index(requested) if requested in index.index else None,
                       format_func=lambda p: index.at[p, "label"],
                       placeholder="Type a name: position, team and latest season are shown",
                       key="player_search")
if requested and requested not in index.index:
    # only show the id back if it looks like one; never echo arbitrary URL text
    shown = requested if re.fullmatch(r"[\w-]{1,20}", requested) else "in the link"
    st.warning(f"No player with id {shown} has regular-season games in the warehouse.")
if pid is None:
    st.info("Search for a player by name, or pick one from the Explorer.")
    st.stop()

mine = seasons[seasons["player_id"] == pid].sort_values("season", ascending=False)
years = mine["season"].tolist()
requested_season = st.query_params.get("season")
default_year = int(requested_season) if requested_season and requested_season.isdigit() \
    and int(requested_season) in years else years[0]
with season_box:
    season = st.selectbox("Season", years, index=years.index(default_year), key=f"season_{pid}")
st.query_params.update({"player": pid, "season": str(season)})

row = mine[mine["season"] == season].iloc[0]
group = row["group"] if pd.notna(row["group"]) else None
team_row = team_info.loc[row["last_team"]] if row["last_team"] in team_info.index else None
moved = "/" in row["teams"]
meta = (f"{row['position'] or '?'} · {season} · {int(row['games'])} "
        f"game{'s' if row['games'] != 1 else ''}"
        + (f" · played for {row['teams'].replace('/', ', then ')}" if moved else ""))
ui.player_header(row["player_name"], row["jersey_number"], row["last_team"], team_row, meta)


def n(v, fmt=",.0f"):
    return "–" if pd.isna(v) else format(v, fmt)


def tiles(r: pd.Series, grp: str | None) -> list[tuple[str, str, str]]:
    epa = ("Total EPA", n(r["total_epa"], ".1f"), f"{n(r['epa_per_play'], '.3f')} per play")
    if grp == "QB":
        return [
            ("Pass yards", n(r["passing_yards"]), f"{n(r['pass_yds_pg'], '.1f')} per game"),
            ("Pass TD", n(r["passing_tds"]), f"{n(r['interceptions'])} INT"),
            ("Completion", f"{n(r['completion_pct'], '.1f')}%",
             f"{n(r['completions'])} of {n(r['attempts'])}"),
            ("EPA / dropback", n(r["epa_per_dropback"], ".3f"), f"{n(r['dropbacks'])} dropbacks"),
            epa,
            ("Rush yards", n(r["rushing_yards"]), f"{n(r['carries'])} carries · {n(r['rushing_tds'])} TD"),
        ]
    if grp == "RB":
        return [
            ("Rush yards", n(r["rushing_yards"]), f"{n(r['yards_per_carry'], '.2f')} per carry"),
            ("Rush TD", n(r["rushing_tds"]), f"{n(r['carries'])} carries"),
            ("Receptions", n(r["receptions"]), f"{n(r['targets'])} targets"),
            ("Rec yards", n(r["receiving_yards"]), f"{n(r['receiving_tds'])} TD"),
            epa,
            ("Scrimmage yards", n(r["rushing_yards"] + r["receiving_yards"]),
             f"{n(r['total_tds'])} total TD"),
        ]
    if grp in ("WR", "TE"):
        return [
            ("Receptions", n(r["receptions"]), f"{n(r['targets'])} targets"),
            ("Rec yards", n(r["receiving_yards"]), f"{n(r['rec_yds_pg'], '.1f')} per game"),
            ("Rec TD", n(r["receiving_tds"]), f"{n(r['total_tds'])} total TD"),
            ("Catch rate", f"{n(r['catch_rate'], '.1f')}%", f"{n(r['yards_per_target'], '.2f')} yds / target"),
            epa,
            ("EPA / target", n(r["rec_epa_per_target"], ".3f"), "receiving only"),
        ]
    return [("Games", n(r["games"]), ""), epa,
            ("Scrimmage yards", n(r["rushing_yards"] + r["receiving_yards"]), "")]


ui.stat_tiles(tiles(row, group))

# projection: only for the season the published snapshot covers
proj = latest_snapshot("PLAYER_PROJECTIONS")
if not proj.empty and int(proj["SEASON"].iloc[0]) == season:
    st.subheader("Rest-of-season projection")
    p = proj[proj["PLAYER_ID"] == pid]
    if p.empty:
        st.caption("No projection for this player. Projections cover players with at least two "
                   "games and a regular role (volume floors per position) as of the published week.")
    else:
        p = p.iloc[0]
        st.caption(snapshot_caption(proj) + f" · {int(p['TEAM_GAMES_REMAINING'])} team games left")

        def proj_tile(label, key, fmt):
            return (f"{label}, projected", format(p[f"PROJ_{key}_TOTAL"], fmt),
                    f"80%: {format(p[f'PROJ_{key}_TOTAL_LO'], fmt)}–{format(p[f'PROJ_{key}_TOTAL_HI'], fmt)}"
                    f" · {format(p[f'TOTAL_{key}'], fmt)} so far")
        ui.stat_tiles([proj_tile("Yards", "YARDS", ",.0f"), proj_tile("TDs", "TDS", ".1f"),
                       proj_tile("EPA", "EPA", ".1f")], wide=True)
        st.caption(ui.coverage_note() + " Yards, TDs and EPA combine passing, rushing and receiving.")

left, right = st.columns([5, 7], gap="large")

with left:
    st.subheader("Percentiles")
    if group is None:
        st.caption(f"No comparison group for position {row['position']}: percentiles cover "
                   "QBs, RBs, WRs and TEs.")
    else:
        ref = metrics.comparison_group(seasons, season, group)
        if ref.empty:
            st.info(f"No qualified {metrics.GROUP_NAMES[group]} in {season} to compare against.")
        else:
            keys = metrics.POSITION_METRICS[group]
            pct = metrics.percentiles(mine[mine["season"] == season], ref, keys).iloc[0]
            ui.percentile_bars([(metrics.METRICS[k].label, metrics.METRICS[k].fmt_value(row[k]), pct[k])
                                for k in keys])
            col, rate = metrics.QUALIFIER[group]
            status = ("Qualifies." if row["qualified"] else
                      f"Below the qualifier ({n(row[col])} {col} through {int(row['team_games'])} "
                      "team games), so this compares against a group the player isn't in.")
            st.caption(f"vs **{len(ref)} qualified {metrics.GROUP_NAMES[group]}** in {season} "
                       f"(qualifier: {metrics.qualifier_text(group)}, NFL standard). {status}")
            ui.percentile_legend()

with right:
    st.subheader("EPA by game")
    log = game_log(pid)
    g = log[log["season"] == season].reset_index(drop=True)
    if g.empty:
        st.info("No games for this season.")
    else:
        post = (g["season_type"] == "POST").cumsum()
        g["game"] = [f"W{w} {v} {o}" if t == "REG" else f"PO{k} {v} {o}"
                     for w, v, o, t, k in zip(g["week"], g["venue"], g["opponent"], g["season_type"], post)]
        g["rolling"] = g["epa"].rolling(ROLLING, min_periods=1).mean()
        g["plays"] = g["dropbacks"] + g["carries"] + g["targets"]

        def line(r):
            parts = []
            if r["dropbacks"]:
                parts.append(f"{r['completions']:.0f}/{r['dropbacks'] - r['sacks']:.0f}, {r['passing_yards']:.0f} pass yds,"
                             f" {r['passing_tds']:.0f} TD, {r['interceptions']:.0f} INT, {r['sacks']:.0f} sk")
            if r["carries"]:
                parts.append(f"{r['carries']:.0f} car, {r['rushing_yards']:.0f} rush yds, {r['rushing_tds']:.0f} TD")
            if r["targets"]:
                parts.append(f"{r['receptions']:.0f}/{r['targets']:.0f} rec, {r['receiving_yards']:.0f} yds,"
                             f" {r['receiving_tds']:.0f} TD")
            return "; ".join(parts)
        g["line"] = g.apply(line, axis=1)

        x = alt.X("game:N", sort=g["game"].tolist(), title=None,
                  axis=alt.Axis(labelAngle=-55, labelFontSize=11, labelOverlap=False))
        tip = [alt.Tooltip("game:N", title="Game"), alt.Tooltip("epa:Q", title="EPA", format=".1f"),
               alt.Tooltip("rolling:Q", title=f"{ROLLING}-game avg", format=".1f"),
               alt.Tooltip("plays:Q", title="Plays"), alt.Tooltip("line:N", title="Stats")]
        base = alt.Chart(g)
        bars = base.mark_bar(color="#6B7588", size=14).encode(
            x=x, y=alt.Y("epa:Q", title="EPA"), tooltip=tip)
        avg = base.mark_line(color=theme.ACCENT, point=alt.OverlayMarkDef(color=theme.ACCENT, size=36)).encode(
            x=x, y="rolling:Q", tooltip=tip)
        zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
        st.altair_chart((zero + bars + avg).properties(height=300), theme=None, width="stretch")
        st.markdown(
            f'<div class="gw-legend"><span><i style="background:#6B7588"></i>EPA in the game</span>'
            f'<span><i style="background:{theme.ACCENT}"></i>{ROLLING}-game rolling average</span>'
            f'<span>· W = week, PO = playoff game; hover a bar for the stat line</span></div>',
            unsafe_allow_html=True)

st.subheader("Career, regular season")
career_grp = group or "RB"
cols = {
    "QB": [("dropbacks", "Dropbacks", "%d"), ("completion_pct", "Cmp %", "%.1f"),
           ("passing_yards", "Pass yds", "localized"), ("passing_tds", "Pass TD", "%d"),
           ("interceptions", "INT", "%d"), ("yards_per_attempt", "Y/A", "%.2f"),
           ("epa_per_dropback", "EPA/db", "%.3f"), ("rushing_yards", "Rush yds", "localized")],
    "RB": [("carries", "Carries", "%d"), ("rushing_yards", "Rush yds", "localized"),
           ("yards_per_carry", "Y/C", "%.2f"), ("rushing_tds", "Rush TD", "%d"),
           ("receptions", "Rec", "%d"), ("receiving_yards", "Rec yds", "localized"),
           ("receiving_tds", "Rec TD", "%d")],
    "WR": [("targets", "Targets", "%d"), ("receptions", "Rec", "%d"),
           ("receiving_yards", "Rec yds", "localized"), ("receiving_tds", "Rec TD", "%d"),
           ("catch_rate", "Catch %", "%.1f"), ("yards_per_target", "Y/Tgt", "%.2f"),
           ("rec_epa_per_target", "EPA/tgt", "%.3f")],
}
cols["TE"] = cols["WR"]
career = mine.sort_values("season")[["season", "teams", "games"] + [c for c, _, _ in cols[career_grp]]
                                    + ["total_epa", "epa_per_play"]]
config = {"season": st.column_config.NumberColumn("Season", format="%d"),
          "teams": st.column_config.TextColumn("Team"),
          "games": st.column_config.NumberColumn("G", format="%d"),
          "total_epa": st.column_config.NumberColumn("Total EPA", format="%.1f"),
          "epa_per_play": st.column_config.NumberColumn("EPA/play", format="%.3f")}
config.update({c: st.column_config.NumberColumn(label, format=fmt) for c, label, fmt in cols[career_grp]})
st.dataframe(career, hide_index=True, column_config=config, width="stretch")
st.caption("Team shows every team in order when a player moved mid-season. Rates are season "
           "totals divided by season totals.")
