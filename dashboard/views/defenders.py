"""Defenders: a season's leaderboard by position group, and with ?player=<id>&season= one player's page.

Ranks and percentiles are against qualified players of the same season and position group, so an
edge rusher listed as a linebacker is measured against that year's linebackers.
"""

import re

import pandas as pd
import streamlit as st

import charts
import components as ui
import defence
import finder
from components import Col
from warehouse import all_games, award_winners, data_version, defender_seasons, season_table, team_then, teams_in, teams_then

LEAD = ("Who rushes the passer, makes the tackles and breaks up throws. Linemen (DL), linebackers (LB) and defensive backs "
        "(DB) each get the stats that suit the job, with a [[percentile]] to say how good a number is.")
CREW = "Tackles are counted by each stadium's own crew and some are more generous, so small gaps mean little."
PFR = "Coverage, pressures and missed tackles come from Pro Football Reference through nflverse, since 2018."
OLD_GAMES = "Before 2012 there are no snap counts, so games means games with a recorded stat."
# beside the sorted stat, what a phone shows
PHONE = {"DL": ("sacks", "tackles_for_loss", "tackles"), "LB": ("tackles", "sacks", "tackles_for_loss"),
         "DB": ("interceptions", "passes_defended", "tackles"), "ALL": ("sacks", "tackles", "interceptions")}
TOP = 50


@st.cache_resource(ttl=3600, max_entries=2, show_spinner=False)
def _prepared(version: str) -> pd.DataFrame:
    return defence.prepare(defender_seasons(), teams_then)


def number(name: str) -> int | None:
    v = st.query_params.get(name) or ""
    return int(v) if v.isascii() and v.isdigit() and len(v) == 4 else None


seasons = _prepared(data_version())
if seasons.empty:
    ui.page("Defenders", LEAD)
    st.info("Defensive stats aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()
years = sorted((int(y) for y in seasons["season"].unique()), reverse=True)

asked = st.query_params.get("player") or ""
mine = seasons[seasons["player_id"] == asked].sort_values("season", ascending=False)
if asked and mine.empty:
    offence = season_table()
    other = offence[offence["player_id"] == asked]
    if len(other):
        ui.note(f"**{other.iloc[0]['player_name']} has no regular-season defensive stats.** "
                f"[Open the Player page](player?player={asked}) for passing, rushing and receiving.")
    else:
        # only show the id back if it looks like one; never echo arbitrary URL text
        shown = f"id {asked}" if re.fullmatch(r"[\w-]{1,20}", asked, re.ASCII) else "the id in the link"
        st.warning(f"No player with {shown} has regular-season defensive stats since 1999. Here is the leaderboard instead.")


def leaderboard() -> None:
    top = st.container()
    with ui.controls():
        c = st.columns([1.9, .9, 2.1, 1.5, 1.6, 1.5], vertical_alignment="bottom")
    want = number("season")
    season = c[1].selectbox("Season", years, index=years.index(want) if want in years else 0, key="df_season")
    groups = list(defence.GROUPS)
    start = st.query_params.get("group") if st.query_params.get("group") in groups else "DL"
    group = c[2].segmented_control("Position", groups, default=start, format_func=defence.GROUPS.get, required=True,
                                   key="df_group")
    info = teams_in(season)
    people = defence.everyone(seasons, season, group)
    codes = sorted({t for ts in people["teams"] for t in ts.split("/")}, key=lambda t: info["team_name"].get(t, t))
    want = st.query_params.get("team")
    team = c[3].selectbox("Team", codes, index=codes.index(want) if want in codes else None, placeholder="All teams",
                          format_func=lambda t: info["team_name"].get(t, t), key=f"df_team_{season}")
    stats = defence.group_metrics(group)
    have = defence.group_metrics(group, season)
    by = st.query_params.get("by")
    keys = [s.key for s in have]
    sort = defence.STATS[c[4].selectbox("Sort by", keys, index=keys.index(by) if by in keys else 0,
                                        format_func=lambda k: defence.STATS[k].label, key=f"df_by_{group}_{keys}")]
    who = c[5].segmented_control("Who", ["Qualified", "Everyone"], required=True, key="df_who",
                                 default="Everyone" if st.query_params.get("who") == "everyone" else "Qualified")
    picker = defence.labels(defence.everyone(seasons, season, "ALL"))
    chosen = c[0].selectbox("Find a defender", list(picker), index=None, format_func=picker.get, placeholder="type a name",
                            key=f"df_find_{season}")
    if chosen:
        st.query_params.from_dict({"player": chosen, "season": str(season)})
        st.rerun()
    st.query_params.from_dict({k: v for k, v in {
        "season": str(season), "group": group, "by": sort.key, "team": team,
        "who": "everyone" if who == "Everyone" else None}.items() if v})

    ref = defence.pool(seasons, season, group)
    listed = people if who == "Everyone" else ref
    if team:
        listed = listed[listed["teams"].str.split("/").map(lambda ts: team in ts)]
    table = defence.ranked(listed, sort)
    names = defence.GROUP_NAMES[group]
    with top:
        ui.page("Defenders", LEAD, f"<b>{season}</b> regular season · <b>{len(table)}</b> {names} shown · percentiles compare "
                f"with qualified players in the same group: {defence.RULES['defence']}")
        if by in defence.STATS and by not in keys and not finder.recorded(defence.STATS[by], season):
            ui.note(f"{defence.STATS[by].label}: {defence.missing_text(defence.STATS[by])}, so {season} is sorted by "
                    f"{defence.lower(sort)}.")
    if table.empty:
        ui.note(f"No {names} match" + (f" with at least {defence.minimum_text(sort)} yet." if defence.minimum_text(sort) else
                ". Choose Everyone, or another team."))
        return

    # the leaders, sorted stat first: the page's headline
    lead = []
    for s in [sort, *[s for s in have if s.key != sort.key]][:4]:
        r = defence.ranked(listed, s)
        if r.empty or (s.better > 0 and not r[s.key].max()):
            continue
        first, tied = r.iloc[0], int((r["rank"] == 1).sum())
        lead.append((f"{'Lowest' if s.better < 0 else 'Most'} {defence.lower(s)}",
                     defence.text(s, first[s.key]),
                     f"{tied} players tied" if tied > 1 else f"{first['player_name']}, {first['teams_then']}"))
    ui.hero(lead)

    ui.section("Leaderboard", f"by {defence.lower(sort)} · each cell is the value, then its [[percentile]] · names open the player",
               graphic=ui.graphic("defenders", season=season, group=group, by=sort.key, team=team,
                              who="everyone" if who == "Everyone" else None))
    size = TOP
    if len(table) > TOP:
        with ui.controls("rows"):
            a, b = st.columns([1, 3], vertical_alignment="bottom")
        size = a.segmented_control("Rows", [TOP, len(table)], default=TOP, required=True, key=f"df_rows_{len(table)}",
                                   format_func=lambda n: f"Top {TOP}" if n == TOP else f"All {n}")
        with b:
            ui.percentile_legend()
    else:
        ui.percentile_legend()
    table = table.head(size).set_index("player_id", drop=False)
    pct = defence.percentiles(table, seasons, season, stats)
    order = [sort, *[s for s in stats if s.key != sort.key]]
    phone = [sort.key, *[k for k in PHONE[group] if k != sort.key and k in keys]][:2]
    ui.table(table,
             [Col("player_name", "Player", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim")]
             + ([Col("position", "Pos", lambda p: defence.position_text(p), left=True, kind="dim")] if group == "ALL" else [])
             + [Col(s.key, defence.short(s), s.fmt, phone=s.key in phone) for s in order]
             + ([Col("targets", "Cov tgt", ",.0f", kind="dim")] if group == "DB" else [])
             + [Col("snaps", "Snaps", ",.0f", kind="dim"), Col("games", "G", ".0f", kind="dim")],
             pct=pct, rank=table["rank"],
             links=pd.Series({p: ui.link("defenders", player=p, season=season) for p in table.index}),
             swatches=pd.Series({p: ui.team_swatch(t, info) for p, t in table["team"].items()}), phone_rows=15)

    notes = [f"**Qualified** = {defence.RULES['defence']}, {len(ref)} {names} in {season}.",
             "A higher percentile is always better, and compares a player with that season's qualified "
             + ("players in their own group, not with every defender." if group == "ALL" else f"{names}.")]
    if who == "Everyone":
        notes.append("Percentiles for players below that bar compare them with a group they aren't in.")
    floors = defence.minimums_text(have)
    if floors:
        notes.append(f"**Least to be ranked:** {floors}. Below that there is no percentile, and sorting by it leaves the player out.")
    if defence.unrecorded_text(stats, [season]):
        notes.append(f"– = not recorded in {season}: {defence.unrecorded_text(stats, [season])}.")
    notes.append(CREW)
    if season >= 2018 and group != "ALL":
        notes.append(PFR)
    if season < 2012:
        notes.append(OLD_GAMES)
    if group in ("DL", "LB"):
        notes.append("Edge rushers are listed as linemen one year and linebackers another; each is compared with the group "
                     "listed that season.")
    ui.note(" ".join(notes))
    q = finder.Query(who=defence.FINDER_WHO[group], level="season", sort=sort.key if sort.key in finder.DEFENCE else "",
                     descending=sort.better >= 0)
    ui.note(f"[The same list for every season since 1999]({q.url()[1:]}) in the Stat Finder.")


def player(pid: str) -> None:
    names = mine.iloc[0]["player_name"]
    have = [int(y) for y in mine["season"]]
    want = number("season")
    no_data = want is not None and want not in have
    with ui.controls():
        a, b = st.columns([3, 1], vertical_alignment="bottom")
    season = b.selectbox("Season", have, index=None if no_data else have.index(want) if want else 0, key=f"df_year_{pid}",
                         placeholder="choose one")
    listing = season or want
    picker = defence.labels(defence.everyone(seasons, listing, "ALL"))
    if season:
        picker = {**defence.labels(mine[mine["season"] == season]), **picker}
    chosen = a.selectbox("Find a defender", list(picker), index=list(picker).index(pid) if pid in picker else None,
                         format_func=picker.get, placeholder=f"type a name from {listing}", key=f"df_pick_{pid}_{listing}")
    if chosen and chosen != pid:
        st.query_params.from_dict({"player": chosen, "season": str(listing)})
        st.rerun()
    if season is None:
        ui.note(f"**{names} has no regular-season defensive stats in {want}.** Seasons with stats: "
                + " · ".join(f"[{y}]({ui.link('defenders', player=pid, season=y)})" for y in have))
        return
    st.query_params.from_dict({"player": pid, "season": str(season)})

    row = mine[mine["season"] == season].iloc[0]
    listed = row["position_group"] if pd.notna(row["position_group"]) else None
    group = listed or "ALL"
    info = teams_in(season)
    games = int(row["games"])
    ui.player_header(
        row["player_name"], row["jersey_number"], row["last_team"],
        info.loc[row["last_team"]] if row["last_team"] in info.index else None,
        f"{defence.position_text(row['position'])} · {season} · {games} game{'s' * (games != 1)}"
        + (" with a recorded stat" if season < 2012 else "")
        + (f" · played for {row['teams_then'].replace('/', ', then ')}" if "/" in row["teams"] else ""))

    ref = defence.pool(seasons, season, group) if listed else seasons.iloc[:0]
    main = defence.main_stat(row, ref, group)
    stats = [main, *[s for s in defence.group_metrics(group) if s != main]]
    have_stats = [s for s in stats if finder.recorded(s, season)]

    def tile(s):
        if not finder.recorded(s, season):
            return s.label, "–", defence.missing_text(s)
        if defence.least(s):
            volume = f"{row[s.over[1]]:.0f} {defence.VOLUME[s.over[1]]}"
            return s.label, defence.text(s, row[s.key]), defence.rank_text(row, s, ref, group) or volume
        per = f"{float(row[s.key]) / games:.1f} per game"
        return s.label, defence.text(s, row[s.key]), defence.rank_text(row, s, ref, group) or per
    snaps = ("Snaps", "–", "recorded since 2012") if pd.isna(row["snaps"]) else (
        "Snaps", f"{row['snaps']:,.0f}", f"{row['snap_share']:.0%} of the defence's plays")
    ui.stat_tiles([tile(s) for s in stats[:5]] + [snaps])
    won = defence.awards_text(award_winners(), pid)
    if won:
        ui.note(f"**Awards since 1999:** {won}")
    offence = season_table()
    offence = offence[offence["player_id"] == pid]
    also = f" [Passing, rushing and receiving](player?player={pid}) are on the Player page." if len(offence) else ""
    names_g = defence.GROUP_NAMES[group]
    if not listed:
        ui.note(f"Listed as {defence.position_text(row['position'])}, not as a defender, so there is no group to rank against.{also}")
    elif row["is_qualified"]:
        ui.note(f"Ranks are among the {len(ref)} qualified {names_g} in {season}: {defence.RULES['defence']}. {CREW}{also}")
    else:
        ui.note(f"**Below the qualifier**, so no ranks: a stat in {int(row['stat_games'])} of {int(row['team_games'])} team games, "
                f"and it takes 60%. {CREW}{also}")

    log = all_games("defence")
    left, right = st.columns([54, 46]) if len(ref) else (None, st.container())
    if left is not None:
        with left:
            ui.section(f"Against {len(ref)} qualified {defence.SHORT_NAMES[group]}", "one tick = one player, right is better, number = [[percentile]]",
                       graphic=ui.graphic("defender", player=pid, season=season))
            rows = []
            for s in have_stats:
                p = defence.percentile(row, s, ref)
                # under a rate's minimum the value is printed but not placed among the others
                rows.append((defence.short(s) if len(s.label) > 16 else s.label, defence.text(s, row[s.key]),
                             float("nan") if pd.isna(p) else float(row[s.key]), p, defence.judged(ref, s), s.better > 0))
            ui.peers(rows)
            notes = ["**Block = this player**, blue at or above the middle, orange below."]
            flipped = [defence.short(s) for s in have_stats if s.better < 0]
            if flipped:
                notes.append(f"{', '.join(flipped)}: lower is better, so flipped.")
            floors = defence.minimums_text(have_stats)
            if floors:
                notes.append(f"Least to be ranked: {floors}.")
            if defence.unrecorded_text(stats, [season]):
                notes.append(f"Left out, not recorded in {season}: {defence.unrecorded_text(stats, [season])}.")
            if season >= 2018:
                notes.append(PFR)
            if len(set(mine["position_group"].dropna())) > 1:
                notes.append(f"Listed in more than one group over the years; {season} counts as {names_g}.")
            ui.note(" ".join(notes))
    with right:
        run = defence.running(log, season, [*ref["player_id"], pid], main.key,
                              seasons[seasons["season"] == season].set_index("player_id")["player_name"].to_dict()) \
            if len(log) else log
        drawn = len(run) and pid in set(run["id"]) and row[main.key]
        ui.section("Week by week", f"running {defence.lower(main)}" + (f", qualified {names_g} behind" if len(ref) else ""),
                   graphic=ui.graphic("defender", player=pid, season=season, t="trend") if drawn else "")
        if run.empty or pid not in set(run["id"]):
            ui.note("No game-by-game stats are loaded for this season.")
        elif not row[main.key]:
            ui.note(f"No {defence.lower(main)} in {season}, so there is nothing to add up.")
        else:
            last = int(run["week"].max())
            best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
            st.altair_chart(charts.cumulative(run, [pid, *best], last, main.label, 300, fmt=main.fmt.lstrip(",")),
                            theme=None, width="stretch")

    who = defence.FINDER_WHO[group]
    left, right = st.columns([51, 49])
    with left:
        q = finder.Query(who=who, level="game", first=season, last=season, season_type="ALL", player=pid)
        ui.section("Game log", f"W = week, P = playoffs, @ = away · bar = {defence.lower(main)} · a row opens its game",
                   graphic=ui.graphic("finder", **q.params()))
        g = defence.game_log(log, pid, season, team_then) if len(log) else log
        if g.empty:
            ui.note("No games to list for this season.")
        else:
            cols = [s for s in have_stats if not s.is_rate]
            extra = [Col("targets", "Cov tgt", ".0f"), Col("yards_allowed", "Yds allowed", ".0f")] if group == "DB" and season >= 2018 else []
            ui.table(g, [Col("game", "Game", left=True, phone=True), Col(main.key, defence.short(main), main.fmt, phone=True),
                         Col(main.key, "", kind="bar", phone=True)]
                     + [Col(s.key, defence.short(s), s.fmt, phone=s.key in PHONE[group][:2]) for s in cols if s.key != main.key]
                     + extra + [Col("snap_share", "Snap %", ".0%", kind="dim")] * (season >= 2012),
                     links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))
    with right:
        q = finder.Query(who=who, level="season", player=pid)
        ui.section("Career", "regular season", graphic=ui.graphic("finder", **q.params()))
        career = mine.set_index("season", drop=False)
        shown = stats if group != "ALL" else stats[:6]
        ui.table(career, [Col("season", "Season", "d", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                          Col("position", "Pos", defence.position_text, left=True, kind="dim"),
                          Col("games", "G", ".0f", kind="dim", phone=True)]
                 + [Col(s.key, defence.short(s), s.fmt, phone=s.key in PHONE[group][:2]) for s in shown],
                 links=pd.Series({y: ui.link("defenders", player=pid, season=y) for y in career.index}),
                 highlight=pd.Series(career.index == season, index=career.index))
        if len(log):
            total = finder.run(finder.Query(who=who, level="career", player=pid), log)
            if len(total.rows):
                t = total.rows.iloc[0]
                ui.note(f"**Since 1999:** {', '.join(f'{finder.value_text(s, t[s.key])} {defence.lower(s)}' for s in total.stats if pd.notna(t[s.key]))} "
                        f"in {t['games']:,.0f} games.")
        gone = defence.unrecorded_text(shown, have)
        ui.note(" ".join([f"– = not recorded: {gone}."] * bool(gone) + [OLD_GAMES] * (min(have) < 2012)
                         + (["The first season here is 1999; earlier ones aren't in the data."] if min(have) == 1999 else [])))
    board = ui.link("defenders", season=season, group=group, by=main.key)
    q = finder.Query(who=who, level="game", player=pid)
    ui.note(f"[Back to the {season} {names_g}]({board}) · [Best games since 1999]({q.url()[1:]}) in the Stat Finder")


if mine.empty:
    leaderboard()
else:
    player(asked)
