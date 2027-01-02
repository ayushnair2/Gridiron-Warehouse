"""Defenders: a season's leaderboard by position group, and with ?player=<id>&season= one player's page.

Ranks and percentiles are against qualified players of the same season and position group, so an
edge rusher listed as a linebacker is measured against that year's linebackers.
"""

import pandas as pd
import streamlit as st

import components as ui
import defence
import finder
import specialists
from components import Col
from specialists import number, prepared
from warehouse import all_games, teams_in

LEAD = ("Who rushes the passer, makes the tackles and breaks up throws. Linemen (DL), linebackers (LB) and defensive backs "
        "(DB) each get the stats that suit the job, with a [[percentile]] to say how good a number is.")
CREW = "Tackles are counted by each stadium's own crew and some are more generous, so small gaps mean little."
PFR = "Coverage, pressures and missed tackles come from Pro Football Reference through nflverse, since 2018."
OLD_GAMES = "Before 2012 there are no snap counts, so games means games with a recorded stat."
# beside the sorted stat, what a phone shows
PHONE = {"DL": ("sacks", "tackles_for_loss", "tackles"), "LB": ("tackles", "sacks", "tackles_for_loss"),
         "DB": ("interceptions", "passes_defended", "tackles"), "ALL": ("sacks", "tackles", "interceptions")}
TOP = 50


seasons = prepared("defence")
if seasons.empty:
    ui.page("Defenders", LEAD)
    st.info("Defensive stats aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()
years = sorted((int(y) for y in seasons["season"].unique()), reverse=True)

asked = st.query_params.get("player") or ""
mine = seasons[seasons["player_id"] == asked].sort_values("season", ascending=False)
if asked and mine.empty:
    specialists.not_found(asked, "defensive stats")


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
        ui.go(player=chosen, season=season)
    ui.keep_address(season=season, group=group, by=sort.key, team=team, who="everyone" if who == "Everyone" else None)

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
    def people(year):  # with the player, who can be out of the list: some seasons have them on offence
        return {**defence.labels(mine[mine["season"] == year]), **defence.labels(defence.everyone(seasons, year, "ALL"))}
    with ui.controls():
        boxes = st.columns([3, 1], vertical_alignment="bottom")
    season = specialists.choose_season(boxes, "defenders", "defender", "defensive stats", mine, people)
    if season is None:
        return
    ui.keep_address(player=pid, season=season)

    row = mine[mine["season"] == season].iloc[0]
    listed = pd.notna(row["position_group"])
    group = row["position_group"] if listed else "ALL"
    ref = defence.pool(seasons, season, group) if listed else seasons.iloc[:0]
    main = defence.main_stat(row, ref, group)
    stats = [main, *[s for s in defence.group_metrics(group) if s != main]]
    have_stats = [s for s in stats if finder.recorded(s, season)]

    specialists.header(row, group, " with a recorded stat" if season < 2012 else "")
    snaps = ("Snaps", "–", "recorded since 2012") if pd.isna(row["snaps"]) else (
        "Snaps", f"{row['snaps']:,.0f}", f"{row['snap_share']:.0%} of the defence's plays")
    ui.stat_tiles([tile(s, row, ref, group) for s in stats[:5]] + [snaps])
    specialists.awards_note(pid)
    ui.ranks_note(pid, row["player_name"])
    ui.note(standing(row, ref, group, listed) + specialists.offence_link(pid))

    log, names, who = all_games("defence"), defence.GROUP_NAMES[group], defence.FINDER_WHO[group]
    graphic = {"source": "defender", "player": pid, "season": season}
    left, right = st.columns([54, 46]) if len(ref) else (None, st.container())
    if left:
        with left:
            ui.section(f"Against {len(ref)} qualified {defence.SHORT_NAMES[group]}",
                       "one tick = one player, right is better, number = [[percentile]]", graphic=ui.graphic(**graphic))
            ui.peers([specialists.peer(row, ref, s, defence.short(s) if len(s.label) > 16 else s.label) for s in have_stats])
            ui.note(peer_notes(stats, have_stats, season, names))
    with right:
        specialists.week_by_week(log, row, ref, seasons[seasons["season"] == season], main,
                                 f", qualified {names} behind" if len(ref) else "", "stats", graphic,
                                 at_zero=f"No {defence.lower(main)} in {season}, so there is nothing to add up.")

    def cols(some):
        return [Col(s.key, defence.short(s), s.fmt, phone=s.key in PHONE[group][:2]) for s in some]
    left, right = st.columns([51, 49])
    with left:
        specialists.game_log(
            who, log, row, hint=f"bar = {defence.lower(main)} · ",
            cols=[Col(main.key, defence.short(main), main.fmt, phone=True), Col(main.key, "", kind="bar", phone=True)]
            + cols(s for s in have_stats if not s.is_rate and s != main)
            + [Col("targets", "Cov tgt", ".0f"), Col("yards_allowed", "Yds allowed", ".0f")] * (group == "DB" and season >= 2018)
            + [Col("snap_share", "Snap %", ".0%", kind="dim")] * (season >= 2012))
    with right:
        shown = stats if listed else stats[:6]
        specialists.career("defenders", who, mine, season, [Col("position", "Pos", defence.position_text, left=True, kind="dim"),
                                                            Col("games", "G", ".0f", kind="dim", phone=True), *cols(shown)])
        specialists.since_1999(who, log, pid, lambda found: ", ".join(
            f"{finder.value_text(s, v)} {defence.lower(s)}" for s in found.stats if pd.notna(v := found.rows.iloc[0][s.key])))
        first, gone = int(mine["season"].min()), defence.unrecorded_text(shown, list(mine["season"]))
        ui.note(" ".join([f"– = not recorded: {gone}."] * bool(gone) + [OLD_GAMES] * (first < 2012)
                         + ["The first season here is 1999; earlier ones aren't in the data."] * (first == 1999)))
    q = finder.Query(who=who, level="game", player=pid)
    ui.note(f"[Back to the {season} {names}]({ui.link('defenders', season=season, group=group, by=main.key)}) · "
            f"[Best games since 1999]({q.url()[1:]}) in the Stat Finder")


def tile(s: finder.Stat, row: pd.Series, ref: pd.DataFrame, group: str) -> tuple[str, str, str]:
    """A headline figure over its rank or, without one, what says how much it means: the volume behind a rate,
    a count per game."""
    if not finder.recorded(s, row["season"]):
        return s.label, "–", defence.missing_text(s)
    about = (f"{row[s.over[1]]:.0f} {defence.VOLUME[s.over[1]]}" if defence.least(s) else
             f"{float(row[s.key]) / int(row['games']):.1f} per game")
    return s.label, defence.text(s, row[s.key]), defence.rank_text(row, s, ref, group) or about


def standing(row: pd.Series, ref: pd.DataFrame, group: str, listed: bool) -> str:
    """Who the player is ranked against, or why nobody."""
    if not listed:
        return f"Listed as {defence.position_text(row['position'])}, not as a defender, so there is no group to rank against."
    if row["is_qualified"]:
        return f"Ranks are among the {len(ref)} qualified {defence.GROUP_NAMES[group]} in {row['season']}: {defence.RULES['defence']}. {CREW}"
    return (f"**Below the qualifier**, so no ranks: a stat in {int(row['stat_games'])} of {int(row['team_games'])} team games, "
            f"and it takes 60%. {CREW}")


def peer_notes(stats: list[finder.Stat], have_stats: list[finder.Stat], season: int, names: str) -> str:
    notes = ["**Block = this player**, blue at or above the middle, orange below."]
    flipped = [defence.short(s) for s in have_stats if s.better < 0]
    if flipped:
        notes.append(f"{', '.join(flipped)}: lower is better, so flipped.")
    floors = defence.minimums_text(have_stats)
    if floors:
        notes.append(f"Least to be ranked: {floors}.")
    gone = defence.unrecorded_text(stats, [season])
    if gone:
        notes.append(f"Left out, not recorded in {season}: {gone}.")
    if season >= 2018:
        notes.append(PFR)
    if len(set(mine["position_group"].dropna())) > 1:
        notes.append(f"Listed in more than one group over the years; {season} counts as {names}.")
    return " ".join(notes)


if mine.empty:
    leaderboard()
else:
    player(asked)
