"""What the Kickers, Punters and Returners pages share: a season's leaderboard and one player's page.

Each page is a Kind, the words and columns that differ, passed to show(). The Defenders page asks and
says too much of its own to be one, but draws a player from the same steps, from not_found() to
since_1999(). Compare reads the same prepared seasons. A rate never appears without the volume behind it.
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
        not_found(asked, k.what)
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


# --- the steps of one player's page, which the Defenders page takes too ------------------------------

def not_found(asked: str, what: str) -> None:
    """Above the leaderboard, why a link to a player doesn't open one."""
    offence = season_table()
    other = offence[offence["player_id"] == asked]
    if len(other):
        ui.note(f"**{other.iloc[0]['player_name']} has no regular-season {what}.** "
                f"[Open the Player page](player?player={asked}) for passing, rushing and receiving.")
    else:
        # only show the id back if it looks like one; never echo arbitrary URL text
        shown = f"id {asked}" if re.fullmatch(r"[\w-]{1,20}", asked, re.ASCII) else "the id in the link"
        st.warning(f"No player with {shown} has regular-season {what} since 1999. Here is the leaderboard instead.")


def choose_season(boxes, page: str, one: str, what: str, mine: pd.DataFrame, people: Callable) -> int | None:
    """The pickers for another player and another season, filled from the address; `people` gives a season's
    names. None when the address names a season the player isn't in: a note then lists the ones there are."""
    pid, have = mine.iloc[0]["player_id"], [int(y) for y in mine["season"].unique()]
    want = number("season")
    no_data = want is not None and want not in have
    season = boxes[1].selectbox("Season", have, index=None if no_data else have.index(want) if want else 0,
                                key=f"{page}_year_{pid}", placeholder="choose one")
    listing = season or want
    picker = people(listing)
    chosen = boxes[0].selectbox(f"Find a {one}", list(picker), index=list(picker).index(pid) if pid in picker else None,
                                format_func=picker.get, placeholder=f"type a name from {listing}", key=f"{page}_pick_{pid}_{listing}")
    if chosen and chosen != pid:
        ui.go(player=chosen, season=listing)
    if season is None:
        ui.note(f"**{mine.iloc[0]['player_name']} has no regular-season {what} in {want}.** "
                f"Seasons with {what.removeprefix('defensive ')}: "
                + " · ".join(f"[{y}]({ui.link(page, player=pid, season=y)})" for y in have))
    return season


def header(row: pd.Series, group: str, counted: str) -> None:
    """Name, number, team, position and games; `counted` says which games those are."""
    info, games = teams_in(int(row["season"])), int(row["games"])
    ui.player_header(
        row["player_name"], row["jersey_number"], row["last_team"],
        info.loc[row["last_team"]] if row["last_team"] in info.index else None,
        f"{defence.position_text(row['position'], group)} · {row['season']} · {games} game{'s' * (games != 1)}{counted}"
        + (f" · played for {row['teams_then'].replace('/', ', then ')}" if "/" in row["teams"] else ""))


def awards_note(pid: str) -> None:
    won = defence.awards_text(award_winners(), pid)
    if won:
        ui.note(f"**Awards since 1999:** {won}")


def offence_link(pid: str) -> str:
    """A sentence to end a note with, for someone who also has a page for offence."""
    return (f" [Passing, rushing and receiving](player?player={pid}) are on the Player page."
            if (season_table()["player_id"] == pid).any() else "")


def peer(row: pd.Series, ref: pd.DataFrame, s: finder.Stat, label: str) -> tuple:
    """One line of ui.peers: the player's value among the qualified ones."""
    p = defence.percentile(row, s, ref)
    # under a rate's minimum the value is printed but not placed among the others
    return (label, defence.text(s, row[s.key]), float("nan") if pd.isna(p) else float(row[s.key]), p, defence.judged(ref, s),
            s.better > 0)


def week_by_week(log: pd.DataFrame, row: pd.Series, ref: pd.DataFrame, everyone: pd.DataFrame, main: finder.Stat, behind: str,
                 what: str, graphic: dict, at_zero: str = "") -> None:
    """The player's running total over the qualified players', the season's best of them named. `at_zero` is
    said instead of drawing a flat line."""
    pid = row["player_id"]
    names = everyone.drop_duplicates("player_id").set_index("player_id")["player_name"].to_dict()
    run = defence.running(log, int(row["season"]), [*ref["player_id"], pid], main.key, names) if len(log) else log
    played = len(run) and pid in set(run["id"])
    ui.section("Week by week", f"running {defence.lower(main).removeprefix('kicking ')}{behind}",
               graphic=ui.graphic(**graphic, t="trend") if played and row[main.key] else "")
    if not played:
        ui.note(f"No game-by-game {what} are loaded for this season.")
    elif at_zero and not row[main.key]:
        ui.note(at_zero)
    else:
        last = int(run["week"].max())
        best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
        st.altair_chart(charts.cumulative(run, [pid, *best], last, main.label.removeprefix("Kicking ").capitalize(), 300,
                                          fmt=main.fmt.lstrip(",")), theme=None, width="stretch")


def game_log(who: str, log: pd.DataFrame, row: pd.Series, cols: list[Col], hint: str = "", note: str = "",
             rows: Callable = lambda d: d) -> None:
    pid, season = row["player_id"], int(row["season"])
    q = finder.Query(who=who, level="game", first=season, last=season, season_type="ALL", player=pid)
    ui.section("Game log", f"W = week, P = playoffs, @ = away · {hint}a row opens its game", graphic=ui.graphic("finder", **q.params()))
    g = defence.game_log(log, pid, season, team_then) if len(log) else log
    if g.empty:
        ui.note("No games to list for this season.")
        return
    ui.table(rows(defence.prepare(g)), [Col("game", "Game", left=True, phone=True), *cols],
             links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))
    if note:
        ui.note(note)


def career(page: str, who: str, mine: pd.DataFrame, season: int, cols: list[Col], hint: str = "") -> None:
    """A row per season, each a link to it, with the open one marked."""
    pid = mine.iloc[0]["player_id"]
    q = finder.Query(who=who, level="season", player=pid)
    ui.section("Career", f"regular season{hint}", graphic=ui.graphic("finder", **q.params()))
    d = mine.drop_duplicates("season").set_index("season", drop=False)
    if "all_games" in d:  # a season has one row here, whatever the kind of return
        d = d.assign(games=d["all_games"])
    ui.table(d, [Col("season", "Season", "d", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"), *cols],
             links=pd.Series({y: ui.link(page, player=pid, season=y) for y in d.index}),
             highlight=pd.Series(d.index == season, index=d.index))


def since_1999(who: str, log: pd.DataFrame, pid: str, total: Callable, more: str = "") -> None:
    """The career added up by the Stat Finder; `total` puts its result into words."""
    found = finder.run(finder.Query(who=who, level="career", player=pid), log) if len(log) else None
    if found and len(found.rows):
        ui.note(f"**Since 1999:** {total(found)} in {found.rows.iloc[0]['games']:,.0f} games.{more}")


def _player(k: Kind, seasons: pd.DataFrame, mine: pd.DataFrame, pid: str) -> None:
    with ui.controls():
        boxes = st.columns([3, 1, 1.5] if len(k.groups) > 1 else [3, 1], vertical_alignment="bottom")
    season = choose_season(boxes, k.page, k.one, k.what, mine,
                           lambda year: defence.labels(seasons[seasons["season"] == year], next(iter(k.groups))))
    if season is None:
        return
    rows = mine[mine["season"] == season].set_index("position_group", drop=False)
    want = st.query_params.get("group")
    # without one in the address, the job the player stands out in
    def standing(g):
        p = defence.percentile(rows.loc[g], defence.group_metrics(g)[0], defence.pool(seasons, season, g))
        return -1 if pd.isna(p) else p
    order = sorted(rows.index, key=standing, reverse=True)
    group = _group(k, boxes[-1], [g for g in k.groups if g in rows.index], want if want in rows.index else order[0],
                   f"{k.page}_kind_{pid}_{season}")
    grouped = {"group": group} if len(k.groups) > 1 else {}
    ui.keep_address(player=pid, season=season, **grouped)

    row, ref = rows.loc[group], defence.pool(seasons, season, group)
    names, rule = defence.GROUP_NAMES[group], defence.RULES[defence.GROUP_RULES[group]]
    header(row, group, f" with a {(k.groups[group].lower() if len(k.groups) > 1 else k.what).removesuffix('s')}")

    def tile(key, sub):
        s = S[key]
        return s.label, defence.text(s, row[key]), defence.rank_text(row, s, ref, group) or sub
    ui.stat_tiles(k.tiles(row, tile))
    awards_note(pid)
    ui.ranks_note(pid, row["player_name"])
    ui.note((f"Ranks are among the {len(ref)} qualified {names} in {season} ({rule})." if row["is_qualified"] else
             f"**Below the qualifier**, so no ranks: {k.volume(row)}.") + offence_link(pid))
    now = seasons[seasons["season"] == season]
    k.middle(row, ref, now[now["position_group"] == group])

    log = all_games(k.table)
    graphic = {"source": k.page.removesuffix("s"), "player": pid, "season": season, **grouped}
    left, right = st.columns([54, 46])
    with left:
        ui.section(f"Against {len(ref)} qualified {names}", f"one tick = one {k.one}, right is better, number = [[percentile]]",
                   graphic=ui.graphic(**graphic))
        ui.peers([peer(row, ref, s, defence.short(s)) for s in defence.group_metrics(group)])
        ui.note(f"**Block = this {k.one}**, blue at or above the middle, orange below. " + k.peer_note
                + ("" if row["is_qualified"] else f" This {k.one} isn't in the group shown."))
    with right:
        week_by_week(log, row, ref, now, S[defence.RUNNING[group]], f", qualified {names} behind", k.what, graphic)
    left, right = st.columns([48, 52])
    with left:
        game_log(k.who, log, row, k.log, note=k.log_note, rows=k.rows)
    with right:
        career(k.page, k.who, mine, season, [Col("games", "G", ".0f", kind="dim"), *k.career], k.career_note)
        since_1999(k.who, log, pid, lambda found: k.total(found.rows.iloc[0]),
                   " Earlier seasons aren't in the data." if mine["season"].min() == 1999 else "")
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
