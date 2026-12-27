"""Kickers: a season's leaderboard, and with ?player=<id>&season= one kicker's page.

A percentage never appears without the kicks behind it, and distance bands with a handful of
attempts are shown but not ranked.
"""

import re

import pandas as pd
import streamlit as st

import charts
import components as ui
import defence
import finder
from components import Col
from warehouse import all_games, award_winners, data_version, kicker_seasons, season_table, team_then, teams_in, teams_then

LEAD = ("Who makes the kicks, and from how far. Every [[field goal %]] sits beside the kicks made and tried, because a "
        "few long attempts can swing it.")
BANDS = {"_under_40": ("Under 40 yards", "<40"), "_40_49": ("40–49 yards", "40–49"), "_50": ("50 yards and up", "50+")}
POINTS_NOTE = "Points depend on how often the offence gets into range, so they say as much about the team."


@st.cache_resource(ttl=3600, max_entries=2, show_spinner=False)
def _prepared(version: str) -> pd.DataFrame:
    d = defence.prepare(kicker_seasons(), teams_then)
    if d.empty:
        return d
    return d.assign(fg=defence.made(d, ""), pat=defence.made(d, "pat"),
                    **{f"fg{b}": defence.made(d, b) for b in BANDS})


def number(name: str) -> int | None:
    v = st.query_params.get(name) or ""
    return int(v) if v.isascii() and v.isdigit() and len(v) == 4 else None


seasons = _prepared(data_version())
if seasons.empty:
    ui.page("Kickers", LEAD)
    st.info("Kicking stats aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()
years = sorted((int(y) for y in seasons["season"].unique()), reverse=True)
stats = defence.group_metrics("K")
S = defence.STATS
MINIMUMS = f"{defence.least(S['fg_pct_40_49'])} kicks ({defence.least(S['fg_pct_50'])} from 50 yards and up)"

asked = st.query_params.get("player") or ""
mine = seasons[seasons["player_id"] == asked].sort_values("season", ascending=False)
if asked and mine.empty:
    offence = season_table()
    other = offence[offence["player_id"] == asked]
    if len(other):
        ui.note(f"**{other.iloc[0]['player_name']} has no regular-season kicks.** "
                f"[Open the Player page](player?player={asked}) for passing, rushing and receiving.")
    else:
        # only show the id back if it looks like one; never echo arbitrary URL text
        shown = f"id {asked}" if re.fullmatch(r"[\w-]{1,20}", asked, re.ASCII) else "the id in the link"
        st.warning(f"No player with {shown} has regular-season kicks since 1999. Here is the leaderboard instead.")


def leaderboard() -> None:
    top = st.container()
    with ui.controls():
        c = st.columns([2, .9, 1.6, 1.8, 1.5], vertical_alignment="bottom")
    want = number("season")
    season = c[1].selectbox("Season", years, index=years.index(want) if want in years else 0, key="kk_season")
    info = teams_in(season)
    people = defence.everyone(seasons, season, "K")
    codes = sorted({t for ts in people["teams"] for t in ts.split("/")}, key=lambda t: info["team_name"].get(t, t))
    want = st.query_params.get("team")
    team = c[2].selectbox("Team", codes, index=codes.index(want) if want in codes else None, placeholder="All teams",
                          format_func=lambda t: info["team_name"].get(t, t), key=f"kk_team_{season}")
    keys, by = [s.key for s in stats], st.query_params.get("by")
    sort = S[c[3].selectbox("Sort by", keys, index=keys.index(by) if by in keys else 0,
                            format_func=lambda k: S[k].label, key="kk_by")]
    who = c[4].segmented_control("Who", ["Qualified", "Everyone"], required=True, key="kk_who",
                                 default="Everyone" if st.query_params.get("who") == "everyone" else "Qualified")
    picker = defence.labels(people, "K")
    chosen = c[0].selectbox("Find a kicker", list(picker), index=None, format_func=picker.get, placeholder="type a name",
                            key=f"kk_find_{season}")
    if chosen:
        st.query_params.from_dict({"player": chosen, "season": str(season)})
        st.rerun()
    st.query_params.from_dict({k: v for k, v in {
        "season": str(season), "by": sort.key, "team": team, "who": "everyone" if who == "Everyone" else None}.items() if v})

    ref = defence.pool(seasons, season, "K")
    listed = people if who == "Everyone" else ref
    if team:
        listed = listed[listed["teams"].str.split("/").map(lambda ts: team in ts)]
    table = defence.ranked(listed, sort)
    with top:
        ui.page("Kickers", LEAD, f"<b>{season}</b> regular season · <b>{len(table)}</b> kickers shown · percentiles compare with "
                f"the <b>{len(ref)}</b> qualified ({defence.RULES['kicking']})")
    if table.empty:
        ui.note("No kickers match" + (f" with at least {defence.minimum_text(sort)}." if defence.minimum_text(sort) else
                ". Choose Everyone, or another team."))
        return

    kicks = {"fg_pct": "fg", "pat_pct": "pat", **{f"fg_pct{b}": f"fg{b}" for b in BANDS}}  # the kicks behind each rate
    lead = []
    for s in [sort, *[S[k] for k in ("fg_pct", "fg_made_50", "fg_long", "points") if k != sort.key]][:4]:
        r = defence.ranked(listed, s)
        if r.empty or not r[s.key].max():
            continue
        first, tied = r.iloc[0], int((r["rank"] == 1).sum())
        behind = f" ({first[kicks[s.key]]})" if s.key in kicks else ""
        label = s.label if s.peak else f"{'Best' if s.is_rate else 'Most'} {defence.lower(s)}"
        lead.append((label, defence.text(s, first[s.key]) + "%" * s.is_rate,
                     f"{tied} kickers tied" if tied > 1 else f"{first['player_name']}, {first['teams_then']}{behind}"))
    ui.hero(lead)

    ui.section("Leaderboard", f"by {defence.lower(sort)} · each cell is the value, then its [[percentile]] · names open the kicker",
               graphic=ui.graphic("kickers", season=season, by=sort.key, team=team,
                              who="everyone" if who == "Everyone" else None))
    ui.percentile_legend()
    table = table.set_index("player_id", drop=False)
    pct = defence.percentiles(table, seasons, season, stats)
    second = "fg_pct" if sort.key != "fg_pct" else "points"

    def col(key, label=None, **kw):
        return Col(key, label or defence.short(S[key]), S[key].fmt, phone=key in (sort.key, second), **kw)

    def tried(key, label):
        """Kicks made and tried, on a phone only beside the percentage they belong to."""
        return Col(key, label, defence.aligned, kind="dim", left=True, phone=kicks.get(sort.key, "fg") == key)
    ui.table(table, [Col("player_name", "Player", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                     col("fg_pct"), tried("fg", "Made")]
             + [c for b, (_, short) in BANDS.items() for c in (col(f"fg_pct{b}", f"{short} %"), tried(f"fg{b}", "Made"))]
             + [col("fg_long"), col("pat_pct"), tried("pat", "Made"), col("winning_fg_made", "GW", term="winning_fg"),
                col("points"), Col("games", "G", ".0f", kind="dim")],
             pct=pct, rank=table["rank"],
             links=pd.Series({p: ui.link("kickers", player=p, season=season) for p in table.index}),
             swatches=pd.Series({p: ui.team_swatch(t, info) for p, t in table["team"].items()}), phone_rows=15)
    ui.note(f"Made = kicks made out of kicks tried, blocked ones included. **Qualified** = {defence.RULES['kicking']}, {len(ref)} "
            f"kickers in {season}." + (" Kickers below that bar are compared with a group they aren't in, and get no FG % percentile."
                                       if who == "Everyone" else "") + " GW = game-winning field goals, as nflverse marks them.")
    ui.note(f"**Small samples:** a distance band is ranked from {MINIMUMS}, extra points from {defence.least(S['pat_pct'])}."
            " Below that the number is printed plain. Even a full season of 50-yard kicks is a small sample. "
            + POINTS_NOTE)
    q = finder.Query(who="K", level="season", sort=sort.key if sort.key in finder.KICKING else "")
    ui.note(f"[The same list for every season since 1999]({q.url()[1:]}) in the Stat Finder.")


def distances(row: pd.Series, ref: pd.DataFrame, season: int) -> None:
    """This kicker's percentage in each band beside the whole league's, on one 0-100% scale."""
    league = seasons[seasons["season"] == season]
    out = []
    for band, (name, _) in [*BANDS.items(), ("", ("All field goals", "")), ("pat", ("Extra points", ""))]:
        a, b = ("pat_made", "pat_att") if band == "pat" else (f"fg_made{band}", f"fg_att{band}")
        stat = S["pat_pct" if band == "pat" else f"fg_pct{band}"]
        own = 100 * float(row[a]) / row[b] if row[b] else float("nan")
        usual = 100 * league[a].sum() / league[b].sum() if league[b].sum() else float("nan")
        few = 0 < row[b] < defence.least(stat)
        out.append({"name": name, "made": f"{row[a]}/{row[b]}", "pct": own, "bar": own / 100, "league": usual, "gap": own - usual,
                    "rank": "few kicks" if few else defence.rank_text(row, stat, ref, "K").split(" kickers")[0] or "–"})
    ui.table(pd.DataFrame(out), [Col("name", "Distance", left=True, phone=True), Col("made", "Made", defence.aligned, phone=True),
                                 Col("pct", "%", ".1f", phone=True), Col("bar", "", kind="bar", full=1),
                                 Col("league", "League %", ".1f", kind="dim"), Col("gap", "Vs league", "+.1f", kind="sign", phone=True),
                                 Col("rank", "Rank", kind="dim")])
    ui.note(f"League = every kick tried in {season}. Vs league is in percentage points. Few kicks = under {MINIMUMS}: too few to "
            "rank, and one kick moves the number a lot.")


def player(pid: str) -> None:
    name = mine.iloc[0]["player_name"]
    have = [int(y) for y in mine["season"]]
    want = number("season")
    no_data = want is not None and want not in have
    with ui.controls():
        a, b = st.columns([3, 1], vertical_alignment="bottom")
    season = b.selectbox("Season", have, index=None if no_data else have.index(want) if want else 0, key=f"kk_year_{pid}",
                         placeholder="choose one")
    listing = season or want
    picker = defence.labels(defence.everyone(seasons, listing, "K"), "K")
    chosen = a.selectbox("Find a kicker", list(picker), index=list(picker).index(pid) if pid in picker else None,
                         format_func=picker.get, placeholder=f"type a name from {listing}", key=f"kk_pick_{pid}_{listing}")
    if chosen and chosen != pid:
        st.query_params.from_dict({"player": chosen, "season": str(listing)})
        st.rerun()
    if season is None:
        ui.note(f"**{name} has no regular-season kicks in {want}.** Seasons with kicks: "
                + " · ".join(f"[{y}]({ui.link('kickers', player=pid, season=y)})" for y in have))
        return
    st.query_params.from_dict({"player": pid, "season": str(season)})

    row = mine[mine["season"] == season].iloc[0]
    info = teams_in(season)
    games = int(row["games"])
    ui.player_header(
        row["player_name"], row["jersey_number"], row["last_team"],
        info.loc[row["last_team"]] if row["last_team"] in info.index else None,
        f"{defence.position_text(row['position'], 'K')} · {season} · {games} game{'s' * (games != 1)} with a kick"
        + (f" · played for {row['teams_then'].replace('/', ', then ')}" if "/" in row["teams"] else ""))
    ref = defence.pool(seasons, season, "K")

    def tile(key, sub):
        s = S[key]
        return s.label, defence.text(s, row[key]), defence.rank_text(row, s, ref, "K") or sub
    pct = tile("fg_pct", "")
    ui.stat_tiles([
        ("Field goal %", pct[1] + "%" * bool(row["fg_att"]), pct[2] or f"{row['fg']} made"),
        ("Field goals", str(row["fg"]), "made of tried" + (f" · {row['fg_blocked']} blocked" if row["fg_blocked"] else "")),
        tile("fg_made_50", f"of {row['fg_att_50']} tried"), tile("fg_long", "yards"),
        ("Extra points", str(row["pat"]), f"{defence.text(S['pat_pct'], row['pat_pct'])}%" if row["pat_att"] else "none tried"),
        tile("points", f"{float(row['points']) / games:.1f} per game")])
    won = defence.awards_text(award_winners(), pid)
    if won:
        ui.note(f"**Awards since 1999:** {won}")
    offence = season_table()
    also = (f" [Passing, rushing and receiving](player?player={pid}) are on the Player page."
            if (offence["player_id"] == pid).any() else "")
    ui.note((f"Ranks are among the {len(ref)} qualified kickers in {season} ({defence.RULES['kicking']})." if row["is_qualified"] else
             f"**Below the qualifier**, so no ranks: {row['fg_att']} field goal attempts in {row['team_games']} team games, and it "
             "takes one per game.") + also)

    ui.section("By distance", "the bar is the share made, out of 100%", graphic=ui.graphic("kicker", player=pid, season=season))
    distances(row, ref, season)

    log = all_games("kicking")
    left, right = st.columns([54, 46])
    with left:
        ui.section(f"Against {len(ref)} qualified kickers", "one tick = one kicker, right is better, number = [[percentile]]")
        rows = []
        for s in stats:
            p = defence.percentile(row, s, ref)
            # under a band's minimum the value is printed but not placed among the others
            rows.append((defence.short(s), defence.text(s, row[s.key]), float("nan") if pd.isna(p) else float(row[s.key]), p,
                         defence.judged(ref, s), True))
        ui.peers(rows)
        ui.note("**Block = this kicker**, blue at or above the middle, orange below. " + POINTS_NOTE
                + ("" if row["is_qualified"] else " This kicker isn't in the group shown."))
    with right:
        run = defence.running(log, season, [*ref["player_id"], pid], "points",
                              seasons[seasons["season"] == season].set_index("player_id")["player_name"].to_dict()) \
            if len(log) else log
        drawn = len(run) and pid in set(run["id"]) and row["points"]
        ui.section("Week by week", "running points, qualified kickers behind",
                   graphic=ui.graphic("kicker", player=pid, season=season, t="trend") if drawn else "")
        if run.empty or pid not in set(run["id"]):
            ui.note("No game-by-game kicks are loaded for this season.")
        else:
            last = int(run["week"].max())
            best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
            st.altair_chart(charts.cumulative(run, [pid, *best], last, "Points", 300), theme=None, width="stretch")

    left, right = st.columns([48, 52])
    with left:
        q = finder.Query(who="K", level="game", first=season, last=season, season_type="ALL", player=pid)
        ui.section("Game log", "W = week, P = playoffs, @ = away · a row opens its game", graphic=ui.graphic("finder", **q.params()))
        g = defence.game_log(log, pid, season, team_then) if len(log) else log
        if g.empty:
            ui.note("No games to list for this season.")
        else:
            g = g.assign(fg=defence.made(g, ""), pat=defence.made(g, "pat"), **{f"fg{b}": defence.made(g, b) for b in BANDS})
            ui.table(g, [Col("game", "Game", left=True, phone=True), Col("points", "Pts", ".0f", phone=True),
                         Col("points", "", kind="bar"), Col("fg", "FG", defence.aligned, phone=True)]
                     + [Col(f"fg{b}", short, defence.aligned) for b, (_, short) in BANDS.items()]
                     + [Col("fg_long", "Long", ".0f", phone=True), Col("pat", "XP", defence.aligned), Col("winning_fg_made", "GW", ".0f", term="winning_fg")],
                     links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))
            ui.note("Made/tried. – under Long = no field goal made.")
    with right:
        q = finder.Query(who="K", level="season", player=pid)
        ui.section("Career", "regular season · made/tried", graphic=ui.graphic("finder", **q.params()))
        career = mine.set_index("season", drop=False)
        ui.table(career, [Col("season", "Season", "d", left=True, phone=True), Col("teams_then", "Team", left=True, kind="dim"),
                          Col("games", "G", ".0f", kind="dim"), Col("fg", "FG", defence.aligned, phone=True), Col("fg_pct", "FG %", ".1f", phone=True)]
                 + [Col(f"fg{b}", short, defence.aligned) for b, (_, short) in BANDS.items()]
                 + [Col("fg_long", "Long", ".0f"), Col("pat", "XP", defence.aligned), Col("winning_fg_made", "GW", ".0f", term="winning_fg"),
                    Col("points", "Pts", ",.0f", phone=True)],
                 links=pd.Series({y: ui.link("kickers", player=pid, season=y) for y in career.index}),
                 highlight=pd.Series(career.index == season, index=career.index))
        if len(log):
            t = finder.run(finder.Query(who="K", level="career", player=pid), log).rows
            if len(t):
                t = t.iloc[0]
                ui.note(f"**Since 1999:** {t['fg_made']:,.0f} of {t['fg_att']:,.0f} field goals ({t['fg_pct']:.1f}%), "
                        f"{t['points']:,.0f} points in {t['games']:,.0f} games."
                        + (" Earlier seasons aren't in the data." if min(have) == 1999 else ""))
    q = finder.Query(who="K", level="game", player=pid)
    ui.note(f"[Back to the {season} kickers]({ui.link('kickers', season=season)}) · "
            f"[Best games since 1999]({q.url()[1:]}) in the Stat Finder")


if mine.empty:
    leaderboard()
else:
    player(asked)
