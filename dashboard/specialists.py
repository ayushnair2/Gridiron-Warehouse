"""What the Kickers, Punters and Returners pages share: a season's leaderboard and one player's page.

Each page is a Kind, the words and columns that differ, passed to show(). Compare reads the same
prepared seasons. A rate never appears without the volume behind it.
"""

import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd
import streamlit as st

import charts
import components as ui
import defence
import finder
import warehouse
from components import Col
from warehouse import all_games, award_winners, data_version, season_table, team_then, teams_in, teams_then

S = defence.STATS


@dataclass(frozen=True)
class Kind:
    page: str                  # its address, and the Studio's source; one player's is the same without the s
    title: str
    one: str                   # "kicker"
    what: str                  # "kicks": what a season must have
    stats_name: str            # "Kicking stats"
    lead: str
    table: str                 # warehouse.all_games()'s name for the games
    who: str                   # the Stat Finder's subject
    groups: dict[str, str]     # defence group -> its word in the page's switch
    hero: dict[str, tuple[str, ...]]
    behind: dict[str, str]     # rate -> the column with the volume it rests on, as text
    board: Callable            # (sort key, group) -> columns after the name and team
    board_notes: Callable      # (season, everyone, qualified) -> notes under the leaderboard
    tiles: Callable            # (row, tile) -> the player's headline figures
    volume: Callable           # row -> "3 field goal attempts in 17 team games, and it takes one per game"
    middle: Callable           # (row, qualified, everyone that season): the pane only this page has
    log: list[Col]
    career: list[Col]
    total: Callable            # career row -> "20 of 25 field goals"
    peer_note: str = ""
    log_note: str = ""
    career_note: str = ""
    rows: Callable = field(default=lambda d: d)  # adds the text columns to seasons or games


@st.cache_resource(ttl=warehouse.TTL, max_entries=5, show_spinner=False)
def _prepared(table: str, version: str) -> pd.DataFrame:
    seasons = {"defence": warehouse.defender_seasons, "kicking": warehouse.kicker_seasons, "punting": warehouse.punter_seasons,
               "return": lambda: defence.by_kind(warehouse.returner_seasons())}[table]()
    return defence.prepare(seasons, teams_then)


def prepared(table: str) -> pd.DataFrame:
    """Every season of a table with its rates. Empty if the snapshot being served predates it."""
    return _prepared(table, data_version()).copy(deep=False)


def number(name: str) -> int | None:
    v = st.query_params.get(name) or ""
    return int(v) if v.isascii() and v.isdigit() and len(v) == 4 else None


def show(k: Kind) -> None:
    """The whole page, from its address."""
    seasons = prepared(k.table)
    if seasons.empty:
        ui.page(k.title, k.lead)
        st.info(f"{k.stats_name} aren't in the data loaded here yet. They arrive with the next weekly update.")
        st.stop()
    seasons = k.rows(seasons)
    asked = st.query_params.get("player") or ""
    mine = seasons[seasons["player_id"] == asked].sort_values("season", ascending=False)
    if len(mine):
        return _player(k, seasons, mine, asked)
    if asked:
        offence = season_table()
        other = offence[offence["player_id"] == asked]
        if len(other):
            ui.note(f"**{other.iloc[0]['player_name']} has no regular-season {k.what}.** "
                    f"[Open the Player page](player?player={asked}) for passing, rushing and receiving.")
        else:
            # only show the id back if it looks like one; never echo arbitrary URL text
            shown = f"id {asked}" if re.fullmatch(r"[\w-]{1,20}", asked, re.ASCII) else "the id in the link"
            st.warning(f"No player with {shown} has regular-season {k.what} since 1999. Here is the leaderboard instead.")
    _leaderboard(k, seasons)


def _group(k: Kind, box, have: list[str], start: str, key: str) -> str:
    """The page's switch between groups, where there is more than one to choose from."""
    if len(have) == 1:
        return have[0]
    return box.segmented_control("Kind", have, default=start, format_func=k.groups.get, required=True, key=key)


def _leaderboard(k: Kind, seasons: pd.DataFrame) -> None:
    years = sorted((int(y) for y in seasons["season"].unique()), reverse=True)
    top, groups = st.container(), list(k.groups)
    with ui.controls():
        several = [1.9] * (len(groups) > 1)
        c = st.columns([2, .9, *several, 1.6, 1.8, 1.5], vertical_alignment="bottom")
    want = number("season")
    season = c[1].selectbox("Season", years, index=years.index(want) if want in years else 0, key=f"{k.page}_season")
    want = st.query_params.get("group")
    group = _group(k, c[2], groups, want if want in groups else groups[0], f"{k.page}_group")
    stats = defence.group_metrics(group)
    info = teams_in(season)
    people = defence.everyone(seasons, season, group)
    codes = sorted({t for ts in people["teams"] for t in ts.split("/")}, key=lambda t: info["team_name"].get(t, t))
    want = st.query_params.get("team")
    team = c[-3].selectbox("Team", codes, index=codes.index(want) if want in codes else None, placeholder="All teams",
                           format_func=lambda t: info["team_name"].get(t, t), key=f"{k.page}_team_{season}")
    keys, by = [s.key for s in stats], st.query_params.get("by")
    sort = S[c[-2].selectbox("Sort by", keys, index=keys.index(by) if by in keys else 0,
                             format_func=lambda x: S[x].label, key=f"{k.page}_by_{group}")]
    who = c[-1].segmented_control("Who", ["Qualified", "Everyone"], required=True, key=f"{k.page}_who",
                                  default="Everyone" if st.query_params.get("who") == "everyone" else "Qualified")
    picker = defence.labels(people, group)
    chosen = c[0].selectbox(f"Find a {k.one}", list(picker), index=None, format_func=picker.get, placeholder="type a name",
                            key=f"{k.page}_find_{season}_{group}")
    grouped = {"group": group} if len(groups) > 1 else {}
    if chosen:
        ui.go(player=chosen, season=season, **grouped)
    ui.keep_address(season=season, **grouped, by=sort.key, team=team, who="everyone" if who == "Everyone" else None)

    ref = defence.pool(seasons, season, group)
    listed = people if who == "Everyone" else ref
    if team:
        listed = listed[listed["teams"].str.split("/").map(lambda ts: team in ts)]
    table = defence.ranked(listed, sort)
    names, rule = defence.GROUP_NAMES[group], defence.RULES[defence.GROUP_RULES[group]]
    with top:
        ui.page(k.title, k.lead, f"<b>{season}</b> regular season · <b>{len(table)}</b> {names} shown · percentiles compare with "
                f"the <b>{len(ref)}</b> qualified ({rule})")
    unranked = len(listed) - len(table)
    if table.empty:
        ui.note(f"No {names} match" + (f" with at least {defence.minimum_text(sort)}." if defence.minimum_text(sort) else
                ". Choose Everyone, or another team."))
        return

    lead = []
    for s in [sort, *[S[x] for x in k.hero[group] if x != sort.key]][:4]:
        r = defence.ranked(listed, s)
        if r.empty or not r[s.key].max():
            continue
        first, tied = r.iloc[0], int((r["rank"] == 1).sum())
        behind = f" ({first[k.behind[s.key]]})" if s.key in k.behind else ""
        label = s.label if s.peak else f"{'Lowest' if s.better < 0 else 'Best' if s.is_rate else 'Most'} {defence.lower(s)}"
        lead.append((label, defence.text(s, first[s.key]) + "%" * s.label.endswith("%"),
                     f"{tied} {names} tied" if tied > 1 else f"{first['player_name']}, {first['teams_then']}{behind}"))
    ui.hero(lead)

    ui.section("Leaderboard", f"by {defence.lower(sort)} · each cell is the value, then its [[percentile]] · names open the {k.one}",
               graphic=ui.graphic(k.page, season=season, by=sort.key, team=team,
                                  who="everyone" if who == "Everyone" else None, **grouped))
    ui.percentile_legend()
    table = table.set_index("player_id", drop=False)
    ui.table(table, [Col("player_name", "Player", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                     *k.board(sort.key, group), Col("games", "G", ".0f", kind="dim")],
             pct=defence.percentiles(table, seasons, season, stats), rank=table["rank"],
             links=pd.Series({p: ui.link(k.page, player=p, season=season, **grouped) for p in table.index}),
             swatches=pd.Series({p: ui.team_swatch(t, info) for p, t in table["team"].items()}), phone_rows=15)
    for note in k.board_notes(f"**Qualified** = {rule}, {len(ref)} {names} in {season}.", who == "Everyone"):
        ui.note(note)
    if unranked:
        ui.note(f"**{unranked} more** had fewer than {defence.minimum_text(sort)}, too little to rank by {defence.lower(sort)}. Sort by a total to see them.")
    q = finder.Query(who=k.who, level="season", sort=sort.key if sort.key in finder.WHO[k.who].stats else "", descending=sort.better >= 0)
    ui.note(f"[The same list for every season since 1999]({q.url()[1:]}) in the Stat Finder.")


def _player(k: Kind, seasons: pd.DataFrame, mine: pd.DataFrame, pid: str) -> None:
    name = mine.iloc[0]["player_name"]
    have = [int(y) for y in mine["season"].unique()]
    want = number("season")
    no_data = want is not None and want not in have
    with ui.controls():
        a, b, *c = st.columns([3, 1, 1.5] if len(k.groups) > 1 else [3, 1], vertical_alignment="bottom")
    season = b.selectbox("Season", have, index=None if no_data else have.index(want) if want else 0, key=f"{k.page}_year_{pid}",
                         placeholder="choose one")
    listing = season or want
    now = seasons[seasons["season"] == listing]
    picker = defence.labels(now, next(iter(k.groups)))
    chosen = a.selectbox(f"Find a {k.one}", list(picker), index=list(picker).index(pid) if pid in picker else None,
                         format_func=picker.get, placeholder=f"type a name from {listing}", key=f"{k.page}_pick_{pid}_{listing}")
    if chosen and chosen != pid:
        ui.go(player=chosen, season=listing)
    if season is None:
        ui.note(f"**{name} has no regular-season {k.what} in {want}.** Seasons with {k.what}: "
                + " · ".join(f"[{y}]({ui.link(k.page, player=pid, season=y)})" for y in have))
        return
    rows = mine[mine["season"] == season].set_index("position_group", drop=False)
    want = st.query_params.get("group")
    # without one in the address, the job the player stands out in
    def standing(g):
        p = defence.percentile(rows.loc[g], defence.group_metrics(g)[0], defence.pool(seasons, season, g))
        return -1 if pd.isna(p) else p
    order = sorted(rows.index, key=standing, reverse=True)
    group = _group(k, c[0] if c else None, [g for g in k.groups if g in rows.index], want if want in rows.index else order[0],
                   f"{k.page}_kind_{pid}_{season}")
    grouped = {"group": group} if len(k.groups) > 1 else {}
    ui.keep_address(player=pid, season=season, **grouped)

    row = rows.loc[group]
    info, games = teams_in(season), int(row["games"])
    ui.player_header(
        row["player_name"], row["jersey_number"], row["last_team"],
        info.loc[row["last_team"]] if row["last_team"] in info.index else None,
        f"{defence.position_text(row['position'], group)} · {season} · {games} game{'s' * (games != 1)} with a "
        f"{(k.groups[group].lower() if len(k.groups) > 1 else k.what).removesuffix('s')}"
        + (f" · played for {row['teams_then'].replace('/', ', then ')}" if "/" in row["teams"] else ""))
    ref = defence.pool(seasons, season, group)
    names, rule = defence.GROUP_NAMES[group], defence.RULES[defence.GROUP_RULES[group]]

    def tile(key, sub):
        s = S[key]
        return s.label, defence.text(s, row[key]), defence.rank_text(row, s, ref, group) or sub
    ui.stat_tiles(k.tiles(row, tile))
    won = defence.awards_text(award_winners(), pid)
    if won:
        ui.note(f"**Awards since 1999:** {won}")
    offence = season_table()
    also = (f" [Passing, rushing and receiving](player?player={pid}) are on the Player page."
            if (offence["player_id"] == pid).any() else "")
    ui.note((f"Ranks are among the {len(ref)} qualified {names} in {season} ({rule})." if row["is_qualified"] else
             f"**Below the qualifier**, so no ranks: {k.volume(row)}.") + also)
    k.middle(row, ref, seasons[(seasons["season"] == season) & (seasons["position_group"] == group)])

    log = all_games(k.table)
    main = S[defence.RUNNING[group]]
    left, right = st.columns([54, 46])
    with left:
        ui.section(f"Against {len(ref)} qualified {names}", f"one tick = one {k.one}, right is better, number = [[percentile]]",
                   graphic=ui.graphic(k.page.removesuffix("s"), player=pid, season=season, **grouped))
        peers = []
        for s in defence.group_metrics(group):
            p = defence.percentile(row, s, ref)
            # under a rate's minimum the value is printed but not placed among the others
            peers.append((defence.short(s), defence.text(s, row[s.key]), float("nan") if pd.isna(p) else float(row[s.key]), p,
                          defence.judged(ref, s), s.better > 0))
        ui.peers(peers)
        ui.note(f"**Block = this {k.one}**, blue at or above the middle, orange below. " + k.peer_note
                + ("" if row["is_qualified"] else f" This {k.one} isn't in the group shown."))
    with right:
        run = defence.running(log, season, [*ref["player_id"], pid], main.key,
                              now.drop_duplicates("player_id").set_index("player_id")["player_name"].to_dict()) if len(log) else log
        drawn = len(run) and pid in set(run["id"]) and row[main.key]
        ui.section("Week by week", f"running {defence.lower(main).removeprefix('kicking ')}, qualified {names} behind",
                   graphic=ui.graphic(k.page.removesuffix("s"), player=pid, season=season, **grouped, t="trend") if drawn else "")
        if run.empty or pid not in set(run["id"]):
            ui.note(f"No game-by-game {k.what} are loaded for this season.")
        else:
            last = int(run["week"].max())
            best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
            st.altair_chart(charts.cumulative(run, [pid, *best], last, main.label.removeprefix("Kicking ").capitalize(), 300),
                            theme=None, width="stretch")

    left, right = st.columns([48, 52])
    with left:
        q = finder.Query(who=k.who, level="game", first=season, last=season, season_type="ALL", player=pid)
        ui.section("Game log", "W = week, P = playoffs, @ = away · a row opens its game", graphic=ui.graphic("finder", **q.params()))
        g = defence.game_log(log, pid, season, team_then) if len(log) else log
        if g.empty:
            ui.note("No games to list for this season.")
        else:
            ui.table(k.rows(defence.prepare(g)), [Col("game", "Game", left=True, phone=True), *k.log],
                     links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))
            if k.log_note:
                ui.note(k.log_note)
    with right:
        q = finder.Query(who=k.who, level="season", player=pid)
        ui.section("Career", f"regular season{k.career_note}", graphic=ui.graphic("finder", **q.params()))
        career = mine.drop_duplicates("season").set_index("season", drop=False)
        if "all_games" in career:  # a season has one row here, whatever the kind of return
            career = career.assign(games=career["all_games"])
        ui.table(career, [Col("season", "Season", "d", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                          Col("games", "G", ".0f", kind="dim"), *k.career],
                 links=pd.Series({y: ui.link(k.page, player=pid, season=y) for y in career.index}),
                 highlight=pd.Series(career.index == season, index=career.index))
        if len(log):
            t = finder.run(finder.Query(who=k.who, level="career", player=pid), log).rows
            if len(t):
                ui.note(f"**Since 1999:** {k.total(t.iloc[0])} in {t.iloc[0]['games']:,.0f} games."
                        + (" Earlier seasons aren't in the data." if min(have) == 1999 else ""))
    q = finder.Query(who=k.who, level="game", player=pid)
    ui.note(f"[Back to the {season} {names}]({ui.link(k.page, season=season, **grouped)}) · "
            f"[Best games since 1999]({q.url()[1:]}) in the Stat Finder")


def beside_league(rows: list[dict], first: str, count: str, count_fmt="", gap: str = "sign", rank: bool = True) -> None:
    """A player's share of something in each row beside the league's, on one 0-100% scale. Rows have
    name, made, pct, league and rank."""
    d = pd.DataFrame(rows)
    d["bar"], d["gap"] = d["pct"] / 100, d["pct"] - d["league"]
    ui.table(d, [Col("name", first, left=True, phone=True), Col("made", count, count_fmt, phone=True), Col("pct", "%", ".1f", phone=True),
                 Col("bar", "", kind="bar", full=1), Col("league", "League %", ".1f", kind="dim"),
                 Col("gap", "Vs league", "+.1f", kind=gap, phone=True)] + [Col("rank", "Rank", kind="dim")] * rank)
