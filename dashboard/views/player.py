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
import passingmap
import situations
from components import Col
from warehouse import (game_log, latest_snapshot, passing_zones, receiver_usage, season_table, similar_seasons,
                       snapshot_caption, splits, teams_in)

ROLLING = 4

seasons = season_table()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
index = metrics.player_index(seasons)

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
team_info = teams_in(season)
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
            ("Completion", f"{r['completion_pct']:.1f}%" if r["attempts"] else "–", f"{n(r['completions'])} of {n(r['attempts'])}"),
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
            ("Yards / target", n(r["yards_per_target"], ".2f"), rk("yards_per_target") or f"{n(r['receptions'])} of {n(r['targets'])} caught"),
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
        held = ui.range_coverage(p["POSITION_GROUP"])

        def proj_tile(label, key, fmt):
            return (f"{label}, projected season", format(p[f"PROJ_{key}_TOTAL"], fmt),
                    f"range {ui.span(p[f'PROJ_{key}_TOTAL_LO'], p[f'PROJ_{key}_TOTAL_HI'], fmt)}"
                    + (f" · held {held[key.lower()]:.0%}" if key.lower() in held else ""))
        ui.stat_tiles([proj_tile("Yards", "YARDS", ",.0f"), proj_tile("TDs", "TDS", ".1f"),
                       proj_tile("EPA", "EPA", ".1f")])
        named = {"QB": "quarterbacks", "RB": "running backs", "WRTE": "receivers and tight ends"}[p["POSITION_GROUP"]]
        so_far = (f"So far: {p['TOTAL_YARDS']:,.0f} yards, {p['TOTAL_TDS']:.0f} TDs, {p['TOTAL_EPA']:.1f} EPA, with "
                  f"{int(p['TEAM_GAMES_REMAINING'])} team games left. ")
        words = {"yards": "yards", "tds": "TDs", "epa": "EPA"}
        rates = ", ".join(f"{held[t]:.0%} for {w}" for t, w in words.items() if t in held)
        measured = (f" Across all weeks of past seasons they held {rates} for {named}; ranges made late in a "
                    "season hold more often." if rates else "")
        st.caption(so_far + f"**The ranges aim to hold 80% of the time.{measured}** "
                   "The projections assume the player misses no games. "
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
    g = game_log(pid, season)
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

# season stats by position, for the career table and the similar seasons
career_grp = group or "RB"
CAREER_COLS = {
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
CAREER_COLS["TE"] = CAREER_COLS["WR"]


def passing_map():
    passingmap.render(passing_zones(season) if season >= passingmap.FIRST_SEASON else pd.DataFrame(),
                      "passer" if group == "QB" else "receiver", pid, season, key=f"pl_shade_{pid}")


def situation_splits():
    situations.render_player(splits(season), pid, season)


def usage():
    u = receiver_usage()
    if u.empty:
        st.info("Receiver usage isn't in the data loaded here yet.")
        return
    own = u[u["player_id"] == pid].sort_values("season", ascending=False).set_index("season", drop=False)
    if own.empty:
        st.info("No targets in the regular season, so there is no receiving usage to show.")
        return
    if season in own.index:
        r = own.loc[season].copy()
        r["qualified"] = row["qualified"]
        peers = u[(u["season"] == season) & u["player_id"].isin(ref["player_id"])] if not ref.empty else ref

        def tile(label, column, fmt, sub):
            if pd.isna(r[column]):
                return label, "–", "not recorded before 2006"
            return label, format(r[column], fmt), metrics.rank_text(r, column, peers, group) or sub
        ui.stat_tiles([
            tile("Target share", "target_share", ".1%", f"{n(r['targets'])} of {n(r['team_targets'])}"),
            tile("Air-yards share", "air_yards_share", ".1%", "of the team's air yards"),
            tile("Depth of target", "depth_of_target", ".1f", "yards downfield"),
            tile("Targets", "targets", ",.0f", f"in {n(r['games_with_target'])} games"),
        ])
        ranks = (f"Ranks are among the {len(peers)} qualified {metrics.GROUP_NAMES[group]} in {season}; "
                 "for depth of target, 1st is the deepest, not the best. " if row["qualified"] else
                 f"No ranks: this season is below the qualifier ({metrics.qualifier_text(group)}). ")
        st.caption(ranks + "Shares are of the team's targets and air yards in the games the player had a target in, "
                   "so missed games don't dilute them. Air yards = how far downfield each target was thrown, caught or not.")
    else:
        st.info(f"No targets in {season}.")
    # yards are null for a season with no catches, where they are truly 0
    own["receiving_yards"] = own["receiving_yards"].where(own["receptions"] > 0, 0)
    ui.table(own, [Col("season", "Season", "d", left=True), Col("games_with_target", "G with tgt", ".0f"),
                   Col("targets", "Tgt", ",.0f"), Col("target_share", "Tgt share", ".1%"),
                   Col("air_yards_share", "Air share", ".1%"), Col("depth_of_target", "Depth", ".1f"),
                   Col("receptions", "Rec", ".0f"), Col("receiving_yards", "Rec yds", ",.0f")],
             links=pd.Series({y: ui.link("player", player=pid, season=y) for y in own.index}),
             highlight=pd.Series(own.index == season, index=own.index))
    if own["depth_of_target"].isna().any():
        st.caption("– = not recorded before 2006 (air yards and depth of target).")


# what fct_similar_season.sql compares, in words
SIMILAR_ON = {
    "QB": "attempts per game, completion %, yards per attempt, TD rate, interception rate, sack rate, "
          "EPA per dropback and rushing yards per game",
    "RB": "carries per game, yards per carry, rushing TDs per game, EPA per carry, targets per game and "
          "receiving yards per game",
    "WR": "targets per game, catch rate, yards per target, receiving yards per game, receiving TDs per game "
          "and EPA per target",
}
SIMILAR_ON["TE"] = SIMILAR_ON["WR"]


def similar():
    if not row["qualified"]:
        st.info(f"Only qualified seasons are matched ({metrics.qualifier_text(group)}), and {season} is below that.")
        return
    m = similar_seasons()
    if m.empty:
        st.info("Similar seasons aren't in the data loaded here yet.")
        return
    m = m[(m["player_id"] == pid) & (m["season"] == season)].sort_values("similarity_rank")
    if m.empty:
        st.info(f"No matches computed for {season}.")
        return
    latest = seasons["season"].max()
    # the latest season is the only one that can be unfinished, and has had 17 games since 2021
    if season == latest and seasons.loc[seasons["season"] == latest, "team_games"].max() < 17:
        st.caption(f"The {season} season is in progress: the comparison uses the season so far, and the "
                   "matches will move as games are played.")
    keys = pd.MultiIndex.from_arrays([m["similar_player_id"], m["similar_season"]])
    twins = seasons.set_index(["player_id", "season"], drop=False).reindex(keys).reset_index(drop=True)
    twins["distance"] = m["distance"].to_numpy()
    t = pd.concat([row.to_frame().T.assign(distance=float("nan")), twins.dropna(subset=["player_id"])],
                  ignore_index=True)
    t["who"] = t["player_name"] + " " + t["season"].astype(int).astype(str)
    ui.table(t, [Col("who", "Player-season", left=True), Col("distance", "Typical gap (SD)", ".2f"),
                 Col("teams", "Team", left=True), Col("games", "G", ".0f")] + CAREER_COLS[group],
             links=pd.Series([ui.link("player", player=p, season=int(y)) for p, y in zip(t["player_id"], t["season"])]),
             highlight=pd.Series(t.index == 0))
    st.caption("Closest first, under the season being matched. Typical gap = how far apart the two seasons are on a "
               "typical compared stat, in standard deviations; 0 is identical.")
    with st.expander("How seasons are matched"):
        st.markdown(
            f"- **Who is compared:** every qualified season by {metrics.GROUP_NAMES[group]} since 1999 "
            f"({metrics.qualifier_text(group)}). A player is never matched with another of their own seasons.\n"
            f"- **On what:** {SIMILAR_ON[group]}. These exist in every season since 1999; air yards don't, so "
            "they aren't used.\n"
            f"- **Scaling:** each stat is turned into standard deviations from that season's average among qualified "
            f"{metrics.GROUP_NAMES[group]}. A season is judged against its own year, so matches can have different "
            "raw totals when the league was passing or scoring more.\n"
            "- **The distance:** the root mean square of the gaps across those stats, each counting equally. 0 is "
            "identical; 1 means a typical stat is one standard deviation apart. The ten smallest are listed. The "
            "tenth can still be a loose match for an unusual season, so check the gap.\n"
            "- **What it isn't:** a forecast. It says two stat lines stood out from their years in the same way, "
            "not that the players are alike or that what came next will be.")


# one section at a time: only the chosen view's data is loaded
views = {"Situations": situation_splits}
if group:
    views = {"Passing map": passing_map, **views, **({} if group == "QB" else {"Receiving usage": usage}),
             "Similar seasons": similar}
ui.section(f"Inside the {season} season", "regular season")
view = "Situations"
if len(views) > 1:
    view = st.segmented_control("Show", list(views), required=True, key=f"pl_view_{pid}",
                                default="Situations" if season < passingmap.FIRST_SEASON else "Passing map")
views[view]()

ui.section("Career", "regular season · rates are season totals over season totals")
career = mine.sort_values("season", ascending=False).set_index("season", drop=False)
ui.table(career, [Col("season", "Season", "d", left=True), Col("teams", "Team", left=True),
                  Col("games", "G", ".0f")] + CAREER_COLS[career_grp]
         + [Col("total_epa", "Total EPA", ".1f"), Col("epa_per_play", "EPA/play", ".3f")],
         links=pd.Series({y: ui.link("player", player=pid, season=y) for y in career.index}),
         highlight=pd.Series(career.index == season, index=career.index))
