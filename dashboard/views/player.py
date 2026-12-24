"""One player: header, season stats, percentiles, game-by-game EPA, career and projection.

Everything is keyed on player_id; the URL carries ?player=<id>&season=<year>, so a
page can be shared or opened from any leaderboard link.
"""

import re

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
from components import Col
from warehouse import game_log, latest_snapshot, season_table, snapshot_caption, teams

ROLLING = 4

seasons = season_table()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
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

ref = metrics.comparison_group(seasons, season, group) if group else pd.DataFrame()


def n(v, fmt=",.0f"):
    return "–" if pd.isna(v) else format(v, fmt)


def rk(column, higher=True):
    return metrics.rank_text(row, column, ref, group, higher) if group else ""


def tiles(r: pd.Series, grp: str | None) -> list[tuple[str, str, str]]:
    epa = ("Total EPA", n(r["total_epa"], ".1f"), rk("total_epa") or f"{n(r['epa_per_play'], '.3f')} per play")
    if grp == "QB":
        return [
            ("Pass yards", n(r["passing_yards"]), rk("passing_yards") or f"{n(r['pass_yds_pg'], '.1f')} per game"),
            ("Pass TD", n(r["passing_tds"]), rk("passing_tds") or f"{n(r['interceptions'])} INT"),
            ("EPA / dropback", n(r["epa_per_dropback"], ".3f"), rk("epa_per_dropback") or f"{n(r['dropbacks'])} dropbacks"),
            ("Completion", f"{n(r['completion_pct'], '.1f')}%", f"{n(r['completions'])} of {n(r['attempts'])}"),
            epa,
            ("Rush yards", n(r["rushing_yards"]), f"{n(r['carries'])} carries · {n(r['rushing_tds'])} TD"),
        ]
    if grp == "RB":
        return [
            ("Rush yards", n(r["rushing_yards"]), rk("rushing_yards") or f"{n(r['yards_per_carry'], '.2f')} per carry"),
            ("Rush TD", n(r["rushing_tds"]), rk("rushing_tds") or f"{n(r['carries'])} carries"),
            ("Yards / carry", n(r["yards_per_carry"], ".2f"), rk("yards_per_carry") or f"{n(r['carries'])} carries"),
            ("Receptions", n(r["receptions"]), f"{n(r['targets'])} targets · {n(r['receiving_yards'])} yds"),
            epa,
            ("Scrimmage yards", n(r["rushing_yards"] + r["receiving_yards"]), f"{n(r['total_tds'])} total TD"),
        ]
    if grp in ("WR", "TE"):
        return [
            ("Rec yards", n(r["receiving_yards"]), rk("receiving_yards") or f"{n(r['rec_yds_pg'], '.1f')} per game"),
            ("Receptions", n(r["receptions"]), rk("receptions") or f"{n(r['targets'])} targets"),
            ("Rec TD", n(r["receiving_tds"]), rk("receiving_tds") or f"{n(r['total_tds'])} total TD"),
            ("Yards / target", n(r["yards_per_target"], ".2f"), rk("yards_per_target") or f"{n(r['catch_rate'], '.1f')}% catch rate"),
            epa,
            ("EPA / target", n(r["rec_epa_per_target"], ".3f"), rk("rec_epa_per_target") or "receiving only"),
        ]
    return [("Games", n(r["games"]), ""), epa,
            ("Scrimmage yards", n(r["rushing_yards"] + r["receiving_yards"]), "")]


ui.stat_tiles(tiles(row, group))
if group and not ref.empty:
    st.caption(f"Ranks are among the {len(ref)} qualified {metrics.GROUP_NAMES[group]} in {season} "
               f"({metrics.qualifier_text(group)}, the NFL standard)."
               + ("" if row["qualified"] else " This player is below that bar, so no ranks are shown."))

# projection: only for the season the published snapshot covers
proj = latest_snapshot("PLAYER_PROJECTIONS")
if not proj.empty and int(proj["SEASON"].iloc[0]) == season:
    p = proj[proj["PLAYER_ID"] == pid]
    ui.section("Rest-of-season projection", snapshot_caption(proj))
    if p.empty:
        st.caption("No projection for this player. Projections cover players with at least two "
                   "games and a regular role (volume floors per position) as of the published week.")
    else:
        p = p.iloc[0]

        def proj_tile(label, key, fmt):
            return (f"{label}, projected season", format(p[f"PROJ_{key}_TOTAL"], fmt),
                    f"80%: {format(p[f'PROJ_{key}_TOTAL_LO'], fmt)}–{format(p[f'PROJ_{key}_TOTAL_HI'], fmt)}"
                    f" · {format(p[f'TOTAL_{key}'], fmt)} so far")
        ui.stat_tiles([proj_tile("Yards", "YARDS", ",.0f"), proj_tile("TDs", "TDS", ".1f"),
                       proj_tile("EPA", "EPA", ".1f")])
        st.caption(ui.coverage_note() + f" {int(p['TEAM_GAMES_REMAINING'])} team games left. "
                   "Yards, TDs and EPA combine passing, rushing and receiving.")

left, right = st.columns([5, 7], gap="large")

with left:
    ui.section("Percentiles", f"vs qualified {metrics.GROUP_NAMES[group]}, {season}" if group else "")
    if group is None:
        st.caption(f"No comparison group for position {row['position']}: percentiles cover "
                   "QBs, RBs, WRs and TEs.")
    elif ref.empty:
        st.info(f"No qualified {metrics.GROUP_NAMES[group]} in {season} to compare against.")
    else:
        keys = metrics.POSITION_METRICS[group]
        pct = metrics.percentiles(mine[mine["season"] == season], ref, keys).iloc[0]
        ui.percentile_bars([(metrics.METRICS[k].label, metrics.METRICS[k].fmt_value(row[k]), pct[k])
                            for k in keys])
        ui.percentile_legend()
        col, _ = metrics.QUALIFIER[group]
        status = ("Qualifies." if row["qualified"] else
                  f"Below the qualifier ({n(row[col])} {col} through {int(row['team_games'])} "
                  "team games), so this compares against a group the player isn't in.")
        st.caption(f"vs **{len(ref)} qualified {metrics.GROUP_NAMES[group]}** in {season} "
                   f"(qualifier: {metrics.qualifier_text(group)}, NFL standard). {status} "
                   "Higher is always better (INT % and sack % are flipped); the tick marks the 50th.")

with right:
    ui.section("EPA by game", f"bars = game · line = {ROLLING}-game average")
    g = game_log(pid)
    g = g[g["season"] == season].reset_index(drop=True)
    if g.empty:
        st.info("No games for this season.")
    else:
        post = (g["season_type"] == "POST").cumsum()
        g["game"] = [f"{'W' + str(w) if t == 'REG' else 'P' + str(k)}|{'@' if v == '@' else ''}{o}"
                     for w, v, o, t, k in zip(g["week"], g["venue"], g["opponent"], g["season_type"], post)]
        g["rolling"] = g["epa"].rolling(ROLLING, min_periods=1).mean()
        g["plays"] = g["dropbacks"] + g["carries"] + g["targets"]
        g["opp"] = g["venue"] + " " + g["opponent"]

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
        tip = [alt.Tooltip("week:Q", title="Week"), alt.Tooltip("opp:N", title="Opponent"),
               alt.Tooltip("epa:Q", title="EPA", format=".1f"),
               alt.Tooltip("rolling:Q", title=f"{ROLLING}-game avg", format=".1f"),
               alt.Tooltip("plays:Q", title="Plays"), alt.Tooltip("line:N", title="Stats")]
        st.altair_chart(charts.by_game(g, "epa", "EPA", "rolling", f"{ROLLING}-game avg", tip),
                        theme=None, width="stretch")
        st.caption("W = week, P = playoff game, @ = away. Hover a bar for the stat line.")

ui.section("Career", "regular season · rates are season totals over season totals")
career_grp = group or "RB"
cols = {
    "QB": [Col("dropbacks", "Dropbacks", ",.0f"), Col("completion_pct", "Cmp %", ".1f"),
           Col("passing_yards", "Pass yds", ",.0f"), Col("passing_tds", "TD", ".0f"),
           Col("interceptions", "INT", ".0f"), Col("yards_per_attempt", "Y/A", ".2f"),
           Col("epa_per_dropback", "EPA/db", ".3f"), Col("rushing_yards", "Rush yds", ",.0f")],
    "RB": [Col("carries", "Car", ",.0f"), Col("rushing_yards", "Rush yds", ",.0f"),
           Col("yards_per_carry", "Y/C", ".2f"), Col("rushing_tds", "Rush TD", ".0f"),
           Col("receptions", "Rec", ".0f"), Col("receiving_yards", "Rec yds", ",.0f"),
           Col("receiving_tds", "Rec TD", ".0f")],
    "WR": [Col("targets", "Tgt", ".0f"), Col("receptions", "Rec", ".0f"),
           Col("receiving_yards", "Rec yds", ",.0f"), Col("receiving_tds", "TD", ".0f"),
           Col("catch_rate", "Catch %", ".1f"), Col("yards_per_target", "Y/Tgt", ".2f"),
           Col("rec_epa_per_target", "EPA/tgt", ".3f")],
}
cols["TE"] = cols["WR"]
career = mine.sort_values("season", ascending=False).set_index("season", drop=False)
ui.table(career, [Col("season", "Season", "d", left=True), Col("teams", "Team", left=True),
                  Col("games", "G", ".0f")] + cols[career_grp]
         + [Col("total_epa", "Total EPA", ".1f"), Col("epa_per_play", "EPA/play", ".3f")],
         links=pd.Series({y: ui.link("player", player=pid, season=y) for y in career.index}),
         highlight=pd.Series(career.index == season, index=career.index))
