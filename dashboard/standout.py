"""Where a player ranks: every stat in the Stat Finder's lists, checked for one player over one window of games.

The stats, their formulas, the seasons they weren't recorded in and the way a career's position is settled all come from
finder.py. What is added here is the window, who is compared, and when a rank is worth saying:

- **Who is ranked.** A rate needs volume: the Stat Finder's own minimum for a season, scaled to the window. A total counts
  players with at least half the window's games, and anyone with as much as this player, so a rank is never flattered by
  leaving someone better out.
- **Which window.** The same games for everybody, except "last N games", which are each player's own last N.
- **What counts as a standing.** See holds().

Pure pandas: frames come in, nothing is loaded here.
"""

import datetime as dt
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import pandas as pd

import finder
import metrics
from finder import Stat

# --- the question -------------------------------------------------------------------------

STANDINGS = {"1": "Leader", "3": "Top 3", "5": "Top 5", "10": "Top 10", "10p": "Top 10%", "25p": "Top 25%"}
WEAK = {"1": "Last", "3": "Bottom 3", "5": "Bottom 5", "10": "Bottom 10", "10p": "Bottom 10%", "25p": "Bottom 25%"}
VERSUS = {"position": "Position", "wider": "Wider group", "all": "Everyone with the stat"}
WHEN = {"now": "This season", "season": "One season", "range": "Seasons", "last": "Last games", "dates": "Dates", "ever": "Since 1999"}
LAST = (3, 50)        # how many last games can be asked for
SMALLEST = 5          # players ranked, or there is no ranking to speak of
PERCENT_FROM = 20     # with fewer, 10% is one player: "top 10%" would only mean "leader"
SHARED = 3            # a lead shared by more isn't a lead


@dataclass(frozen=True)
class Ask:
    player: str = ""
    top: str = "10"
    versus: str = "position"
    when: str = "now"
    first: int = 0            # a season, for "season" and "range"
    last: int = 0
    games: int = 10           # for "last"
    start: str = ""           # dates as 2026-10-01, for "dates"
    end: str = ""
    season_type: str = "REG"
    weak: bool = False

    def params(self) -> dict[str, str]:
        """Only what differs from the defaults, and only what this window uses."""
        d = {"player": self.player}
        for key, value, default in (("top", self.top, "10"), ("vs", self.versus, "position"), ("when", self.when, "now"), ("type", self.season_type, "REG")):
            if value != default:
                d[key] = value
        d |= {"season": {"season": str(self.first)}, "range": {"from": str(self.first), "to": str(self.last)}, "last": {"n": str(self.games)},
              "dates": {"start": self.start, "end": self.end}}.get(self.when, {})
        if self.weak:
            d["weak"] = "1"
        return {k: v for k, v in d.items() if v}


def _date(text: str) -> str:
    try:
        return dt.date.fromisoformat(text).isoformat() if re.fullmatch(r"\d{4}-\d\d-\d\d", text, re.ASCII) else ""
    except ValueError:
        return ""


def parse(params, latest: int) -> Ask:
    """An Ask from URL parameters. Anything unknown falls back to its default."""
    get = lambda k: str(params.get(k, "") or "")  # noqa: E731
    pick = lambda k, allowed, default: get(k) if get(k) in allowed else default  # noqa: E731
    year = lambda k: min(max(finder._season(get(k), latest), finder.FIRST_SEASON), latest)  # noqa: E731
    when = pick("when", WHEN, "now")
    first, last = (year("season"),) * 2 if when == "season" else sorted((year("from"), year("to")))
    n = int(get("n")) if re.fullmatch(r"\d{1,3}", get("n"), re.ASCII) else 10
    start, end = sorted((_date(get("start")), _date(get("end"))))
    if when == "dates" and not start:  # half a pair of dates is no window
        when, start, end = "now", "", ""
    return Ask(get("player") if re.fullmatch(r"00-\d{7}", get("player"), re.ASCII) else "", pick("top", STANDINGS, "10"), pick("vs", VERSUS, "position"),
               when, first if when in ("season", "range") else 0, last if when in ("season", "range") else 0,
               min(max(n, LAST[0]), LAST[1]) if when == "last" else 10, start if when == "dates" else "", end if when == "dates" else "",
               pick("type", finder.TYPES, "REG"), get("weak") == "1")


@dataclass(frozen=True)
class Window:
    """Which games count, without the player: what totals() is cached by."""
    first: int = 0
    last: int = 0
    games: int = 0
    start: str = ""
    end: str = ""
    season_type: str = "REG"


def window(a: Ask, latest: int) -> Window:
    span = {"now": (latest, latest), "season": (a.first, a.first), "range": (a.first, a.last)}.get(a.when, (finder.FIRST_SEASON, latest))
    return Window(*span, a.games if a.when == "last" else 0, a.start, a.end, a.season_type)


def day(text: str) -> str:
    return f"{dt.date.fromisoformat(text):%-d %B %Y}"


def last_games_text(games: int, began: str, ended: str, this_season: int, latest: int) -> str:
    """ "14 December 2025 to 26 December 2026, 7 of the 10 in the 2026 season": a last ten can reach into earlier seasons."""
    part = f"all in the {latest} season" if this_season == games else f"{this_season or 'none'} of the {games} in the {latest} season"
    return f"{day(began)} to {day(ended)}, {part}"


def when_text(a: Ask, latest: int) -> str:
    """ "over the last 10 games", "in 2024", "since 1999 in the playoffs"."""
    text = {"now": f"in {latest}", "season": f"in {a.first}", "last": f"over the last {a.games} games", "ever": f"since {finder.FIRST_SEASON}",
            "range": f"from {a.first} to {a.last}" if a.first != a.last else f"in {a.first}",
            "dates": "" if not a.start else f"on {day(a.start)}" if a.start == a.end else f"from {day(a.start)} to {day(a.end)}"}[a.when]
    return text + {"REG": "", "POST": " in the playoffs", "ALL": ", playoffs included"}[a.season_type]


def lower(label: str) -> str:
    """A stat's label inside a sentence: "total EPA", but "EPA per play"."""
    return label if label.split()[0].isupper() else label[0].lower() + label[1:]


def standing_text(a: Ask) -> str:
    name = (WEAK if a.weak else STANDINGS)[a.top]
    return name[0].lower() + name[1:]


# --- which stats, and which go together ----------------------------------------------------

# how often a team or a coach used a player, which is neither good nor bad. finder marks the rest itself (better=0)
USE = {"attempts", "carries", "fg_att", "punt_yards"}
# fewer of these is better, but only among players with the volume to have had them: key -> the rate whose minimum applies
AMONG = {("offence", "interceptions"): "completion_pct", ("offence", "sacks"): "completion_pct", ("punting", "touchbacks"): "punt_avg",
         ("punting", "return_yards_allowed"): "punt_avg", ("punting", "punts_blocked"): "punt_avg"}
FEWEST = 3  # the least a rate is ever worked out from
REGULAR = {"game": 1, "season": 8, "career": 50}  # games before a total's rank is among regulars: half a season, scaled like a rate's minimum
# stats that say nearly the same thing. one of each group is listed, and the others named beside it
ALIKE = {k: name for name, keys in {
    "passing": "passing_yards completions", "throwing": "passer_rating yards_per_attempt completion_pct", "epa": "epa epa_per_play",
    "rushing": "rushing_yards", "receiving": "receiving_yards receptions targets", "tackles": "tackles solo_tackles", "pressure": "pressures qb_hits",
    "interceptions": "interceptions interception_yards", "kicks": "points fg_made", "long kicks": "fg_made_50 fg_pct_50", "punt average": "punt_avg net_avg",
    "inside": "inside_20 inside_20_pct", "touchbacks": "touchbacks touchback_pct"}.items() for k in keys.split()}
# sums of other stats go with whichever part is most of them
PARTS = {"scrimmage_yards": ("rushing_yards", "receiving_yards"), "total_tds": ("passing_tds", "rushing_tds", "receiving_tds"),
         "scrimmage_tds": ("rushing_tds", "receiving_tds"), "return_yards": ("punt_return_yards", "kickoff_return_yards"),
         "return_tds": ("punt_return_tds", "kickoff_return_tds")}
# another position's job: a receiver's one rushing touchdown can be "2nd of 125" and mean nothing
_PASS = {"passing_yards", "passing_tds", "completions", "interceptions", "sacks", "completion_pct", "yards_per_attempt", "passer_rating"}
_RUN = {"rushing_yards", "rushing_tds", "yards_per_carry"}
_CATCH = {"receiving_yards", "receiving_tds", "receptions", "targets", "yards_per_catch", "catch_pct"}
NOT_THEIRS = {"QB": _CATCH | {"scrimmage_yards", "scrimmage_tds"}, "RB": _PASS, "WR": _PASS | _RUN, "TE": _PASS | _RUN}
TABLES = {"offence": finder.OFFENCE, "defence": finder.DEFENCE, "kicking": finder.KICKING, "punting": finder.PUNTING, "return": finder.RETURNS}
SPECIAL = {"kicking": "K", "punting": "P", "return": "RET"}  # one group each: a returner is compared with returners
BACKS = ("RB", "WR", "TE")
TWO_WAY = 10  # tackles in the window


def ranked_stats(table: str) -> list[Stat]:
    return [s for s in TABLES[table].values() if s.better and s.key not in USE]


# --- a window added up ---------------------------------------------------------------------

@dataclass
class Totals:
    """Everybody's totals over one window, from one table."""
    frame: pd.DataFrame                 # by player_id: player_name, team, games, first_season, last_season, every stat and its volume
    groups: dict[str, frozenset]        # a key of finder.WHO -> the players mostly listed there in these games
    seasons: tuple[int, ...] = ()       # with games in the window
    share: float = 0                    # the window in regular seasons: 0.5 is half of one
    playoffs: int = 0                   # or the number of playoffs, when it has nothing else
    short: int = 0                      # players left out for having too few games ("last N")
    window: Window = Window()

    @property
    def long(self) -> bool:
        """More than one season, where a count of bad things mostly measures how long a career was."""
        return self.share > 1 or self.playoffs > 1

    @property
    def regular(self) -> int:
        """Games before a player's totals are ranked."""
        return self.window.games or self.least(REGULAR)

    def least(self, floor: dict) -> int:
        """A minimum scaled to the window: the season's, times how much of a season it is, and never above a career's. A
        playoff run needs a quarter of a season and a career of them a tenth, as in the Stat Finder."""
        lowest = 1 if floor is REGULAR else max(FEWEST, floor["game"])
        if self.playoffs:
            return max(1 if floor is REGULAR else FEWEST, round(min(floor["season"] * 0.25 * self.playoffs, max(floor["career"] * 0.1, floor["season"] * 0.25))))
        return max(lowest, round(min(floor["season"] * self.share, floor["career"])))


def _share(w: Window, schedule: pd.DataFrame) -> tuple[float, int]:
    """(regular seasons' worth, number of playoffs when there is only that) from the games played league-wide."""
    if w.games:
        return w.games / 17, 0
    s = schedule[schedule["season"].between(w.first, w.last)]
    if w.start:
        s = s[s["gameday"].astype(str).str[:10].between(w.start, w.end)]
    regular = s[s["season_type"] == "REG"]
    if w.season_type == "POST" or regular.empty:
        return 0, s.loc[s["season_type"] == "POST", "season"].nunique()
    share = 0
    for season, g in regular.groupby("season"):
        # the most any team has played: byes put teams a game apart
        share += min(pd.concat([g["home_team"], g["away_team"]]).value_counts().max() / (17 if season >= 2021 else 16), 1)
    return float(share), 0


def totals(table: str, games: pd.DataFrame, w: Window, schedule: pd.DataFrame) -> Totals:
    """Every player's totals over the window. `games` is warehouse.all_games(table), `schedule` is warehouse.games()."""
    latest = int(games["season"].max())
    keep = games["season"].between(w.first, w.last)
    if w.season_type != "ALL":
        keep &= games["season_type"] == w.season_type
    if w.start:
        days = dict(zip(schedule["game_id"], schedule["gameday"].astype(str).str[:10]))
        keep &= games["game_id"].astype(object).map(days).between(w.start, w.end)
    short = 0
    if w.games:
        # someone retired has last games too, years ago. only players in this season's games are compared
        now = games.loc[games["season"] == latest, "player_id"].unique()
        d = games.loc[keep & games["player_id"].isin(now), ["player_id", "season", "week"]]
        d = d.iloc[(d["season"].astype("int32") * 100 + d["week"]).argsort(kind="stable")]
        by = d.groupby("player_id", observed=True)
        enough = by["week"].transform("size") >= w.games
        short = d.loc[~enough, "player_id"].nunique()
        keep = games.index.isin(d.index[enough & (by.cumcount(ascending=False) < w.games)])
    games = games[keep]
    share, playoffs = _share(w, schedule)
    stats = ranked_stats(table)
    if games.empty:
        return Totals(pd.DataFrame(columns=["player_name", "team", "games", *(s.key for s in stats)]), {}, (), share, playoffs, short, w)
    played = games["season"].astype("int32") * 100 + games["week"]
    if not played.is_monotonic_increasing:
        games = games.loc[played.sort_values(kind="stable").index]
    d = finder.with_inputs(games, stats, ["player_id", "player_name", "season", "team"])
    out = finder.add_up(d, stats, ["player_id"])
    by = d.groupby("player_id", sort=False, observed=True)
    out["player_name"], out["team"] = by["player_name"].last().astype(object), by["team"].last().astype(object)
    out["first_season"], out["last_season"] = by["season"].min(), by["season"].max()
    if w.games:  # each player's own games, so each has dates of their own
        days = games["game_id"].astype(object).map(dict(zip(schedule["game_id"], schedule["gameday"].astype(str).str[:10])))
        known = days.notna().groupby(games["player_id"], observed=True).all()
        by_player = days.fillna("").groupby(games["player_id"], observed=True)
        out["began"], out["ended"] = by_player.min().where(known, ""), by_player.max().where(known, "")
        out["this_season"] = (games["season"] == latest).groupby(games["player_id"], observed=True).sum()
    for s in stats:
        v = s.value(out).astype("float64")
        for a, b in s.gaps:  # only "last N" lets one player's games reach further back than another's
            v = v.mask((out["first_season"] <= b) & (out["last_season"] >= a))
        out[s.key] = v
    everyone = pd.Series(True, index=games.index)
    groups = {k: frozenset(games.loc[finder._plays(games, everyone, w_.positions), "player_id"].unique())
              for k, w_ in finder.WHO.items() if w_.table == table and w_.positions and "position" in games}
    return Totals(out, groups, tuple(sorted(int(y) for y in games["season"].unique())), share, playoffs, short, w)


# --- who is compared -----------------------------------------------------------------------

@dataclass(frozen=True)
class Group:
    label: str                   # "wide receivers"
    who: str                     # the key of finder.WHO that holds the same players, or ""
    players: frozenset | None    # None = everyone in the table
    role: str = ""               # the player's own position, a key of NOT_THEIRS


def group_of(pid: str, table: str, versus: str, t: Totals) -> Group | None:
    """Who a player is compared with, by the position played in this window. None when the table isn't the player's own."""
    mine = next((k for k in ("QB", *BACKS, "DL", "LB", "DB") if pid in t.groups.get(k, ())), None)

    def whole(key):
        label = finder.WHO[key].label
        return Group(label[0].lower() + label[1:], key, t.groups.get(key), mine or "")
    if table in SPECIAL:
        return whole(SPECIAL[table])
    if table == "defence":
        if versus == "position" and mine:
            return whole(mine)
        if pid in t.groups.get("DEF", ()):
            return whole("DEF")
        # someone listed on offence who plays both ways. a receiver's one tackle isn't that
        both = versus == "all" and t.frame.at[pid, "tackles"] >= TWO_WAY
        return Group("everyone with a defensive stat", "", None) if both else None
    if versus == "all":
        return Group("all players", "ANY", None, mine or "")
    if versus == "wider" and mine in BACKS:
        return Group("running backs, receivers and tight ends", "", frozenset().union(*(t.groups[k] for k in BACKS)), mine)
    return whole(mine) if mine else None


# --- the ranks -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Line:
    """One stat, and where the player is in it."""
    table: str
    stat: Stat
    value: float
    rank: int                    # from the best, or from the worst when weaknesses are asked for
    tied: int                    # how many share it, this player included
    of: int                      # players ranked
    percentile: float | None     # of the ones ranked, how many this beats; None with too few
    leaders: tuple[str, ...]     # who is first, this player left out; () when first alone
    least: int                   # the minimum: volume for a rate, games for a total
    unit: str                    # what it is counted in: "attempts", "games"
    weak: bool
    group: Group
    also: tuple["Line", ...] = ()  # stats like it that hold the same standing

    @property
    def name(self) -> str:
        """ "Fewest sacks taken": the label, saying which end is meant where it isn't the top."""
        if self.stat.is_rate or self.stat.better > 0:
            return self.stat.label
        return f"{'Most' if self.weak else 'Fewest'} {finder._lower_label(self.stat)}"

    @property
    def rare(self) -> tuple:
        """Sorts the rarest standing first: the last place of the tie, as a share of everyone ranked."""
        return (self.rank + self.tied - 1) / self.of, -self.of, self.stat.key

    @property
    def place(self) -> str:
        nth = f"{self.rank:,}{'th' if 10 <= self.rank % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(self.rank % 10, 'th')}"
        if self.weak:
            nth = {"1st": "worst"}.get(nth, f"{nth} worst")
        return f"{'tied ' if self.tied > 1 else ''}{nth} of {self.of:,}"


def places(top: str, of: int) -> int:
    """How many places a standing has among this many players, or 0 when they are too few for it to mean anything. Top 10% of
    61 is the first 6: a tenth, rounded down. A top 10 needs 20 players, so that it leaves out at least half."""
    if top.endswith("p"):
        return of * int(top[:-1]) // 100 if of >= PERCENT_FROM else 0
    return int(top) if of >= max(SMALLEST, 2 * int(top)) else 0


def holds(line: Line, top: str) -> bool:
    """A tie counts when no more players share it than the standing has places (three, for a small one)."""
    n = places(top, line.of)
    return line.rank <= n and line.tied <= max(SHARED, n)


def _line(pid: str, table: str, s: Stat, t: Totals, group: Group, weak: bool) -> Line | str | None:
    """The player's line for one stat; "volume" when there wasn't enough of it to be ranked, None when there is nothing to rank."""
    d = t.frame if group.players is None else t.frame[t.frame.index.isin(group.players)]
    v = finder.printed(d[s.key], s)
    if pid not in v.index or pd.isna(v[pid]):
        return "volume" if s.is_rate else None
    mine = v[pid]
    fewer = s.better < 0 and not s.is_rate
    total = not s.is_rate and not (fewer and not weak)
    if weak and total and not fewer and s.key != "epa":
        return None  # a low total can only mean a smaller part, so it isn't a weakness
    up = (s.better > 0) != weak
    if total:
        if mine <= 0 and up:
            return None
        least, unit = t.regular, "games"
        pool = v[_regulars(d, v, mine, least, up)]
    else:
        model = s if s.is_rate else TABLES[table][AMONG[table, s.key]]
        least, unit = t.least(model.floor), finder._INPUT_LABELS[model.volume]
        if d.at[pid, model.volume] < least:
            return "volume"
        pool = v[d[model.volume] >= least]
    pool = pool.dropna()
    if len(pool) < SMALLEST or pid not in pool.index:
        return None
    ranks = finder.places_of(pool, s, up)
    first = [p for p in ranks.index[ranks == 1] if p != pid]
    return Line(table, s, float(t.frame.at[pid, s.key]), int(ranks[pid]), int((ranks == ranks[pid]).sum()), len(pool),
                metrics.percentile(mine, pool, s.better > 0) if len(pool) >= PERCENT_FROM else None,
                tuple(d.loc[first, "player_name"]), least, unit, weak, group)


def _regulars(d: pd.DataFrame, v: pd.Series, mine: float, least: int, up: bool) -> pd.Series:
    """Who a total is ranked among: the players with enough games, and for the highest anyone with as much. Someone who did it
    in fewer games still did it."""
    return (d["games"] >= least) | (v >= mine) if up else d["games"] >= least


def _alike(line: Line, t: Totals, pid: str) -> str:
    key = line.stat.key
    if key in PARTS:
        row = t.frame.loc[pid]
        have = [p for p in PARTS[key] if p in row]
        key = max(have, key=lambda p: row[p] if pd.notna(row[p]) else -1)
    return f"{line.table}:{ALIKE.get(key, key)}"


def gather(lines: list[Line], kinds: dict[str, str]) -> list[Line]:
    """One line for each kind of stat, the rarest, with the others beside it."""
    out: dict[str, list[Line]] = {}
    for line in sorted(lines, key=lambda x: x.rare):
        out.setdefault(kinds[line.table + line.stat.key], []).append(line)
    return [replace(first, also=tuple(rest)) for first, *rest in out.values()]


@dataclass
class Found:
    ask: Ask
    name: str
    status: str = ""             # "" when ranked; else why not: unknown, never, absent, retired, few, unlisted
    lines: list[Line] = field(default_factory=list)      # the ones that hold the standing
    closest: list[Line] = field(default_factory=list)    # the best three when none does
    checked: int = 0             # stats with a rank
    volume: list[str] = field(default_factory=list)      # labels of rates without the volume
    unrecorded: list[str] = field(default_factory=list)  # labels not recorded for the whole window
    by_season: list[str] = field(default_factory=list)   # labels ranked only within one season
    both_ways: bool = False      # has defensive stats that this group leaves out
    groups: list[str] = field(default_factory=list)      # who was compared with, in words
    games: int = 0               # the player's, in the window
    least_games: int = 0
    began: str = ""              # the days of the first and last of the player's last N games
    ended: str = ""
    this_season: int = 0         # how many of those are in the season now being played
    short: int = 0               # players with fewer than N games
    position: str = ""

    @property
    def too_few(self) -> bool:
        """Played, but under half the window: no rank here says much either way."""
        return self.ask.when != "last" and 0 < self.games < self.least_games


def find(a: Ask, tables: list[str], load: Callable[[str, Window], Totals], latest: int, name: str) -> Found:
    """Every stat checked. `tables` are the ones this player has games in, `load` is totals() with a cache."""
    out, w = Found(a, name), window(a, latest)
    lines, kinds, seen = [], {}, False
    for table in tables:
        t = load(table, w)
        if a.player not in t.frame.index:
            continue
        seen, mine = True, t.frame.loc[a.player]
        group = group_of(a.player, table, a.versus, t)
        if group is None:
            out.both_ways = out.both_ways or table == "defence" and bool(mine["tackles"] >= TWO_WAY)
            continue
        if table in SPECIAL and out.groups and mine["games"] < t.regular:
            continue  # a quarterback's one punt doesn't make a punter
        out.games, out.short = max(out.games, int(mine["games"])), max(out.short, t.short)
        if w.games and mine["began"]:
            out.began, out.ended = min(out.began or "9", str(mine["began"])), max(out.ended, str(mine["ended"]))
            out.this_season = max(out.this_season, int(mine["this_season"]))
        out.least_games = max(out.least_games, t.regular)
        out.groups.append(group.label)
        seasons = range(int(mine["first_season"]), int(mine["last_season"]) + 1) if w.games else t.seasons
        for s in ranked_stats(table):
            if table == "offence" and s.key in NOT_THEIRS.get(group.role, ()):
                continue
            if any(not finder.recorded(s, y) for y in seasons):
                out.unrecorded.append(s.label)
                continue
            if t.long and (table, s.key) in AMONG:
                out.by_season.append(s.label)
                continue
            line = _line(a.player, table, s, t, group, a.weak)
            if line == "volume":
                out.volume.append(s.label)
            elif line:
                lines.append(line)
                kinds[table + s.key] = _alike(line, t, a.player)
    out.checked = len(lines)
    out.lines = gather([x for x in lines if holds(x, a.top)], kinds)
    if not out.lines:
        out.closest = gather(lines, kinds)[:3]
    if not out.groups:
        out.status = "unlisted" if seen else "absent" if tables else "never"
    return out


def easier(a: Ask, seasons: list[int], latest: int, both_ways: bool = False) -> list[Ask]:
    """Other questions to try when nothing fits: an easier standing first, then other windows. The caller checks each."""
    order = list(STANDINGS)
    near = [replace(a, versus="all")] * both_ways + [replace(a, top=x) for x in order[order.index(a.top) + 1:]]
    blank = dict(first=0, last=0, games=10, start="", end="")
    windows = [replace(a, when="now", **blank)] if latest in seasons else []
    windows += [replace(a, when="season", **{**blank, "first": y, "last": y}) for y in sorted(seasons, reverse=True)[:6]]
    windows += [replace(a, when="range", **{**blank, "first": latest - 2, "last": latest}), replace(a, when="ever", **blank)]
    seen = {window(a, latest)}
    return near + [x for x in windows if not (window(x, latest) in seen or seen.add(window(x, latest)))]


def query(line: Line, a: Ask, latest: int) -> finder.Query | None:
    """The same ranking in the Stat Finder, or None where it has no such window or group."""
    if a.when in ("last", "dates") or not line.group.who:
        return None
    w, s = window(a, latest), line.stat
    one = w.first == w.last
    q = finder.Query(who=line.group.who, level="season" if one else "career", first=w.first, last=9999 if w.last == latest and not one else w.last,
                     season_type=w.season_type, sort=s.key, descending=(s.better > 0) != line.weak)
    if s.is_rate:
        return q if finder.floor(s, q) == line.least else replace(q, least=line.least)
    if line.weak and s.better > 0:
        return None  # the lowest total EPA is among players with enough games, which the Stat Finder can't ask for
    if line.unit != "games":
        volume = TABLES[line.table][AMONG[line.table, s.key]].volume
        return replace(q, filters=((volume, "gte", float(line.least)),))
    return q


def board(line_key: str, table: str, a: Ask, t: Totals) -> tuple[Line, pd.DataFrame] | None:
    """The whole ranking behind one line, for a graphic: the line and its rows in order, with `rank`."""
    s = next((x for x in ranked_stats(table) if x.key == line_key), None)
    group = group_of(a.player, table, a.versus, t) if s and a.player in t.frame.index else None
    line = _line(a.player, table, s, t, group, a.weak) if group else None
    if not isinstance(line, Line):
        return None
    d = t.frame if group.players is None else t.frame[t.frame.index.isin(group.players)]
    v, up = finder.printed(d[s.key], s), (s.better > 0) != a.weak
    if line.unit == "games":
        keep = _regulars(d, v, v[a.player], line.least, up)
    else:
        keep = d[(s if s.is_rate else TABLES[table][AMONG[table, s.key]]).volume] >= line.least
    d = d[keep & v.notna()]
    d = d.assign(rank=finder.places_of(d[s.key], s, up).astype(int))
    return line, d.sort_values(["rank", "player_name"], kind="stable")
