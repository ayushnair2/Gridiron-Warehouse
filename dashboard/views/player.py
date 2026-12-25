"""One player: header, season stats, percentiles, game-by-game EPA, career and projection.

Everything is keyed on player_id; the URL carries ?player=<id>&season=<year>, so a
page can be shared or opened from any leaderboard link.
"""

import re

import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
import passingmap
import situations
from components import Col
from warehouse import (game_log, latest_snapshot, passing_zones, player_weeks, receiver_usage, season_table, similar_seasons,
                       snapshot_caption, splits, team_then, teams_in)

ROLLING = 4

seasons = season_table()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
index = metrics.player_index(seasons)
# the header has the team of the season shown, so a team here only tells namesakes apart
names = index["player_name"] + " · " + index["position"].fillna("?")
shared = names.duplicated(keep=False)
names[shared] += " · last with " + index.loc[shared, "last_team_then"] + " " + index.loc[shared, "season"].astype(str)
names = names.where(~names.duplicated(keep=False), index["label"]).to_dict()

requested = st.query_params.get("player")
options = index.index.tolist()
with ui.controls():
    search, season_box = st.columns([3, 1], vertical_alignment="bottom")
with search:
    pid = st.selectbox("Find a player", options,
                       index=options.index(requested) if requested in index.index else None,
                       format_func=names.get, placeholder="type a name",
                       key="player_search")
if requested and requested not in index.index:
    # only show the id back if it looks like one; never echo arbitrary URL text
    shown = requested if re.fullmatch(r"[\w-]{1,20}", requested) else "in the link"
    st.warning(f"No player with id {shown} has regular-season games in the warehouse.")
if pid is None:
    ui.page("Player", "One player's season in full: how it ranks, where the throws go, every game, and seasons "
            "like it. Type a name above, or start with one of these.")
    now = seasons[seasons["season"] == seasons["season"].max()]
    ui.section(f"{seasons['season'].max()}'s leaders", "most [[total EPA|epa]] at each position")
    best = now.sort_values("total_epa", ascending=False).drop_duplicates("group").dropna(subset=["group"]).set_index("player_id")
    ui.table(best, [Col("player_name", "Player", left=True), Col("position", "Position", left=True), Col("teams_then", "Team", left=True),
                    Col("total_epa", "Total EPA", ".1f")],
             links=pd.Series({p: ui.link("player", player=p, season=y) for p, y in best["season"].items()}))
    st.stop()

mine = seasons[seasons["player_id"] == pid].sort_values("season", ascending=False)
years = mine["season"].tolist()
default_year = {str(y): y for y in years}.get(st.query_params.get("season"), years[0])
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
        + (f" · played for {row['teams_then'].replace('/', ', then ')}" if moved else ""))
ui.player_header(row["player_name"], row["jersey_number"], row["last_team_then"], team_row, meta,
                 ui.link("teams", team=row["last_team"], season=season) if team_row is not None else "")

ref = metrics.comparison_group(seasons, season, group) if group else pd.DataFrame()
# the latest season is the only one that can be unfinished, and has had 17 games since 2021
in_progress = season == seasons["season"].max() and seasons.loc[seasons["season"] == season, "team_games"].max() < 17


def n(v, fmt=",.0f"):
    return "–" if pd.isna(v) else format(v, fmt)


def rk(column, higher=True):
    return metrics.rank_text(row, column, ref, group, higher) if group else ""


def tiles(r: pd.Series, grp: str | None) -> list[tuple[str, str, str]]:
    epa = ("Total EPA", n(r["total_epa"], ".1f"), rk("total_epa") or f"{n(r['epa_per_play'], '+.3f')} per play")
    if grp == "QB":
        return [
            ("Pass yards", n(r["passing_yards"]), rk("passing_yards") or f"{n(r['pass_yds_pg'], '.1f')} per game"),
            ("Pass TD", n(r["passing_tds"]), rk("passing_tds") or f"{n(r['interceptions'])} INT"),
            ("EPA / dropback", n(r["epa_per_dropback"], "+.3f"), rk("epa_per_dropback") or f"{n(r['dropbacks'])} dropbacks"),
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
            ("EPA / target", n(r["rec_epa_per_target"], "+.3f"), rk("rec_epa_per_target") or "receiving only"),
        ]
    return [("Games", n(r["games"]), ""), epa,
            ("Scrimmage yards", n(r["rushing_yards"] + r["receiving_yards"]), "")]


ui.stat_tiles(tiles(row, group))
if group and not ref.empty:
    ui.note(f"Ranks are among the {len(ref)} [[qualified]] {metrics.GROUP_NAMES[group]} in {season} "
            f"({metrics.qualifier_text(group)}, the NFL standard)."
            + ("" if row["qualified"] else " This player is below that bar, so no ranks are shown."))

log = game_log(pid, season)


def played(volume: str, yards: str) -> bool:
    """Whether the player has any of this kind of play in the season; a lateral gives yards alone."""
    return bool((log[volume] > 0).any() or (log[yards] != 0).any())


kinds = [] if log.empty else [k for k, volume, yards in [
    ("passing", "dropbacks", "passing_yards"), ("rushing", "carries", "rushing_yards"),
    ("receiving", "targets", "receiving_yards")] if played(volume, yards)]


def games_pane():
    ui.section("Game log", "W = week, P = playoffs, @ = away · bar = [[EPA]] in the game · a row opens its game")
    if log.empty:
        ui.note("No games for this season.")
    else:
        g = log.copy()
        post = (g["season_type"] == "POST").cumsum()
        g["wk"] = ["W" + str(w) if t == "REG" else "P" + str(k) for w, t, k in zip(g["week"], g["season_type"], post)]
        # one linked column, padded with no-break spaces so the opponents line up
        g["game"] = [f"{w:<3} ".replace(" ", "\u00a0") + "@" * (v == "@") + team_then(o, season)
                     for w, v, o in zip(g["wk"], g["venue"], g["opponent"])]
        g["rolling"] = g["epa"].rolling(ROLLING, min_periods=1).mean()
        g["cmp"] = [f"{c:.0f}/{d - k:.0f}" for c, d, k in zip(g["completions"], g["dropbacks"], g["sacks"])]
        g["rec"] = [f"{r:.0f}/{t:.0f}" for r, t in zip(g["receptions"], g["targets"])]
        passing = [Col("cmp", "Cmp"), Col("passing_yards", "Yds" if group == "QB" else "PYds", ".0f", phone=group == "QB"),
                   Col("passing_tds", "TD" if group == "QB" else "PTD", ".0f"),
                   Col("interceptions", "INT", ".0f"), Col("sacks", "Sk", ".0f")]
        rushing = [Col("carries", "Car", ".0f"), Col("rushing_yards", "Rush", ".0f", phone=group == "RB"),
                   Col("rushing_tds", "RTD", ".0f")]
        receiving = [Col("rec", "Rec", phone=group in ("WR", "TE")),
                     Col("receiving_yards", "RYds", ".0f", phone=group in ("WR", "TE")), Col("receiving_tds", "RecTD", ".0f")]
        cols = {"passing": passing, "rushing": rushing, "receiving": receiving}
        order = {"QB": ["passing", "rushing", "receiving"], "RB": ["rushing", "receiving", "passing"]}.get(
            group, ["receiving", "rushing", "passing"])
        stats = [c for k in order if k in kinds for c in cols[k]]
        ui.table(g, [Col("game", "Game", left=True, phone=True),
                     Col("epa", "EPA", "+.1f", kind="sign", phone=True), Col("epa", "", kind="div", phone=True),
                     Col("rolling", f"Avg {ROLLING}", "+.1f", kind="dim", term="rolling")] + stats,
                 links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))


left, right = st.columns([54, 46])

with left:
    if group is None:  # no one to rank against, so the games take the space
        games_pane()
        ui.note(f"No comparison group for position {row['position']}: percentiles cover QBs, RBs, WRs and TEs.")
    elif ref.empty:
        ui.section("Percentiles")
        ui.note(f"No qualified {metrics.GROUP_NAMES[group]} in {season} to compare against.")
    else:
        ui.section(f"Against {len(ref)} qualified {metrics.GROUP_NAMES[group]}",
                   "one tick = one player, right is better, number = [[percentile]]")
        keys = metrics.POSITION_METRICS[group]
        pct = metrics.percentiles(mine[mine["season"] == season], ref, keys).iloc[0]
        ui.peers([(metrics.METRICS[k].label, metrics.METRICS[k].fmt_value(row[k]), row[k], pct[k], ref[k],
                   metrics.METRICS[k].higher_is_better) for k in keys])
        col, _ = metrics.QUALIFIER[group]
        status = ("" if row["qualified"] else
                  f" **Below the qualifier** ({n(row[col])} {col} through {int(row['team_games'])} "
                  "team games), so this compares against a group the player isn't in.")
        ui.note("**Block = this player**, blue at or above the middle, orange below."
                + (" INT % and sack % are flipped, so right is always better." if group == "QB" else "") + status)

with right:
    ui.section("Season so far" if in_progress else "Week by week", "running [[total EPA|epa]] by week"
               + (", qualified players at the position behind" if len(ref) else ""))
    weeks = player_weeks(season)
    if weeks.empty or not (weeks["player_id"] == pid).any():
        ui.note("No regular-season games to add up for this season.")
    else:
        last = int(weeks["week"].max())
        ids = ref["player_id"].tolist() if not ref.empty else []
        run = (weeks[weeks["player_id"].isin([*ids, pid])]
               .pivot_table(index="player_id", columns="week", values="epa", aggfunc="sum")
               .reindex(columns=range(1, last + 1)).fillna(0).cumsum(axis=1)
               .rename_axis("id").reset_index().melt("id", var_name="week", value_name="cum"))
        run["week"] = run["week"].astype(int)
        run["name"] = run["id"].map(seasons[seasons["season"] == season].set_index("player_id")["player_name"])
        best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
        st.altair_chart(charts.cumulative(run, [pid, *best], last, "EPA", 300), theme=None, width="stretch")

# season stats by position, for the career table and the similar seasons
career_grp = group or "RB"
CAREER_COLS = {
    "QB": [Col("dropbacks", "DB", ",.0f"), Col("completion_pct", "Cmp %", ".1f"),
           Col("passing_yards", "Pass yds", ",.0f", phone=True), Col("passing_tds", "TD", ".0f"),
           Col("interceptions", "INT", ".0f"), Col("yards_per_attempt", "Y/A", ".2f"),
           Col("epa_per_dropback", "EPA/db", "+.3f"), Col("rushing_yards", "Rush", ",.0f")],
    "RB": [Col("carries", "Car", ",.0f"), Col("rushing_yards", "Rush yds", ",.0f", phone=True),
           Col("yards_per_carry", "Y/C", ".2f"), Col("rushing_tds", "Rush TD", ".0f"),
           Col("receptions", "Rec", ".0f"), Col("receiving_yards", "Rec yds", ",.0f"),
           Col("receiving_tds", "Rec TD", ".0f")],
    "WR": [Col("targets", "Tgt", ".0f"), Col("receptions", "Rec", ".0f"),
           Col("receiving_yards", "Rec yds", ",.0f", phone=True), Col("receiving_tds", "TD", ".0f"),
           Col("catch_rate", "Catch %", ".1f"), Col("yards_per_target", "Y/Tgt", ".2f"),
           Col("rec_epa_per_target", "EPA/tgt", "+.3f")],
}
CAREER_COLS["TE"] = CAREER_COLS["WR"]


def passing_map(slot):
    passingmap.render(passing_zones(season) if season >= passingmap.FIRST_SEASON else pd.DataFrame(),
                      "passer" if group == "QB" else "receiver", pid, season, key=f"pl_shade_{pid}", slot=slot)


def situation_splits(slot):
    situations.render_player(splits(season), pid, season, slot)


def usage(_):
    u = receiver_usage()
    if u.empty:
        ui.note("Receiver usage isn't in the data loaded here yet.")
        return
    own = u[u["player_id"] == pid].sort_values("season", ascending=False).set_index("season", drop=False)
    if own.empty:
        ui.note("No targets in the regular season, so there is no receiving usage to show.")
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
        reading = (f"Ranks are among the {len(peers)} qualified {metrics.GROUP_NAMES[group]} in {season}; "
                   "for depth of target, 1st is the deepest, not the best. " if row["qualified"] else
                   f"No ranks: this season is below the qualifier ({metrics.qualifier_text(group)}). ")
    else:
        reading = f"No targets in {season}. "
    # yards are null for a season with no catches, where they are truly 0
    own["receiving_yards"] = own["receiving_yards"].where(own["receptions"] > 0, 0)
    table, notes = st.columns([68, 32])
    with table:
        ui.section("Every season", "share = this player's part of the team's passes")
        ui.table(own, [Col("season", "Season", "d", left=True, phone=True), Col("games_with_target", "G with tgt", ".0f"),
                       Col("targets", "Tgt", ",.0f"), Col("target_share", "Tgt share", ".1%", phone=True),
                       Col("air_yards_share", "Air share", ".1%"), Col("depth_of_target", "Depth", ".1f", phone=True),
                       Col("receptions", "Rec", ".0f"), Col("receiving_yards", "Rec yds", ",.0f", phone=True)],
                 links=pd.Series({y: ui.link("player", player=pid, season=y) for y in own.index}),
                 highlight=pd.Series(own.index == season, index=own.index))
    with notes:
        ui.section("Reading the usage")
        ui.note(reading)
        ui.note("Shares are of the team's targets and [[air yards]] in the games the player had a target in, "
                "so missed games don't dilute them. Air yards = how far downfield each target was thrown, caught or not."
                + (" – = not recorded before 2006 (air yards and depth of target)." if own["depth_of_target"].isna().any()
                   else ""))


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


def similar(_):
    if not row["qualified"]:
        ui.note(f"Only qualified seasons are matched ({metrics.qualifier_text(group)}), and {season} is below that.")
        return
    m = similar_seasons()
    if m.empty:
        ui.note("Similar seasons aren't in the data loaded here yet.")
        return
    m = m[(m["player_id"] == pid) & (m["season"] == season)].sort_values("similarity_rank")
    if m.empty:
        ui.note(f"No matches computed for {season}.")
        return
    if in_progress:
        ui.note(f"The {season} season is in progress: the comparison uses the season so far, and the "
                "matches will move as games are played.")
    ui.section("Most similar seasons", "closest stat lines since 1999, each against its own year")
    keys = pd.MultiIndex.from_arrays([m["similar_player_id"], m["similar_season"]])
    twins = seasons.set_index(["player_id", "season"], drop=False).reindex(keys).reset_index(drop=True)
    twins["distance"] = m["distance"].to_numpy()
    t = pd.concat([row.to_frame().T.assign(distance=float("nan")), twins.dropna(subset=["player_id"])],
                  ignore_index=True)
    t["who"] = t["player_name"] + " " + t["season"].astype(int).astype(str)
    ui.table(t, [Col("who", "Player-season", left=True, phone=True), Col("distance", "Gap (SD)", ".2f", phone=True, term="gap"),
                 Col("teams_then", "Team", left=True), Col("games", "G", ".0f")] + CAREER_COLS[group],
             links=pd.Series([ui.link("player", player=p, season=int(y)) for p, y in zip(t["player_id"], t["season"])]),
             highlight=pd.Series(t.index == 0))
    ui.note("Closest first, under the season being matched. Gap = how far apart the two seasons are on a "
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
    mapped = {passingmap.NAMES["passer" if group == "QB" else "receiver"]: passing_map}
    rest = {} if group == "QB" else {"Usage": usage}
    # before 2006 there is no map to open on, so it goes last
    views = {**views, **rest, "Similar": similar, **mapped} if season < passingmap.FIRST_SEASON else \
        {**mapped, **views, **rest, "Similar": similar}
ui.section(f"Inside the {season} season", "regular season")
view, slot = "Situations", st
if len(views) > 1:
    first = next(iter(views))
    # the URL names the view unless it is the one the page opens on: ?view=usage, or map
    by_slug = {"map" if v in passingmap.NAMES.values() else v.lower(): v for v in views}
    asked = by_slug.get(st.query_params.get("view"), first)
    with ui.controls("_inside"):
        choose, slot = st.columns([1, 1])
    with choose:
        view = st.segmented_control("Show", list(views), required=True, key=f"pl_view_{pid}", default=asked)
    if view == first:
        st.query_params.pop("view", None)
    else:
        st.query_params["view"] = next(slug for slug, v in by_slug.items() if v == view)
views[view](slot)

# --- games, career, projection ------------------------------------------------------------


def projection_and_career():
    # projection: only for the season the published snapshot covers
    proj = latest_snapshot("PLAYER_PROJECTIONS")
    if not proj.empty and int(proj["SEASON"].iloc[0]) == season:
        p = proj[proj["PLAYER_ID"] == pid]
        ui.section("Rest-of-season projection", snapshot_caption(proj))
        if p.empty:
            ui.note("No projection for this player. Projections cover players with at least two "
                    "games and a regular role (volume floors per position) as of the published week.")
        else:
            p = p.iloc[0]
            held = ui.range_coverage(p["POSITION_GROUP"])

            def proj_tile(label, key, fmt):
                return (f"{label}, projected season", format(p[f"PROJ_{key}_TOTAL"], fmt),
                        f"range {ui.span(*ui.season_range(p, key), fmt)}"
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
            ui.note(so_far + f"**The ranges aim to hold 80% of the time.{measured}** "
                    "The projections assume the player misses no games. "
                    f"Yards, TDs and EPA combine passing, rushing and receiving. {ui.TD_FLOOR_NOTE}")

    ui.section("Career", "regular season · rates are season totals over season totals")
    career = mine.sort_values("season", ascending=False).set_index("season", drop=False)
    ui.table(career, [Col("season", "Season", "d", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                      Col("games", "G", ".0f", kind="dim", phone=True)] + CAREER_COLS[career_grp]
             + [Col("total_epa", "EPA", ".1f", phone=True), Col("epa_per_play", "EPA/play", "+.3f")],
             links=pd.Series({y: ui.link("player", player=pid, season=y) for y in career.index}),
             highlight=pd.Series(career.index == season, index=career.index))


if group is None:  # the game log is already above
    projection_and_career()
elif 2 * len(log) < len(mine) or len(kinds) == 3:  # a short log would leave a hole, a wide one needs the page
    games_pane()
    projection_and_career()
else:
    left, right = st.columns([51, 49])
    with left:
        games_pane()
    with right:
        projection_and_career()
