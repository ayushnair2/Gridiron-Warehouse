"""Questions over every player-game since 1999: "QB games with 300+ yards and 3+ TDs since 2010".

A Query is what the Stat Finder, Records and the Graphics Studio all pass around. It goes in
and out of a URL, runs over the all-seasons tables, and describes itself in words, so a page
and a graphic made from it can't show different numbers or leave out a filter.

Season and career figures are sums of the games that match the season range, season type and
team; a rate is a total over a total, and passer rating a formula on five of them. Nothing is evaluated from the URL: stats, positions and
teams are looked up in closed lists and anything else is dropped. Pure pandas.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from urllib.parse import urlencode

import pandas as pd

import metrics

FIRST_SEASON = 1999
LEVELS = {"game": "Single games", "season": "Seasons", "career": "Careers since 1999"}
TYPES = {"REG": "regular season", "POST": "playoffs", "ALL": "regular season and playoffs"}
MAX_FILTERS = 6
MAX_ROWS = 200


@dataclass(frozen=True)
class Stat:
    key: str
    label: str
    fmt: str
    column: str | None = None        # summed over games
    over: tuple[str, str, float] | None = None  # (numerator, denominator, scale) for a rate
    formula: tuple[Callable, tuple[str, ...]] | None = None  # or (function, its totals, the volume first)
    floor: dict | None = None        # least volume for a rate, by level: {"game": 10, ...}
    better: int = 1                  # -1 when lower is better, 0 when neither
    peak: bool = False               # a season's value is its best game, not its sum
    gaps: tuple[tuple[int, int], ...] = ()  # seasons the source doesn't record

    @property
    def is_rate(self) -> bool:
        return bool(self.over or self.formula)

    @property
    def inputs(self) -> tuple[str, ...]:
        """The columns added up over games to get this stat."""
        return (self.column,) if self.column else self.formula[1] if self.formula else self.over[:2]

    @property
    def volume(self) -> str:
        """The total a rate's floor is measured in."""
        return self.formula[1][0] if self.formula else self.over[1]

    def value(self, totals: pd.DataFrame) -> pd.Series:
        if self.column:
            return totals[self.column]
        if self.formula:
            fn, cols = self.formula
            return fn(*(totals[c].astype("float64") for c in cols))
        num, den, scale = self.over
        bottom = totals[den].astype("float64")
        return scale * totals[num].astype("float64") / bottom.where(bottom > 0)


def _count(key, label, column=None, fmt=",.0f", **kw):
    return Stat(key, label, fmt, column=column or key, **kw)


def _rate(key, label, num, den, fmt, floor, scale=1.0, **kw):
    return Stat(key, label, fmt, over=(num, den, scale), floor=dict(zip(LEVELS, floor)), **kw)


def _stats(*items):
    return {s.key: s for s in items}


OFFENCE = _stats(
    _count("passing_yards", "Pass yards"), _count("passing_tds", "Pass TDs"),
    _count("completions", "Completions"), _count("attempts", "Pass attempts"),
    _count("interceptions", "Interceptions thrown", better=-1), _count("sacks", "Sacks taken", better=-1),
    _rate("completion_pct", "Completion %", "completions", "attempts", ".1f", (15, 200, 1500), 100),
    _rate("yards_per_attempt", "Yards per attempt", "passing_yards", "attempts", ".2f", (15, 200, 1500)),
    Stat("passer_rating", "Passer rating", ".1f", formula=(metrics.passer_rating, metrics.PASSER_RATING),
         floor=dict(zip(LEVELS, (15, 200, 1500)))),
    _count("rushing_yards", "Rush yards"), _count("rushing_tds", "Rush TDs"), _count("carries", "Carries"),
    _rate("yards_per_carry", "Yards per carry", "rushing_yards", "carries", ".2f", (10, 100, 750)),
    _count("receiving_yards", "Receiving yards"), _count("receiving_tds", "Receiving TDs"),
    _count("receptions", "Receptions"), _count("targets", "Targets"),
    _rate("yards_per_catch", "Yards per catch", "receiving_yards", "receptions", ".1f", (4, 40, 250)),
    _rate("catch_pct", "Catch %", "receptions", "targets", ".1f", (6, 60, 400), 100),
    _count("scrimmage_yards", "Rush + receiving yards"), _count("total_tds", "Total TDs"),
    _count("scrimmage_tds", "Rush + receiving TDs"),
    _count("epa", "Total EPA", fmt=".1f"),
    _rate("epa_per_play", "EPA per play", "epa", "plays", ".3f", (15, 200, 1500)),
)
_TFL, _HITS = ((2003, 2011),), ((2003, 2005),)
_SNAPS, _COVER = ((1999, 2011),), ((1999, 2017),)
DEFENCE = _stats(
    _count("tackles", "Tackles"), _count("solo_tackles", "Solo tackles"),
    _count("sacks", "Sacks", fmt=".1f"), _count("tackles_for_loss", "Tackles for loss", gaps=_TFL),
    _count("qb_hits", "QB hits", gaps=_HITS), _count("interceptions", "Interceptions"),
    _count("passes_defended", "Passes defended"), _count("forced_fumbles", "Forced fumbles"),
    _count("fumble_recoveries", "Fumble recoveries"), _count("defensive_tds", "Defensive TDs"),
    _count("interception_yards", "Interception return yards"), _count("safeties", "Safeties"),
    _count("snaps", "Defensive snaps", gaps=_SNAPS, better=0),
    _count("pressures", "Pressures", gaps=_COVER),
    _count("targets", "Targets in coverage", gaps=_COVER, better=0),
    _rate("yards_per_target", "Yards allowed per target", "yards_allowed", "targets", ".1f", (5, 40, 150),
          better=-1, gaps=_COVER),
    _rate("missed_tackle_pct", "Missed tackle %", "missed_tackles", "tackle_tries", ".1f", (5, 40, 150), 100,
          better=-1, gaps=_COVER),
)
KICKING = _stats(
    _count("points", "Kicking points"), _count("fg_made", "Field goals made"), _count("fg_att", "Field goal attempts"),
    _rate("fg_pct", "Field goal %", "fg_made", "fg_att", ".1f", (2, 16, 80), 100),
    Stat("fg_long", "Longest field goal", ".0f", column="fg_long", peak=True),
    _count("fg_made_50", "50+ yard field goals"),
    _rate("fg_pct_50", "50+ yard %", "fg_made_50", "fg_att_50", ".1f", (2, 4, 20), 100),
    _rate("fg_pct_40_49", "40–49 yard %", "fg_made_40_49", "fg_att_40_49", ".1f", (2, 5, 30), 100),
    _count("pat_made", "Extra points made"),
    _rate("pat_pct", "Extra point %", "pat_made", "pat_att", ".1f", (2, 16, 80), 100),
    _count("winning_fg_made", "Game-winning field goals"),
)
# least volumes are the league's own: 40 punts or 20 returns a season, 250 or 75 a career
PUNTING = _stats(
    _count("punts", "Punts", better=0), _count("punt_yards", "Punt yards"),
    _rate("punt_avg", "Punt average", "punt_yards", "punts", ".1f", (3, 40, 250)),
    _rate("net_avg", "Net punt average", "net_yards", "punt_tries", ".1f", (3, 40, 250)),
    _count("inside_20", "Punts inside the 20"),
    _rate("inside_20_pct", "Inside the 20 %", "inside_20", "punts", ".1f", (3, 40, 250), 100),
    Stat("punt_long", "Longest punt", ".0f", column="punt_long", peak=True),
    _count("touchbacks", "Touchbacks", better=-1),
    _rate("touchback_pct", "Touchback %", "touchbacks", "punts", ".1f", (3, 40, 250), 100, better=-1),
    _count("fair_catches", "Fair catches forced"),
    _count("return_yards_allowed", "Punt return yards allowed", better=-1),
    _count("punts_blocked", "Punts blocked", better=-1),
)
RETURNS = _stats(
    *(s for kind in ("Punt", "Kickoff") for s in (
        _count(f"{kind.lower()}_return_yards", f"{kind} return yards"), _count(f"{kind.lower()}_returns", f"{kind} returns", better=0),
        _rate(f"{kind.lower()}_return_avg", f"{kind} return average", f"{kind.lower()}_return_yards", f"{kind.lower()}_returns", ".1f", (2, 20, 75)),
        _count(f"{kind.lower()}_return_tds", f"{kind} return TDs"))),
    _count("return_yards", "Return yards"), _count("return_tds", "Return TDs"),
)


@dataclass(frozen=True)
class Who:
    key: str
    label: str            # "Quarterbacks"
    one: str              # "QB"
    table: str            # offence | defence | kicking | punting | return
    positions: tuple[str, ...] | None  # None = everyone in the table
    stats: dict
    show: tuple[str, ...]  # columns beside the sorted one
    sort: str


_DL, _LB = ("DE", "DT", "NT", "DL"), ("LB", "ILB", "OLB", "MLB")
_DB = ("CB", "S", "SS", "FS", "SAF", "DB")
WHO = {w.key: w for w in [
    Who("QB", "Quarterbacks", "QB", "offence", ("QB",), OFFENCE,
        ("passing_yards", "passing_tds", "interceptions", "completion_pct", "passer_rating", "rushing_yards", "epa"), "passing_yards"),
    Who("RB", "Running backs", "RB", "offence", ("RB", "FB"), OFFENCE,
        ("rushing_yards", "rushing_tds", "carries", "yards_per_carry", "receiving_yards", "epa"), "rushing_yards"),
    Who("WR", "Wide receivers", "WR", "offence", ("WR",), OFFENCE,
        ("receiving_yards", "receiving_tds", "receptions", "targets", "yards_per_catch", "epa"), "receiving_yards"),
    Who("TE", "Tight ends", "TE", "offence", ("TE",), OFFENCE,
        ("receiving_yards", "receiving_tds", "receptions", "targets", "yards_per_catch", "epa"), "receiving_yards"),
    Who("ANY", "All offensive players", "offensive player", "offence", None, OFFENCE,
        ("scrimmage_yards", "total_tds", "passing_yards", "rushing_yards", "receiving_yards", "epa"), "total_tds"),
    Who("DEF", "All defenders", "defender", "defence", _DL + _LB + _DB, DEFENCE,
        ("tackles", "sacks", "interceptions", "passes_defended", "forced_fumbles"), "sacks"),
    Who("DL", "Defensive linemen", "defensive lineman", "defence", _DL, DEFENCE,
        ("sacks", "tackles_for_loss", "qb_hits", "tackles", "forced_fumbles"), "sacks"),
    Who("LB", "Linebackers", "linebacker", "defence", _LB, DEFENCE,
        ("tackles", "sacks", "tackles_for_loss", "interceptions", "passes_defended"), "tackles"),
    Who("DB", "Defensive backs", "defensive back", "defence", _DB, DEFENCE,
        ("interceptions", "passes_defended", "tackles", "forced_fumbles", "defensive_tds"), "interceptions"),
    Who("K", "Kickers", "kicker", "kicking", None, KICKING,
        ("points", "fg_made", "fg_att", "fg_pct", "fg_long", "fg_made_50"), "points"),
    Who("P", "Punters", "punter", "punting", None, PUNTING,
        ("punts", "punt_yards", "punt_avg", "net_avg", "inside_20", "punt_long"), "punt_yards"),
    Who("RET", "Returners", "returner", "return", None, RETURNS,
        ("return_yards", "return_tds", "punt_returns", "punt_return_yards", "kickoff_returns", "kickoff_return_yards"), "return_yards"),
]}
OPS = {"gte": ("≥", lambda s, v: s >= v), "lte": ("≤", lambda s, v: s <= v)}


@dataclass(frozen=True)
class Query:
    who: str = "QB"
    level: str = "game"
    first: int = FIRST_SEASON
    last: int = 9999                      # 9999 = the latest season loaded
    season_type: str = "REG"
    filters: tuple[tuple[str, str, float], ...] = ()
    sort: str = ""
    descending: bool = True
    team: str = ""
    opponent: str = ""
    player: str = ""                      # one player_id, for a player's own games or seasons
    least: int = 0                        # volume a rate is held to, when not the level's own (see floor)

    # --- URL ---------------------------------------------------------------------------
    def params(self) -> dict[str, str]:
        """Only what differs from the defaults, so a shared link stays short."""
        d = {"who": self.who, "level": self.level}
        if self.first != FIRST_SEASON:
            d["from"] = str(self.first)
        if self.last != 9999:
            d["to"] = str(self.last)
        if self.season_type != "REG":
            d["type"] = self.season_type
        if self.filters:
            d["f"] = ",".join(f"{k}.{op}.{v:g}" for k, op, v in self.filters)
        if self.sort:
            d["sort"] = self.sort
        if not self.descending:
            d["dir"] = "asc"
        if self.least:
            d["min"] = str(self.least)
        for name in ("team", "opponent", "player"):
            if getattr(self, name):
                d[{"opponent": "opp"}.get(name, name)] = getattr(self, name)
        return d

    def url(self, page: str = "stat-finder") -> str:
        return f"/{page}?{urlencode(self.params())}"

    @property
    def subject(self) -> Who:
        return WHO[self.who]

    @property
    def sort_stat(self) -> Stat:
        return self.subject.stats[self.sort or self.subject.sort]


def _season(text, default: int) -> int:
    text = str(text or "")
    # isascii: "²" is a digit to isdigit() and not to int()
    return int(text) if text.isascii() and text.isdigit() and len(text) == 4 else default


def parse(params, teams=()) -> Query:
    """A Query from URL parameters. Anything unknown falls back to its default."""
    get = lambda k: str(params.get(k, "") or "")  # noqa: E731
    who = get("who") if get("who") in WHO else "QB"
    stats = WHO[who].stats
    filters = []
    for part in get("f").split(",")[:MAX_FILTERS]:
        m = re.fullmatch(r"([a-z0-9_]+)\.(gte|lte)\.(-?\d{1,6}(?:\.\d{1,3})?)", part, re.ASCII)
        if m and m[1] in stats:
            filters.append((m[1], m[2], float(m[3])))
    first, last = _season(get("from"), FIRST_SEASON), _season(get("to"), 9999)
    if first > last:
        first, last = last, first
    code = lambda k: get(k) if get(k) in teams else ""  # noqa: E731
    return Query(
        who=who, level=get("level") if get("level") in LEVELS else "game",
        first=max(first, FIRST_SEASON), last=last,
        season_type=get("type") if get("type") in TYPES else "REG",
        filters=tuple(filters), sort=get("sort") if get("sort") in stats else "",
        descending=get("dir") != "asc", team=code("team"), opponent=code("opp"),
        player=get("player") if re.fullmatch(r"00-\d{7}", get("player"), re.ASCII) else "",
        least=int(get("min")) if re.fullmatch(r"\d{1,5}", get("min"), re.ASCII) else 0)


# --- running it ---------------------------------------------------------------------------

@dataclass
class Result:
    rows: pd.DataFrame          # sorted, with `rank` (ties share one)
    total: int                  # matches before any limit
    stats: list[Stat]           # columns to show, the sorted one first
    minimum: str = ""           # the volume floor a rate was held to, in words
    gaps: list[str] = field(default_factory=list)  # "Tackles for loss: not recorded 2003–2011"
    seasons: tuple[int, int] = (FIRST_SEASON, FIRST_SEASON)


# columns some stats are built from
_DERIVED = {
    "attempts": ("dropbacks", "sacks", lambda d: d["dropbacks"].astype("int32") - d["sacks"]),
    "plays": ("dropbacks", "carries", "targets",
              lambda d: d["dropbacks"].astype("int32") + d["carries"] + d["targets"]),
    "scrimmage_yards": ("rushing_yards", "receiving_yards",
                        lambda d: d["rushing_yards"].astype("int32") + d["receiving_yards"]),
    "total_tds": ("passing_tds", "rushing_tds", "receiving_tds",
                  lambda d: d["passing_tds"].astype("int32") + d["rushing_tds"] + d["receiving_tds"]),
    "scrimmage_tds": ("rushing_tds", "receiving_tds",
                      lambda d: d["rushing_tds"].astype("int32") + d["receiving_tds"]),
    "tackle_tries": ("tackles", "missed_tackles", lambda d: d["tackles"] + d["missed_tackles"]),
    # the official net average counts a blocked punt as a punt; the gross average doesn't
    "punt_tries": ("punts", "punts_blocked", lambda d: d["punts"].astype("int32") + d["punts_blocked"]),
    "return_yards": ("punt_return_yards", "kickoff_return_yards",
                     lambda d: d["punt_return_yards"].astype("int32") + d["kickoff_return_yards"]),
    "return_tds": ("punt_return_tds", "kickoff_return_tds",
                   lambda d: d["punt_return_tds"].astype("int32") + d["kickoff_return_tds"]),
}
_INPUT_LABELS = {"attempts": "attempts", "carries": "carries", "receptions": "catches", "targets": "targets",
                 "plays": "plays", "fg_att": "attempts", "fg_att_50": "attempts from 50+",
                 "fg_att_40_49": "attempts from 40–49", "pat_att": "extra points", "tackle_tries": "tackle attempts",
                 "punts": "punts", "punt_tries": "punts", "punt_returns": "punt returns", "kickoff_returns": "kickoff returns"}


def _needs(stats: list[Stat]) -> list[str]:
    cols = []
    for s in stats:
        cols += s.inputs
    return list(dict.fromkeys(cols))


def recorded(stat: Stat, season: int) -> bool:
    return not any(a <= season <= b for a, b in stat.gaps)


def floor(stat: Stat, q: Query) -> int:
    """Least volume for a rate. A playoff run is a few games, so it needs a quarter (a season) or a
    tenth (a career) of the regular-season volume."""
    if q.least:
        return q.least
    least = stat.floor[q.level]
    if q.season_type != "POST":
        return least
    return max(2, round(least * {"season": 0.25, "career": 0.1}.get(q.level, 1)))


def _plays(games: pd.DataFrame, keep: pd.Series, positions: tuple[str, ...]) -> pd.Series:
    """Games of the players mostly listed at these positions. A pass rusher can be a lineman one
    season and a linebacker the next, and a career total has to hold both."""
    d = games.loc[keep, ["player_id", "position"]]
    here = d["position"].isin(positions).groupby(d["player_id"], observed=True)
    share, latest = here.mean(), here.last()  # split evenly, the later listing decides
    return games["player_id"].isin(share[(share > 0.5) | ((share == 0.5) & latest)].index)


def _then(teams: pd.Series, seasons: pd.Series, codes: dict[tuple[str, int], str]) -> pd.Series:
    """Team codes ("LA/SF") as they were in each row's season ("STL/SF")."""
    teams = teams.astype(str)
    if not codes:
        return teams
    pairs = pd.DataFrame({"t": teams, "y": seasons}).drop_duplicates()
    old = {(t, y): "/".join(codes.get((c, int(y)), c) for c in t.split("/")) for t, y in zip(pairs["t"], pairs["y"])}
    return pd.Series([old[k] for k in zip(teams, seasons)], index=teams.index, dtype="object")


def with_inputs(games: pd.DataFrame, stats: list[Stat], id_cols: list[str]) -> pd.DataFrame:
    """These games with only the id columns and what the stats are added up from, derived columns worked out."""
    inputs = _needs(stats)
    return pd.DataFrame({**{c: games[c] for c in id_cols},
                         **{c: _DERIVED[c][-1](games) if c in _DERIVED else games[c] for c in inputs}})


def add_up(d: pd.DataFrame, stats: list[Stat], keys: list[str]) -> pd.DataFrame:
    """with_inputs() rows summed by key, with the games counted."""
    peaks = {s.column for s in stats if s.peak}
    by = d.groupby(keys, sort=False, observed=True)
    # min_count: a total over games that all lack the stat is "not recorded", not 0
    out = by[[c for c in _needs(stats) if c not in peaks]].sum(min_count=1)
    if peaks:
        out[list(peaks)] = by[list(peaks)].max()
    out["games"] = by.size()
    return out


def printed(values: pd.Series, stat: Stat) -> pd.Series:
    """The values as they are printed. Not .round(): 12.35 is stored a little low, so it prints as 12.3 and rounds to 12.4."""
    fmt = f".{_places(stat.fmt)}f"
    return pd.Series([float(format(v, fmt)) for v in values.astype("float64")], index=values.index, dtype="float64")


def places_of(values: pd.Series, stat: Stat, descending: bool) -> pd.Series:
    """Ranks on the printed value: two players both shown as 4.52 are tied to the reader."""
    return printed(values, stat).rank(method="min", ascending=not descending)


def run(q: Query, games: pd.DataFrame, limit: int | None = None, codes: dict[tuple[str, int], str] | None = None) -> Result:
    """Every game, season or career matching the query, best first. `games` is all_games(table).

    `team` and `opponent` are today's codes, for links and colours. With `codes`
    (warehouse.codes_then()), `team_then` and `opponent_then` are the ones to print."""
    w = q.subject
    shown = list(dict.fromkeys([q.sort or w.sort, *[k for k, _, _ in q.filters], *w.show]))
    stats = [w.stats[k] for k in shown]
    latest = int(games["season"].max()) if len(games) else FIRST_SEASON
    first, last = max(q.first, FIRST_SEASON), min(q.last, latest)

    keep = games["season"].between(first, last)
    if q.season_type != "ALL":
        keep &= games["season_type"] == q.season_type
    if q.team:
        keep &= games["team"] == q.team
    if q.opponent:
        keep &= games["opponent"] == q.opponent
    if q.player:
        keep &= games["player_id"] == q.player
    elif w.positions:
        keep &= _plays(games, keep, w.positions) if q.level == "career" else games["position"].isin(w.positions)
    # a season or career built on seasons that don't record a stat would be a false total
    decisive = [w.stats[k] for k in dict.fromkeys([shown[0], *[k for k, _, _ in q.filters]])]
    for s in decisive:
        for a, b in s.gaps:
            keep &= ~games["season"].between(a, b)
    id_cols = [c for c in ("player_id", "player_name", "position", "season", "week", "season_type", "game_id",
                           "team", "opponent", "venue") if c in games]
    # only the columns this question needs are copied: the defenders' table has 300,000 rows
    used = [c for i in _needs(stats) for c in (_DERIVED[i][:-1] if i in _DERIVED else (i,))]
    d = with_inputs(games[list(dict.fromkeys([*id_cols, *used]))][keep], stats, id_cols)
    if q.level == "game":
        out = d
        out["games"] = 1
    else:
        keys = ["player_id", "season"] if q.level == "season" else ["player_id"]
        out = add_up(d, stats, keys)
        by = d.groupby(keys, sort=False, observed=True)
        played = d["season"].astype("int32") * 100 + d["week"]
        if not played.is_monotonic_increasing:  # the export is in this order already
            d = d.loc[played.sort_values(kind="stable").index]
        ends = d.groupby(keys, sort=False, observed=True)
        out["player_name"] = ends["player_name"].last()
        if "position" in d:
            out["position"] = ends["position"].last()
        stints = d.drop_duplicates([*keys, "season", "team"]).sort_values(["season", "week"])
        if q.level == "career":  # each stint in the code of its own season: SD/NO, but DEN/LA
            told = stints.assign(team=_then(stints["team"], stints["season"], codes or {}))
            out["team_then"] = told.groupby(keys, observed=True)["team"].agg(lambda t: "/".join(dict.fromkeys(t)))
        out["team"] = stints.groupby(keys, sort=False, observed=True)["team"].first().astype(str)
        moved = stints[stints.duplicated(keys, keep=False)]
        if len(moved):
            out["team"] = moved.assign(team=moved["team"].astype(str)).groupby(keys, observed=True)["team"].agg(
                lambda t: "/".join(dict.fromkeys(t))).reindex(out.index).fillna(out["team"])
        out["first_season"], out["last_season"] = by["season"].min(), by["season"].max()
        out = out.reset_index()
        # a stat missing for part of the span is missing for the total
        for s in stats:
            for a, b in s.gaps:
                if not s.is_rate and s not in decisive:
                    hit = (out["first_season"] <= b) & (out["last_season"] >= a)
                    out.loc[hit, s.column] = float("nan")

    for s in stats:
        if s.key != s.column:
            out[s.key] = s.value(out)

    ok = pd.Series(True, index=out.index)
    minimum = []
    for s in decisive:
        if s.is_rate:
            least = floor(s, q)
            ok &= out[s.volume] >= least
            minimum.append(f"{least:,} {_INPUT_LABELS[s.volume]}")
    for key, op, v in q.filters:
        ok &= OPS[op][1](out[key], v)
    sort = stats[0]
    ok &= out[sort.key].notna()
    out = out[ok]
    if isinstance(out["player_name"].dtype, pd.CategoricalDtype):
        # text stored as codes sorts by code, which is the file's order: ties would be listed
        # differently in the two data modes
        names = out["player_name"].cat
        out = out.assign(player_name=names.set_categories(sorted(names.categories)))
    out = out.sort_values([sort.key, "season" if "season" in out else "last_season", "player_name"],
                          ascending=[not q.descending, False, True], kind="stable")
    out.insert(0, "rank", places_of(out[sort.key], sort, q.descending).astype(int))
    total = len(out)
    if limit is not None:
        out = out.head(limit)
    if q.level != "career":
        out = out.assign(team_then=_then(out["team"], out["season"], codes or {}))
    if q.level == "game":
        out = out.assign(opponent_then=_then(out["opponent"], out["season"], codes or {}))
    return Result(out.reset_index(drop=True), total, stats, " and ".join(dict.fromkeys(minimum)),
                  _gap_text(stats, decisive, first, last), (first, last))


def _places(fmt: str) -> int:
    m = re.search(r"\.(\d+)f", fmt)
    return int(m[1]) if m else 0


def years(first: int, last: int) -> str:
    return str(first) if first == last else f"{first}–{last}"


def _gap_text(stats, decisive, first, last) -> list[str]:
    out = []
    for s in stats:
        missing = [(max(a, first), min(b, last)) for a, b in s.gaps if a <= last and b >= first]
        if missing:
            when = " and ".join(years(a, b) for a, b in missing)
            out.append(f"{s.label}: not recorded {when}" + (", so those seasons are left out" if s in decisive else ""))
    return out


# --- in words -----------------------------------------------------------------------------

def value_text(stat: Stat, v) -> str:
    return "–" if pd.isna(v) else format(float(v), stat.fmt)


def filter_text(q: Query) -> list[str]:
    out = []
    for key, op, v in q.filters:
        s = q.subject.stats[key]
        n = format(v, ",.0f") if v == int(v) else f"{v:g}"
        if s.peak or s.formula:
            out.append(f"a {_lower_label(s)} of {n} or {'more' if op == 'gte' else 'less'}")
        elif op == "lte" and v == 0 and not s.is_rate:
            out.append(f"no {_lower_label(s)}")
        elif op == "gte":
            out.append(f"{n}+ {_lower_label(s)}")
        else:
            out.append(f"{_lower_label(s)} of {n} or {'lower' if s.is_rate else 'fewer'}")
    return out


def _lower_label(s: Stat) -> str:
    t = s.label
    return t if t.split()[0].isupper() or t.startswith(("QB", "EPA")) else t[0].lower() + t[1:]


def _span(q: Query) -> str:
    """ " in the playoffs since 2010": what narrows the games, when something does. A career list
    always says where it starts, because some careers began before the data."""
    if q.first == q.last:
        when = f" in {q.first}"
    elif q.last != 9999:
        when = f" from {q.first} to {q.last}"
    elif q.first != FIRST_SEASON or q.level == "career":
        when = f" since {q.first}"
    else:
        when = ""
    return (" in the playoffs" if q.season_type == "POST" else "") + when


def title(q: Query) -> str:
    """ "QB games with 300+ pass yards and 3+ pass TDs since 2010"."""
    w, conds = q.subject, filter_text(q)
    noun = {"game": f"{w.one} games", "season": f"{w.one} seasons", "career": w.label}[q.level]
    text = noun[0].upper() + noun[1:]
    if conds:
        conds = ", ".join(conds[:-1]) + " and " + conds[-1] if len(conds) > 1 else conds[0]
        return f"{text} with {conds}{_span(q)}"
    s = q.sort_stat
    rate = s.is_rate or s.peak
    word = (("Highest" if rate else "Most") if q.descending else ("Lowest" if rate else "Fewest"))
    # "Longest field goal" already says it
    lead = s.label if s.peak and q.descending else f"{word} {_lower_label(s)}"
    within = {"game": " in a game", "season": " in a season", "career": ""}[q.level]
    if q.level == "season" and q.first == q.last:
        within = ""  # "Most sacks in 2026", not "in a season in 2026"
    return lead + within + _span(q)


def scope(q: Query, r: Result, names: dict[str, str] | None = None) -> str:
    """Everything that decided the rows besides the title: who, when, which games, least volume."""
    names = names or {}
    who = str(r.rows["player_name"].iloc[0]) if q.player and len(r.rows) else q.subject.label
    parts = [who, f"{years(*r.seasons)} {TYPES[q.season_type]}"]
    if q.team:
        parts.append(f"for the {names.get(q.team, q.team)}")
    if q.opponent:
        parts.append(f"against the {names.get(q.opponent, q.opponent)}")
    if r.minimum:
        parts.append(f"minimum {r.minimum}")
    return " · ".join(parts)
