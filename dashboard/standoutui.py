"""What the Where They Rank page, its graphics and Search share: cached windows, and the words for a result."""

import pandas as pd
import streamlit as st

import components as ui
import finder
import rosters
import standout
import teamstats
import warehouse
from standout import Ask, Found, Line, Totals, Window

OFFENCE = ("QB", "RB", "FB", "WR", "TE")
TRIED = 4  # other questions offered when nothing fits


@st.cache_resource(ttl=warehouse.TTL, max_entries=12, show_spinner=False)
def _totals(table: str, w: Window, version: str) -> Totals:
    with warehouse.ONE_AT_A_TIME:
        return standout.totals(table, warehouse.all_games(table), w, warehouse.games())


def load(table: str, w: Window) -> Totals:
    return _totals(table, w, warehouse.data_version())


def latest() -> int:
    return teamstats.current_week(warehouse.team_games())[0]


@st.cache_resource(ttl=warehouse.TTL, max_entries=2, show_spinner=False)
def _people(version: str) -> pd.DataFrame:
    """Everyone with a name here: player_name, position, and a key to look names up by."""
    d = warehouse.roster_players()
    d = (d if len(d) else warehouse.player_index().reset_index().rename(columns={"last_team": "last_team"}).assign(last_season=lambda x: x["season"]))
    d = d[["player_id", "player_name", "position", "last_team", "last_season"]].astype({"player_name": object, "position": object, "last_team": object})
    d = d[d["player_name"].notna()].drop_duplicates("player_id").set_index("player_id", drop=False)
    return d.assign(key=d["player_name"].map(rosters.key))


def people() -> pd.DataFrame:
    return _people(warehouse.data_version())


@st.cache_resource(ttl=warehouse.TTL, max_entries=512, show_spinner=False)
def _tables(pid: str, version: str) -> dict[str, list[int]]:
    """The tables a player has games in, with the seasons. The defenders' is four times the size of the rest together, so it is
    opened for a passer, runner or receiver only if they play defence too."""
    out = {}
    for table in ("offence", "defence", "return", "kicking", "punting"):
        if table == "defence" and "offence" in out and skilled and not warehouse.plays_defence(pid):
            continue
        g = warehouse.all_games(table)
        mine = g[g["player_id"] == pid] if len(g) else g
        if table == "offence":
            skilled = len(mine) > 0 and bool(mine["position"].isin(OFFENCE).all())
        if len(mine):
            out[table] = sorted({int(y) for y in mine["season"]})
    return out


def tables(a: Ask) -> dict[str, list[int]]:
    return _tables(a.player, warehouse.data_version())


def find(a: Ask) -> Found:
    who = people()
    found = standout.find(a, list(tables(a)), load, latest(), who.at[a.player, "player_name"] if a.player in who.index else "")
    found.position = who.at[a.player, "position"] if a.player in who.index else ""
    blocks = warehouse.roster_players()
    if not found.name:
        found.status = "unknown"
    elif not found.lines and len(blocks) and blocks.loc[blocks["player_id"] == a.player, "group"].isin(["OL", "LS"]).any():
        found.status = "blocker"
    elif found.status == "absent" and a.when == "last":
        played = max(y for seasons in tables(a).values() for y in seasons)
        found.status = "retired" if played < latest() else "few"
    return found


def others(a: Ask, both_ways: bool = False) -> list[tuple[Ask, int]]:
    """Other questions about the player that do have a result, each one checked, with how many stats it finds."""
    out = []
    seasons = sorted({y for years in tables(a).values() for y in years})
    for x in standout.easier(a, seasons, latest(), both_ways):
        if n := len(find(x).lines):
            out.append((x, n))
            if len(out) == TRIED:
                break
    return out


# --- words -----------------------------------------------------------------------------------

def window_text(a: Ask) -> str:
    return standout.when_text(a, latest())


def who_with(found: Found) -> str:
    """ "wide receivers", or "wide receivers and returners": everyone behind the ranks being spoken of."""
    return " and ".join(dict.fromkeys([x.group.label for x in found.lines] or found.groups))


def stats_text(n: int) -> str:
    return "1 stat" if n == 1 else f"{n} stats"


def headline(found: Found) -> str:
    a, name, when = found.ask, found.name, window_text(found.ask)
    top = standout.standing_text(a)
    if found.status == "never":
        return f"{name} has no stats to rank."
    if found.status == "blocker":
        return f"{name} plays on the line, and blocking has no stats to rank."
    if found.status == "absent":
        return f"{name} has no games with a recorded stat {when}."
    if found.status == "retired":
        return f"{name} has no recorded stat this season, so there are no last {a.games} games to compare."
    if found.status == "few":
        return f"{name} has fewer than {a.games} such games with a recorded stat."
    if found.status == "unlisted":
        return f"{name} isn't listed at a position these stats belong to {when}."
    if not found.checked:
        return f"{name} had too little volume {when} for any of {'those stats' if a.weak else 'these stats'} to be ranked."
    if not found.lines and found.too_few:
        return (f"{name} has a recorded stat in only {found.games} game{'s' * (found.games != 1)} {when}, too few to judge: "
                f"totals are meant for players with {found.least_games}.")
    if not found.lines:
        if a.top == "1":
            return f"No stat we hold has {name} {'last' if a.weak else 'first'} of {who_with(found)} {when}, alone or level with one or two others."
        return f"No stat we hold puts {name} in the {top} of {who_with(found)} {when}."
    n = stats_text(len(found.lines))
    if a.top == "1":
        return f"{name} {'is last of' if a.weak else 'leads'} {who_with(found)} in {n} {when}."
    return f"{name} is in the {top} of {who_with(found)} in {n} {when}."


def value_text(line: Line) -> str:
    return finder.value_text(line.stat, line.value)


def first_text(line: Line) -> str:
    """Who is first, when it isn't this player alone."""
    if not line.leaders:
        return "–"
    return line.leaders[0] if len(line.leaders) == 1 else " and ".join(line.leaders) if len(line.leaders) == 2 else f"{len(line.leaders)} players"


def percentile_text(line: Line) -> str:
    """Rounded down, so nobody tied for first "beats 100%"."""
    return "–" if line.percentile is None else str(int(line.percentile))


def least_text(line: Line) -> str:
    return count_text(line.least, line.unit)


def count_text(n: int, unit: str) -> str:
    """ "1 game", "12 attempts from 40–49"."""
    first, *rest = unit.split()
    return " ".join([f"{n:,}", first if n != 1 else first.removesuffix("s"), *rest])


def question(found: Found) -> str:
    """What was asked, in full: "Top 10 · compared with wide receivers · regular season, last 10 games"."""
    a = found.ask
    top = (standout.WEAK if a.weak else standout.STANDINGS)[a.top]
    games = {"REG": "regular season", "POST": "playoffs", "ALL": "regular season and playoffs"}[a.season_type]
    compared = f" · compared with {' and '.join(dict.fromkeys(found.groups))}" if found.groups else ""
    return f"{top}{compared} · {games}, {standout.when_text(Ask(**{**a.__dict__, 'season_type': 'REG'}), latest())}"


def games_text(found: Found) -> str:
    """Which games the player's last N are, or nothing for another window."""
    if not found.began:
        return ""
    return f"{found.name}'s last {found.ask.games} games: {standout.last_games_text(found.ask.games, found.began, found.ended, found.this_season, latest())}"


def try_text(x: Ask, a: Ask) -> str:
    """What changes in another question: "top 25%", or "since 1999"."""
    if x.versus != a.versus:
        return "Compared with everyone, both sides of the ball"
    return standout.standing_text(x)[0].upper() + standout.standing_text(x)[1:] if x.top != a.top else window_text(x)[0].upper() + window_text(x)[1:]


def why_not(found: Found) -> str:
    a, name = found.ask, found.name
    seasons = sorted({y for years in tables(a).values() for y in years})
    played = f" Seasons with some: {finder.years(seasons[0], seasons[-1])}." if seasons else ""
    return {
        "blocker": "Nobody records blocks, so there is nothing here to rank an offensive lineman or a long snapper by. Their games, snaps, teams and draft are held.",
        "never": "A player without a pass, run, catch, tackle, kick, punt or return has no stats here. Their teams, games and snaps are held.",
        "absent": f"That isn't the same as ranking low: there is nothing to rank.{played}",
        "retired": f"“Last {a.games} games” compares players who are playing now, so only those with a recorded stat in {latest()} are in it. Somebody's last games from "
                   f"years ago would be set against today's.{played} A season, or every season since 1999, works for anyone.",
        "few": f"Everybody here is compared on exactly {a.games} games, so players with fewer are left out.",
        "unlisted": "Most of their games in this window were at a position with no stats of this kind. “Everyone with the stat” compares them anyway.",
    }.get(found.status, "none of the stats had enough volume for a rank, or too few players had them.")


def fine_print(found: Found) -> list[str]:
    a = found.ask
    top, out = a.top, []
    line = (found.lines or found.closest or [None])[0]
    if top.endswith("p") and line:
        share, name = top.removesuffix("p"), (standout.WEAK if a.weak else standout.STANDINGS)[top]
        out.append(f"**{name}** is {share}% of the players ranked, rounded down: among {line.of}, the {'last' if a.weak else 'first'} {standout.places(top, line.of)}."
                   if standout.places(top, line.of) else f"**{name}** needs at least {standout.PERCENT_FROM} players.")
        out.append(f"With fewer than {standout.PERCENT_FROM} ranked there is no percentage, because a tenth of them would be a single player.")
    else:
        out.append(f"A standing has to leave out at least half the players ranked, so a top 10 needs {2 * 10} of them. Percentiles need {standout.PERCENT_FROM}.")
    out.append("**Tied** players share the better place. A tie too wide for the standing, such as 30 players level in 8th, doesn't count.")
    if a.when == "last":
        out.append(f"**Last {a.games} games** are each player's own last {a.games} games with a recorded stat, so they don't cover the same dates and can reach into earlier seasons. Only players with one in "
                   f"{latest()} are compared, and {found.short:,} of them with fewer than {a.games} such games are left out.")
        out.append("A rate also needs the season's minimum volume, scaled to that many games.")
    else:
        out.append(f"**Minimum:** a rate needs the Stat Finder's volume for a season, scaled to the length of this window and never above a career's. A total is ranked among players "
                   f"with at least {found.least_games} games, and anyone who has as much.")
    used = {(least_text(x) if x.unit == "games" else f"{least_text(x)} for {standout.lower(x.stat.label)}"): None for x in found.lines or found.closest}
    if used:
        out.append(f"Used here: {'; '.join(used)}.")
    if a.weak:
        out.append("**Weaknesses** are rates, total EPA, and things to avoid such as interceptions thrown. A low total isn't one: it can just mean a smaller part.")
    out.append("**Position** is the one most of the games in this window were played at, in the league's broad groups, because many seasons' rosters say no more than “defensive back”.")
    if a.versus == "wider" and found.groups and found.groups[0] == "quarterbacks":
        out.append("Quarterbacks have no wider group, so they are compared with each other.")
    if set(found.groups) & {"kickers", "punters", "returners"}:
        out.append("Kickers, punters and returners are always compared with everyone who did the same job.")
    return out


def left_out(found: Found) -> list[str]:
    out = []
    names = lambda labels: ", ".join(standout.lower(x) for x in dict.fromkeys(labels))  # noqa: E731
    if found.unrecorded:
        out.append(f"**Not recorded for the whole window**, so left out: {names(found.unrecorded)}.")
    if found.by_season:
        out.append(f"**Ranked only within one season:** {names(found.by_season)}. Over longer, a count of them mostly measures how long a career was.")
    if found.both_ways:
        out.append(f"**{found.name} plays defence too**, and is listed on offence, so those stats aren't checked against this group. “Everyone with the stat” has both.")
    if found.volume:
        out.append(f"**Too little volume to rank:** {names(found.volume)}.")
    if set(found.groups) & {finder.WHO[k].label[0].lower() + finder.WHO[k].label[1:] for k in ("QB", "RB", "WR", "TE")}:
        out.append("**Not checked:** how often a player was used (attempts, carries), which is neither good nor bad, and another position's job, such as a receiver's runs.")
    else:
        out.append("**Not checked:** how often a player was used (snaps, punts, attempts, returns), which is neither good nor bad.")
    return out


def graphic(line: Line, a: Ask) -> str:
    return ui.graphic("ranks", **a.params(), table=line.table, stat=line.stat.key)


def player_pages(a: Ask) -> list[tuple[str, str]]:
    """The pages that have this player."""
    label = {"offence": ("player", "Player page"), "defence": ("defenders", "Defender page"), "kicking": ("kickers", "Kicker page"),
             "punting": ("punters", "Punter page"), "return": ("returners", "Returner page")}
    return [label[t] for t in tables(a)] + [("roster", "Teams, games, snaps and draft")] * bool(len(warehouse.roster_players()))


def page_link(a: Ask) -> str:
    return ui.link("ranks", **a.params())
