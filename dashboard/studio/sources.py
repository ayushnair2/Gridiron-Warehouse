"""Spec -> Content: one function per source, reading the tables and calculations its page reads.

A source gets the URL's arguments, checks each against a closed list, and returns every part a
graphic could draw. Text from the URL only ever chooses; no number, name or label comes from it.
What can't be drawn raises NoGraphic, whose message is the sentence the Studio shows.

`warehouse` is passed in, and modules bound to it are imported where they are used, so one process
can serve a different warehouse (the tests do).
"""

import re
import unicodedata
from dataclasses import dataclass, replace
from functools import partial

import pandas as pd
import streamlit as st

import awardnotes
import charts
import defence
import finder
import finderui as fu
import gamepage as gp
import metrics
import passingmap
import search
import seasonhub as hub
import situations
import standout
import standoutui as su
import teamstats
import theme
from components import link, span
from studio.model import (CREDIT, PFR_CREDIT, Card, Content, Figure, Game, Line, PassMap, Point, Row, Scatter, Spec, Trend, Zone)

KEEP = 25           # rows held for a leaderboard; a graphic shows at most 15
ROLLING = 4         # games in Compare's moving average
EPA_NOTE = "EPA = expected points added: how much plays changed the points a team could expect to score."
ESTIMATE = "Model estimate, not odds: what a model trained on past seasons expects."


class NoGraphic(Exception):
    """The message is a sentence for the visitor."""


@dataclass(frozen=True)
class Built:
    content: Content
    href: str           # the page the data came from
    page: str           # its name
    opens: str = ""     # the template a link without one opens on


def _rank_text(n: int, of: int, who: str = "") -> str:
    return f"{theme.ordinal(int(n))} of {of}{f' {who}' if who else ''}"


def say(v, fmt: str) -> str:
    """A number as the pages print it: a dash for a missing one, no sign on a rounded zero."""
    if v is None or pd.isna(v):
        return "–"
    s = format(v, fmt)
    return s.lstrip("-") if s.startswith("-") and not s.strip("-0.,%") else s


def _file(*parts) -> str:
    text = unicodedata.normalize("NFKD", " ".join(str(p) for p in parts if p)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:70].rstrip("-") or "graphic"


def _round(week, game_type: str) -> str:
    """The round of one game: "Week 5", "Conference championship"."""
    return gp.round_name(week, game_type).replace("championships", "championship")


def _lower(label: str) -> str:
    return label if label.split()[0].isupper() else label[0].lower() + label[1:]


def _some(text) -> str:
    return "" if pd.isna(text) else str(text)


# --- arguments ------------------------------------------------------------------------------------

def _pick(a: dict, key: str, allowed, default: str) -> str:
    return a.get(key, "") if a.get(key, "") in allowed else default


def _year(a: dict, have) -> int:
    """The season asked for, the latest without one. A season the data lacks isn't swapped for another."""
    have = sorted({int(y) for y in have})
    if not have:
        raise NoGraphic("This data isn't loaded here yet. It arrives with the next weekly update.")
    v = a.get("season", "")
    if not v:
        return have[-1]
    if v.isascii() and v.isdigit() and int(v) in have:
        return int(v)
    raise NoGraphic(f"There is no data for that season. These seasons have it: {finder.years(have[0], have[-1])}.")


def _loaded(d: pd.DataFrame, what: str) -> pd.DataFrame:
    if d.empty:
        raise NoGraphic(f"{what} aren't in the data loaded here yet. They arrive with the next weekly update.")
    return d


# --- words and colours shared by the sources ------------------------------------------------------

def _updated(w) -> str:
    g = w.team_games()
    if g.empty:
        return ""
    return f"Data through {w.week_words()} of {teamstats.current_week(g)[0]}"


def _season_words(w, season: int) -> str:
    """ "2023 regular season", or how far a season still being played has got."""
    g = w.team_games()
    if len(g):
        now, week = teamstats.current_week(g)
        if season == now and week < 18 and not ((g["season"] == now) & (g["season_type"] == "POST")).any():
            return f"{season} regular season through {w.week_words()}"
    return f"{season} regular season"


class _Teams:
    """Team colours, and the names and codes teams had in a given season."""

    def __init__(self, w):
        self.w, self.info, self._then = w, w.teams(), {}

    def color(self, team, primary: bool = False) -> str:
        if team not in self.info.index:
            return ""
        r = self.info.loc[team]
        return r["color"] if primary else theme.identity_color(r["color"], r["color2"])

    def names(self, season: int, column: str = "team_name") -> dict[str, str]:
        if season not in self._then:
            self._then[season] = self.w.teams_in(season)
        return self._then[season][column].to_dict()

    def name(self, team, season: int, column: str = "team_name") -> str:
        return self.names(season, column).get(team, str(team))

    def code(self, teams, season: int) -> str:
        """Team codes as they were that season ("STL" for the 2000 Rams)."""
        return self.w.team_then(str(teams), season)


def _ranked(d: pd.DataFrame, column: str, fmt: str, up: bool, name, detail, color, extra=lambda r: ()) -> dict:
    """Content's ranking fields from rows already in order. A rank is by the printed value: two rows
    that print alike are level to the reader."""
    d = d[d[column].notna()]
    texts = [say(v, fmt) for v in d[column]]
    shown = pd.Series([float(t.replace(",", "").rstrip("%")) for t in texts], dtype="float64")
    ranks = shown.rank(method="min", ascending=not up).astype(int).tolist()
    rows = tuple(Row(ranks[i], str(name(r)), detail(r), float(r[column]), texts[i], color(r), tuple(extra(r)))
                 for i, (_, r) in enumerate(d.head(KEEP).iterrows()))
    rest = ranks[len(rows):]
    return {"rows": rows, "more_rows": len(rest), "more_tied": sum(k == ranks[len(rows) - 1] for k in rest) if rest else 0,
            "rows_lower_better": not up}


def _running(run: pd.DataFrame, named: list[str], y_title: str, fmt: str) -> Trend:
    """Running totals by week (id, name, week, cum): `named` in front, the rest behind."""
    lines = {i: tuple(zip(g["week"].astype(float), g["cum"].astype(float))) for i, g in run.sort_values("week").groupby("id", sort=False)}
    names = run.drop_duplicates("id").set_index("id")["name"]
    weeks = sorted(run["week"].unique())
    return Trend(tuple(Line(str(names[i]), lines[i]) for i in named if i in lines), "Week", y_title, fmt,
                 tuple((float(x), f"W{x}") for x in weeks),
                 tuple(Line("", p) for i, p in lines.items() if i not in named), True)


# --- any question over every game -----------------------------------------------------------------

def _finder(a: dict, w, t: str) -> Built:
    teams = _Teams(w)
    q = finder.parse(a, teams.info.index)
    _loaded(w.all_games(q.subject.table), "The all-seasons tables")
    r = fu.answer(q).result  # the answer the Stat Finder, Records and Search keep: its first rows and the count of all
    if r.rows.empty:
        raise NoGraphic("Nothing matches these filters, so there is nothing to draw.")
    first = r.stats[0]
    rows = r.rows
    if q.player:  # a player's own rows, named by when they happened
        who = str(rows["player_name"].iloc[0])
    played = w.games()
    kinds = dict(zip(played["game_id"], played["game_type"])) if q.level == "game" and len(played) else {}

    def when(x):
        if q.level == "career":
            return finder.years(int(x["first_season"]), int(x["last_season"]))
        if q.level == "season":
            return str(x["season"])
        return f"{_round(x['week'], kinds.get(x['game_id'], 'REG'))}, {x['season']}"

    def team(x):
        code = x["team_then"]
        return code if code.count("/") < 3 else f"{code.count('/') + 1} teams"

    def detail(x):
        against = ""
        if q.level == "game":
            against = f" {'@' if x['venue'] == '@' else 'v'} {x['opponent_then']}"
        where = [x["position"]] if q.subject.positions is None and "position" in x or q.who == "DEF" else []
        return " · ".join([*map(_some, where), team(x), *([] if q.player else [when(x)])]) + against
    # a wide graphic has room for more columns: those recorded in every season it covers
    more = [s for s in r.stats[1:] if not any(b >= r.seasons[0] and a <= r.seasons[1] for a, b in s.gaps)]

    def extra(x):
        return [(s.label, finder.value_text(s, x[s.key])) for s in more][:4]
    ranked = _ranked(rows, first.key, first.fmt, q.descending, (lambda x: when(x)) if q.player else lambda x: x["player_name"],
                     detail, lambda x: teams.color(str(x["team"]).split("/")[-1]), extra)
    last = ranked["rows"][-1]
    ranked |= {"more_rows": r.total - len(ranked["rows"]), "more_tied": int(rows["tied"].iloc[len(ranked["rows"]) - 1])
               - sum(x.rank == last.rank for x in ranked["rows"])}
    title = finder.title(q)
    if q.player:
        title = f"{who}: {title if q.filters or title.split()[0].isupper() else title[0].lower() + title[1:]}"
    names = teams.info["team_name"].to_dict()
    scope = finder.scope(q, r, names)
    if q.filters:
        scope += " · " + ", ".join(finder.filter_text(q))
    # a season still being played is part of the span: say how far it has got
    so_far = _season_words(w, r.seasons[1]).partition(" through ")[2] if q.season_type != "POST" else ""
    span_ = f"{finder.years(*r.seasons)} {finder.TYPES[q.season_type]}"
    if so_far and r.seasons[0] == r.seasons[1]:
        scope, span_ = scope.replace(span_, f"{span_} through {so_far}"), f"{span_} through {so_far}"
    elif so_far:
        scope += f" · {r.seasons[1]} through {so_far}"
    notes = [g for g in r.gaps if g.startswith((*[f"{s.label}:" for s in r.stats if s.key in {first.key, *[f[0] for f in q.filters]}],))]
    if "epa" in first.key:
        notes.append(EPA_NOTE)
    c = Content(title, span_[0].upper() + span_[1:], scope, _updated(w), tuple(notes), first.label, **ranked,
                file=_file(title))
    if q.player and q.level == "season" and len(rows) > 1:
        d = rows.sort_values("season")
        c = replace(c, trend=_by_season(who, zip(d["season"], d[first.key]), first.label, first.fmt))
    return Built(c, f"stat-finder?{q.url().partition('?')[2]}", "the Stat Finder")


def _ranks(a: dict, w, t: str) -> Built:
    """One stat of Where They Rank: the whole ranking that a player's place comes from."""
    _loaded(w.all_games("offence"), "The all-seasons tables")
    latest = teamstats.current_week(w.team_games())[0]
    ask = standout.parse(a, latest)
    table = _pick(a, "table", standout.TABLES, "offence")
    if not ask.player:
        raise NoGraphic("This link doesn't name a player.")
    window = standout.window(ask, latest)
    found = standout.board(a.get("stat", ""), table, ask, su.load(table, window))
    if not found:
        raise NoGraphic("There is no ranking for that player, stat and period. Where They Rank lists the ones there are.")
    line, d = found
    teams, s, when = _Teams(w), line.stat, standout.when_text(ask, latest)
    up = (s.better > 0) != line.weak
    ranked = _ranked(d, s.key, s.fmt, up, lambda r: r["player_name"], lambda r: f"{r['team']} · {su.count_text(int(r['games']), 'games')}", lambda r: teams.color(str(r["team"])))
    word = s.label if s.peak else f"{('Highest' if up else 'Lowest') if s.is_rate else 'Most' if up else 'Fewest'} {_lower(s.label)}"
    title = f"{word}, {line.group.label} {when}"
    name = d.at[ask.player, "player_name"]
    notes = [EPA_NOTE] if "epa" in s.key else []
    if ask.when == "last":
        mine = d.loc[ask.player]
        if mine["began"]:
            notes.append(f"{name}'s games: {standout.last_games_text(ask.games, mine['began'], mine['ended'], int(mine['this_season']), latest)}.")
        notes.append(f"Each player's own last {ask.games} games, for players with one in {latest}.")
    scope = (f"{line.group.label[0].upper()}{line.group.label[1:]} · {finder.TYPES[ask.season_type]} {when.partition(' in the playoffs')[0].partition(', playoffs')[0]}"
             f" · minimum {su.least_text(line)}" + (", or as many as " + name if line.unit == "games" and up and ask.when != "last" else ""))
    c = Content(title, f"{name} is {line.place}", scope, _updated(w), tuple(notes), s.label, **ranked, file=_file(name, s.label))
    return Built(c, link("ranks", **ask.params()), "Where They Rank")


def _by_season(name: str, points, label: str, fmt: str) -> Trend:
    pts = tuple((float(x), float(y)) for x, y in points if pd.notna(y))
    return Trend((Line(name, pts),), "Season", label, fmt.lstrip("+"), tuple((x, str(int(x))) for x, _ in pts))


# --- offence: one player --------------------------------------------------------------------------

TILE_NAMES = {"Pass TD": "Pass TDs", "Rush TD": "Rush TDs", "Rec TD": "Rec TDs", "Completion": "Completion %"}


def _seasons(w) -> pd.DataFrame:
    return _loaded(w.season_table(), "Season stats")


def _row_of(seasons: pd.DataFrame, a: dict) -> pd.Series:
    mine = seasons[seasons["player_id"] == a.get("player", "")]
    if mine.empty:
        raise NoGraphic("No player with that id has regular-season games in the data.")
    if a.get("season", "") and not (mine["season"].astype(str) == a["season"]).any():
        raise NoGraphic(f"{mine['player_name'].iloc[0]} has no regular-season games in that season. "
                        f"Seasons with games: {', '.join(map(str, sorted(mine['season'])))}.")
    return mine[mine["season"] == _year(a, mine["season"])].iloc[0]


def _jersey(v) -> str:
    return "" if pd.isna(v) else str(int(v))


def _player(a: dict, w, t: str) -> Built:
    seasons, teams = _seasons(w), _Teams(w)
    row = _row_of(seasons, a)
    pid, season, name = row["player_id"], int(row["season"]), row["player_name"]
    group = row["group"] if pd.notna(row["group"]) else None
    ref = metrics.comparison_group(seasons, season, group) if group else seasons.iloc[:0]
    names, when = metrics.GROUP_NAMES.get(group, "players"), _season_words(w, season)

    def pct(column):
        if not column or not row["qualified"] or ref.empty:
            return None
        p = metrics.percentile(row[column], ref[column])
        return None if pd.isna(p) else p
    figures = tuple(Figure(TILE_NAMES.get(label, label), text, sub, None if not column else float(row[column]), pct(column))
                    for label, text, sub, column in metrics.season_tiles(row, group, ref))
    games = f"{int(row['games'])} game{'' if row['games'] == 1 else 's'}"
    # a player who moved is listed under the last team, as on the page
    moved = f" · played for {teams.code(row['teams'], season).replace('/', ', then ')}" if "/" in row["teams"] else ""
    card = Card(name, f"{teams.name(row['last_team'], season)} · {_some(row['position']) or '?'} · {season} · {games}{moved}",
                figures, teams.color(row["last_team"], True), _jersey(row["jersey_number"]))
    ranked = (f"ranks among {len(ref)} qualified {names} ({metrics.qualifier_text(group)})" if group and len(ref) and row["qualified"] else "")
    below = "" if row["qualified"] or not group else f"Below the qualifier ({metrics.qualifier_text(group)}), so not ranked."
    title, sub, scope, notes = f"{name}, {season}", when, " · ".join(filter(None, [when, ranked])), [below, EPA_NOTE]

    # week by week: this player, the best of the others, everyone qualified behind
    trend, weeks = None, w.player_weeks(season)
    if len(weeks) and (weeks["player_id"] == pid).any():
        last = int(weeks["week"].max())
        run = teamstats.running_epa(weeks, [*ref["player_id"], pid], last)
        run["name"] = run["id"].map(seasons[seasons["season"] == season].set_index("player_id")["player_name"])
        best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
        trend = _running(run, [pid, *best], "Total EPA so far", ".0f")
        if t == "trend":
            title, sub = f"{name}'s {season}, week by week", "Total EPA added up after each week"
            scope = f"{when}" + (f" · grey lines: qualified {names} ({metrics.qualifier_text(group)})" if len(ref) else "")

    zones, field_, unknown = None, None, 0
    if group and season >= passingmap.FIRST_SEASON and len(zones := w.passing_zones(season)):
        role = "passer" if group == "QB" else "receiver"
        cells, unknown = passingmap.compare(zones, role, pid)
        if cells["attempts"].sum():
            by = _pick(a, "by", passingmap.MEASURES, "epa")
            field_ = _passmap(cells, by, "throw" if role == "passer" else "target")
            if t == "map":
                unit, n = "throws" if role == "passer" else "targets", int(cells["attempts"].sum())
                title = f"Where {name} {'threw' if role == 'passer' else 'was thrown to'}, {season}"
                sub = {"epa": "EPA on each {}", "cmp": "How often the {} was completed", "share": "Where the {}s went"}[by].format(
                    unit[:-1]) + ", against the league in the same zone"
                scope = f"{when} · {n} {unit} with a recorded zone · league = every {unit[:-1]} that season"
                notes = [f"{unknown} more had no recorded zone and are left out." if unknown else "",
                         f"Zones under {passingmap.SHADE_FLOOR} {unit} aren't coloured. Most zones hold few, so read them as what "
                         "happened, not as skill.", EPA_NOTE if by == "epa" else ""]
    c = Content(title, sub, scope, _updated(w), tuple(filter(None, notes)), card=card, trend=trend, passmap=field_,
                file=_file(name, season))
    view = "map" if t == "map" else None
    return Built(c, link("player", player=pid, season=season, view=view), f"{name}'s page")


def _passmap(cells: pd.DataFrame, by: str, unit: str) -> PassMap:
    label, near, far, _ = passingmap.MEASURES[by]
    out = []
    for depth, direction in cells.index:
        z = cells.loc[(depth, direction)]
        n, gap = int(z["attempts"]), z[f"{by}_diff"]
        lines = [f"{n} {unit}{'' if n == 1 else 's'}"]
        if n:
            lines += [f"{z['cmp']:.0f}% complete", f"{z['epa']:+z.2f} EPA each"]
        if by == "share" and pd.notna(z["share"]):
            lines.insert(1, f"{z['share']:.1f}% of {unit}s")
        out.append(Zone(depth, direction, None if pd.isna(gap) else float(gap), passingmap._gap(by, gap), tuple(lines),
                        passingmap._unshaded(z, by)))
    words = {"epa": f"EPA per {unit}", "cmp": "Completion %", "share": f"Share of {unit}s, in points"}[by]
    return PassMap(tuple(out), f"{words}, against the league", (near, far))


# --- offence: side by side ------------------------------------------------------------------------

COMPARE_NAMES = {"INT": "Interceptions", "Pass TD": "Pass TDs", "Rush TD": "Rush TDs", "Rec TD": "Rec TDs"}


def _compare(a: dict, w, t: str) -> Built:
    seasons, teams = _seasons(w), _Teams(w)
    keyed = seasons[seasons["group"].notna()]
    keyed = keyed.set_index(keyed["player_id"] + ":" + keyed["season"].astype(str))
    keys = [k for k in dict.fromkeys(a.get("p", "").split(",")) if k in keyed.index][:4]
    if keys:
        pos = keyed.at[keys[0], "group"]
        keys = [k for k in keys if keyed.at[k, "group"] == pos]
    if len(keys) < 2:
        raise NoGraphic("A comparison needs two player-seasons at the same position. Pick them on the Compare page.")
    rows = keyed.loc[keys]
    same = rows["season"].nunique() == 1
    names = {k: r["player_name"] if same and (rows["player_name"] == r["player_name"]).sum() == 1 else f"{r['player_name']} {r['season']}"
             for k, r in rows.iterrows()}
    spec = metrics.compare_rows(pos)
    refs = {y: metrics.comparison_group(seasons, y, pos) for y in rows["season"].unique()}

    def side(k):
        r = rows.loc[k]
        code = teams.code(r["teams"], int(r["season"]))
        return Card(r["player_name"], f"{code} · {r['season']}", tuple(
            Figure(COMPARE_NAMES.get(label, label), say(r[c], fmt),
                   "" if c == "games" else metrics.rank_text(r, c, refs[r["season"]], pos, up, fmt=fmt).removesuffix(f" {metrics.GROUP_NAMES[pos]}"),
                   None if pd.isna(r[c]) else float(r[c]), neutral=c == "games") for c, label, fmt, up in spec),
            teams.color(r["last_team"], True), _jersey(r["jersey_number"]))
    title = " vs ".join(names[k] for k in keys)
    years = sorted(int(y) for y in rows["season"].unique())
    when = _season_words(w, years[0]) if same else f"{', '.join(map(str, years))} regular seasons"
    below = [names[k] for k in keys if not rows.at[k, "qualified"]]
    notes = [f"Below the qualifier, so not ranked: {', '.join(below)}." if below else ""]
    sub, scope = (when if same else "Two seasons, side by side"), f"{when} · ranks among qualified {metrics.GROUP_NAMES[pos]} ({metrics.qualifier_text(pos)})"

    lines = []
    for k in keys:
        g = w.game_log(rows.at[k, "player_id"], int(rows.at[k, "season"]))
        g = g[g["season_type"] == "REG"] if len(g) else g
        if len(g):
            v = g["epa"].rolling(ROLLING, min_periods=1).mean()
            lines.append(Line(names[k], tuple((float(i), float(x)) for i, x in enumerate(v, start=1))))
    trend = Trend(tuple(lines), "Game of the season", "EPA per game", ".1f", zero=True) if lines else None
    if t == "trend" or len(keys) != 2:
        sub, scope = f"EPA per game, average of the last {ROLLING} games", f"{when} · {metrics.GROUP_NAMES[pos]}"
        notes = [EPA_NOTE]
    epa = rows.sort_values("total_epa", ascending=False)
    ranked = _ranked(epa, "total_epa", ".1f", True, lambda r: r["player_name"],
                     lambda r: f"{teams.code(r['teams'], int(r['season']))} · {r['season']} · {int(r['games'])} games", lambda r: teams.color(r["team"]))
    if t in ("leaderboard", "stat"):
        sub, notes = f"Total EPA, {when}", [EPA_NOTE]
        scope = f"{when} · {metrics.GROUP_NAMES[pos]} · only the players compared"
    c = Content(title, sub, scope, _updated(w), tuple(filter(None, notes)), "Total EPA", **ranked,
                versus=tuple(side(k) for k in keys) if len(keys) == 2 else (),
                lower_better=frozenset(COMPARE_NAMES.get(label, label) for _, label, _, up in spec if not up), trend=trend, file=_file(title))
    return Built(c, link("compare", pos=pos, p=",".join(keys)), "Compare", "versus" if len(keys) == 2 else "trend")


# --- offence: a season's leaders and scatter ------------------------------------------------------

# counts Home ranks everyone on, whatever the position
BOARDS = {"passing_yards": ("Passing yards", ",.0f"), "rushing_yards": ("Rushing yards", ",.0f"),
          "receiving_yards": ("Receiving yards", ",.0f"), "total_epa": ("Total EPA", ".1f")}
XY = {"QB": ("epa_per_dropback", "pass_yds_pg"), "RB": ("rush_epa_per_carry", "rush_yds_pg"),
      "WR": ("rec_epa_per_target", "targets_pg"), "TE": ("rec_epa_per_target", "targets_pg")}
BESIDE = {"QB": [("games", "G"), ("passing_yards", "Yards"), ("passing_tds", "TD"), ("interceptions", "INT")],
          "RB": [("games", "G"), ("carries", "Carries"), ("rushing_yards", "Yards"), ("rushing_tds", "TD")],
          "WR": [("games", "G"), ("receptions", "Rec"), ("receiving_yards", "Yards"), ("receiving_tds", "TD")]}
BESIDE["TE"] = BESIDE["WR"]
LONG = {"EPA / dropback": "EPA per dropback", "Yards / attempt": "Yards per attempt", "TD %": "Touchdown %", "INT %": "Interception %",
        "Pass yds / game": "Pass yards per game", "EPA / carry": "EPA per carry", "Yards / carry": "Yards per carry",
        "Rush yds / game": "Rush yards per game", "EPA / target": "EPA per target", "Yards / target": "Yards per target",
        "Targets / game": "Targets per game", "Rec yds / game": "Receiving yards per game", "EPA / play": "EPA per play"}


def _metric_name(key: str) -> str:
    label = metrics.METRICS[key].label
    return LONG.get(label, label)


def _leaders(a: dict, w, t: str) -> Built:
    seasons, teams = _seasons(w), _Teams(w)
    season = _year(a, seasons["season"])
    when = _season_words(w, season)
    now = seasons[seasons["season"] == season]
    pos = _pick(a, "pos", [*metrics.GROUPS, "ALL"], "QB")
    group = None if pos == "ALL" else pos
    limits = []
    if group:
        keys = metrics.POSITION_METRICS[pos]
        by = _pick(a, "by", [*keys, *(["cpoe"] if pos == "QB" and season >= 2006 else [])], keys[0])
        column, rate = metrics.QUALIFIER[pos]
        v = a.get("min", "")
        # up to the Explorer slider's own top
        least = min(float(v), round(rate * 3, 2)) if re.fullmatch(r"\d{1,3}(\.\d{1,4})?", v, re.ASCII) else rate
        d = now[(now["group"] == pos) & (now[column] >= least * now["team_games"])]
        limits.append(f"minimum {least:g} {column} per team game" if least else "no minimum")
        who = metrics.GROUP_NAMES[pos]
        d, m = (_with_cpoe(d, w, season), ("CPOE", "+.2f", True)) if by == "cpoe" else \
            (d, (_metric_name(by), metrics.METRICS[by].fmt, metrics.METRICS[by].higher_is_better))
    else:
        by = _pick(a, "by", BOARDS, "total_epa")
        d, m, who = now, (*BOARDS[by], True), "players"
        limits.append("every position" + ("" if a.get("main") else ", no minimum"))
    label, fmt, up = m
    wanted = [c for c in dict.fromkeys(a.get("team", "").split(",")) if c in teams.info.index]
    if wanted:  # a player who moved counts for every team played for, as in the Explorer
        d = d[d["teams"].str.split("/").map(lambda ts: bool(set(ts) & set(wanted)))]
        limits.append(f"played for the {', the '.join(teams.name(c, season, 'team_nick') for c in wanted)}")
    elif a.get("main", "") in teams.info.index:  # a team page lists players under the team they played most for
        d = d[(d["team"] == a["main"]) & (d["plays"] >= metrics.TEAM_LIST_MIN * d["team_games"])]
        limits.append(f"at least {metrics.TEAM_LIST_MIN} plays per team game")
        limits.append(f"played most for the {teams.name(a['main'], season, 'team_nick')}")
    d = d.dropna(subset=[by]).sort_values(by, ascending=not up, kind="stable")
    if d.empty:
        raise NoGraphic(f"No {who} match these filters, so there is nothing to draw.")

    def detail(r):
        bits = [_some(r["position"])] * (not group) + [teams.code(r["teams"], season)]
        return " · ".join([*bits, f"{int(r['games'])} game{'' if r['games'] == 1 else 's'}"])
    beside = [(c, s) for c, s in BESIDE.get(pos, [("epa_per_play", "EPA/play")]) if c not in (by, "games")]
    ranked = _ranked(d, by, fmt, up, lambda r: r["player_name"], detail, lambda r: teams.color(r["team"]),
                     lambda r: [(s, say(r[c], ".3f" if c == "epa_per_play" else ",.0f")) for c, s in beside])
    team = f"{teams.name(wanted[0] if len(wanted) == 1 else a['main'], season, 'team_nick')} " if len(wanted) == 1 or not wanted and len(limits) > 1 else ""
    title = (f"Top {team}{who} by {_lower(label)}, {season}" if up else f"Lowest {_lower(label)}, {team}{who}, {season}")
    if not group and by != "total_epa":
        title = f"{label} leaders, {team}{season}"
    sub, notes = when, [EPA_NOTE if "epa" in by else ""]
    if by == "cpoe":
        notes = ["CPOE = completion % over expected: completions against how hard the throws were. Approximate: each game's figure, weighted by attempts."]
    scope = " · ".join([metrics.GROUP_NAMES[pos] if group else "All players", when, *limits])

    plot = None
    if group:
        keys = metrics.POSITION_METRICS[pos]
        x, y = _pick(a, "x", keys, XY[pos][0]), _pick(a, "y", keys, XY[pos][1])
        p = d.dropna(subset=[x, y])
        mx, my = metrics.METRICS[x], metrics.METRICS[y]
        if len(p):
            named = charts.standouts(p, x, y, 10, mx.higher_is_better, my.higher_is_better)
            plot = Scatter(tuple(Point(r["player_name"], float(r[x]), float(r[y]), i in named) for i, r in p.iterrows()),
                           _metric_name(x), _metric_name(y), mx.fmt, my.fmt, mx.higher_is_better, my.higher_is_better,
                           "better at both" if x != y else "")
        if t == "scatter":
            title = f"{_metric_name(y)} against {_lower(_metric_name(x))}: {team}{who}, {season}"
            sub, notes = "Each dot is one player; the names stand out most", [EPA_NOTE if "epa" in x + y else ""]
    trend = None
    if by == "total_epa" and len(weeks := w.player_weeks(season)):
        last, top = int(weeks["week"].max()), d.head(40)
        run = teamstats.running_epa(weeks, top["player_id"].tolist(), last)
        run["name"] = run["id"].map(top.set_index("player_id")["player_name"])
        trend = _running(run, top["player_id"].head(5).tolist(), "Total EPA so far", ".0f")
        if t == "trend":
            title, sub = f"The race for most EPA, {team}{season}", "Total EPA added up after each week, top five named"
            scope += f" · grey lines: the rest of the top {len(top)}" if len(top) > 5 else ""
    c = Content(title, sub, scope, _updated(w), tuple(filter(None, notes)), label, **ranked, scatter=plot, trend=trend, file=_file(title))
    if not group:
        main = a.get("main", "")
        return Built(c, link("teams", team=main, season=season) if main in teams.info.index and not wanted else "./",
                     "the team's page" if main in teams.info.index and not wanted else "Home")
    if by == "cpoe" or a.get("on") == "qb":
        return Built(c, link("qb-efficiency", season=season), "QB Efficiency")
    return Built(c, link("explorer", season=season, pos=pos), "the Explorer")


def _with_cpoe(d: pd.DataFrame, w, season: int) -> pd.DataFrame:
    q = w.qb_seasons()
    q = q[q["SEASON"] == season].set_index("PLAYER_ID")
    d = d[d["player_id"].isin(q.index)]
    return d.assign(cpoe=d["player_id"].map(q["CPOE"]))


def _risers(a: dict, w, t: str) -> Built:
    window = 4
    seasons, teams, g = _seasons(w), _Teams(w), _loaded(w.team_games(), "Games")
    season, week = teamstats.current_week(g)
    now = seasons[seasons["season"] == season].set_index("player_id", drop=False)
    d = teamstats.risers(w.player_weeks(season), now["group"], week, window)
    d = d.join(now[["player_name", "teams", "team"]], how="inner") if len(d) else d
    if d.empty:
        raise NoGraphic("There aren't enough games yet to compare two spans of the season.")
    floors = ", ".join(f"{k} {n}" for k, n in teamstats.RISER_MIN_PER_WEEK.items())
    ranked = _ranked(d, "change", "+.0f", True, lambda r: r["player_name"],
                     lambda r: f"{r['group']} · {teams.code(r['teams'], season)} · {r['pct_before']:.0f} → {r['pct_recent']:.0f}",
                     lambda r: teams.color(r["team"]),
                     lambda r: [("EPA/play before", say(r["epa_play_before"], "+.3f")), ("since", say(r["epa_play_recent"], "+.3f"))])
    title = f"Who is rising, {season}"
    c = Content(title, f"Change in percentile of EPA per play: last {window} weeks against weeks 1–{week - window}",
                f"{_season_words(w, season)} · plays per week needed in both spans: {floors}", _updated(w),
                ("Percentile = the share of players at the position, with a regular role in that span, this one beat.", EPA_NOTE),
                "change in percentile", **ranked, file=_file(title))
    return Built(c, "./", "Home")


CAREER_USAGE = {"target_share": ("Target share", ".1%"), "air_yards_share": ("Air-yards share", ".1%"),
                "depth_of_target": ("Depth of target", ".1f")}


def _career(a: dict, w, t: str) -> Built:
    """One stat, season by season, for one player."""
    seasons, teams = _seasons(w), _Teams(w)
    mine = seasons[seasons["player_id"] == a.get("player", "")].sort_values("season")
    if mine.empty:
        raise NoGraphic("No player with that id has regular-season games in the data.")
    counts = {c: (label, fmt) for c, label, fmt, _ in (s for s in search.STATS.values())}
    by = _pick(a, "by", [*metrics.METRICS, *counts, *CAREER_USAGE], "total_epa")
    pid, name = mine["player_id"].iloc[0], mine["player_name"].iloc[-1]
    notes = [EPA_NOTE if "epa" in by else ""]
    if by in CAREER_USAGE:
        label, fmt = CAREER_USAGE[by]
        u = _loaded(w.receiver_usage(), "Receiver usage figures")
        mine = u[u["player_id"] == pid].merge(mine[["season", "teams", "team", "games"]], on="season").sort_values("season")
        if mine[by].isna().any():
            notes.append("Air yards weren't recorded before 2006, so those seasons are left out.")
        notes.append("In games the player was targeted in." if by != "depth_of_target" else "How far downfield the targets were thrown, in yards.")
    elif by in counts:
        label, fmt = counts[by]
    else:
        label, fmt = _metric_name(by), metrics.METRICS[by].fmt
    label = label[0].upper() + label[1:]
    mine = mine.dropna(subset=[by])
    if mine.empty:
        raise NoGraphic(f"No {_lower(label)} is recorded for {name}.")
    up = by not in search.LOWER_IS_BETTER and (by not in metrics.METRICS or metrics.METRICS[by].higher_is_better)
    if "epa" in by and mine["season"].min() <= 2000:
        notes.append("EPA runs on a slightly wider scale in 1999–2000, so compare those within a season.")
    d = mine.sort_values([by, "season"], ascending=[not up, False])
    ranked = _ranked(d, by, fmt, up, lambda r: str(int(r["season"])),
                     lambda r: f"{teams.code(r['teams'], int(r['season']))} · {int(r['games'])} game{'' if r['games'] == 1 else 's'}",
                     lambda r: teams.color(r["team"]))
    title = f"{name}: {_lower(label)} by season"
    c = Content(title, f"{finder.years(int(mine['season'].min()), int(mine['season'].max()))} regular seasons",
                f"{name} · {len(mine)} regular season{'' if len(mine) == 1 else 's'} since {finder.FIRST_SEASON} · {_updated(w)[5:]}", _updated(w),
                tuple(filter(None, notes)), label, **ranked,
                trend=_by_season(name, zip(mine["season"], mine[by]), label, fmt) if len(mine) > 1 else None, file=_file(title))
    return Built(c, link("player", player=pid), f"{name}'s page")


def _similar(a: dict, w, t: str) -> Built:
    seasons, teams = _seasons(w), _Teams(w)
    row = _row_of(seasons, a)
    name, season, group = row["player_name"], int(row["season"]), row["group"]
    if not row["qualified"]:
        raise NoGraphic(f"{name}'s {season} is below the volume needed to be matched with other seasons.")
    m = _loaded(w.similar_seasons(), "Similar seasons")
    m = m[(m["player_id"] == row["player_id"]) & (m["season"] == season)].sort_values("similarity_rank")
    m = m[["similar_player_id", "similar_season", "distance"]].rename(columns={"similar_player_id": "player_id", "similar_season": "season"})
    d = m.merge(seasons, on=["player_id", "season"])
    if d.empty:
        raise NoGraphic(f"No similar seasons are held for {name}, {season}.")
    title = f"Seasons most like {name}'s {season}"
    ranked = _ranked(d, "distance", ".2f", False, lambda r: f"{r['player_name']} {r['season']}",
                     lambda r: f"{teams.code(r['teams'], int(r['season']))} · {int(r['games'])} games", lambda r: teams.color(r["team"]),
                     lambda r: [(s, say(r[c], ",.0f")) for c, s in BESIDE[group][1:]])
    c = Content(title, "Closest stat lines since 1999, each against its own year",
                f"Qualified {metrics.GROUP_NAMES[group]}, regular seasons since {finder.FIRST_SEASON} ({metrics.qualifier_text(group)})", _updated(w),
                ("Gap = how far apart two seasons are on a typical stat, in standard deviations. 0 is identical; lower is closer.",
                 "It compares stat lines. It isn't a forecast."), "gap, smallest first", **ranked, file=_file(title))
    return Built(c, link("player", player=row["player_id"], season=season, view="similar"), f"{name}'s page")


# --- plays by situation ---------------------------------------------------------------------------

def _situations(a: dict, w, t: str) -> Built:
    teams = _Teams(w)
    if a.get("team"):
        code = a["team"]
        g = _loaded(w.team_games(), "Games")
        if code not in set(g["team"]):
            raise NoGraphic("No team with that code.")
        season = _year(a, g.loc[g["team"] == code, "season"])
        entity, who, color = "team", teams.name(code, season), teams.color(code, True)
        s = _loaded(w.splits(season), f"Situational splits for {season}")
        role, number = _pick(a, "role", situations.TEAM_ROLES, "offence"), ""
        back, detail = Built(None, link("teams", team=code, season=season, view="situations"), "the team's page"), f"{season} {role}"
    else:
        row = _row_of(_seasons(w), a)
        code, season, who = row["player_id"], int(row["season"]), row["player_name"]
        entity, color, number = "player", teams.color(row["last_team"], True), _jersey(row["jersey_number"])
        s = _loaded(w.splits(season), f"Situational splits for {season}")
        roles = situations.roles_of(s, code)
        if not roles:
            raise NoGraphic(f"{who} has no splits for {season}: they need at least 20 dropbacks, carries or targets.")
        role = _pick(a, "role", roles, roles[0])
        back = Built(None, link("player", player=code, season=season, view="situations"), f"{who}'s page")
        detail = f"{teams.name(row['last_team'], season)} · {season} · {role}"
    d = situations.compare(s, entity, role, code)
    if d.empty:
        raise NoGraphic(f"No situational splits for {season}.")
    word, better = situations.PLAY_WORD[role], -1 if role == "defence" else 1
    d["edge"] = better * d["epa_play_diff"]
    small = int((d["plays"] < situations.SMALL).sum())
    big = d[d["plays"] >= situations.SMALL].sort_values("edge", ascending=False)
    when = _season_words(w, season)
    ranked = _ranked(big, "edge", "+.3f", True, lambda r: r["situation"],
                     lambda r: f"{r['plays']:,.0f} {word} · {say(r['epa_play'], '+.3f')} EPA each", lambda r: "",
                     lambda r: [("Success %", say(r["success"], ".1f"))])
    title = f"{who} by situation, {season}"
    label = "EPA per play better than the league"
    notes = [f"{small} situation{' is' if small == 1 else 's are'} left out: under {situations.SMALL} {word}." if small else "",
             "Defence = what opponents did, so less EPA is better; plus means better than the league." if role == "defence" else
             "League = the same plays by everyone that season.", EPA_NOTE]
    scope = f"{when} · {role} · at least {situations.SMALL} {word}"
    sub = f"{'Offence' if role == 'offence' else 'Defence' if role == 'defence' else role.capitalize()}: EPA per play against the league"
    card = None
    split, _, value = a.get("split", "").partition(":")
    if (split, value) in d.index:  # one situation in full
        r, raw = d.loc[(split, value)], s[(s["entity"] == entity) & (s["role"] == role) & (s["entity_id"] == code)
                                         & (s["split"] == split) & (s["value"] == value)].iloc[0]
        figures = [Figure("EPA per play", say(r["epa_play"], "+.3f"), f"{say(r['epa_play_diff'], '+.3f')} against the league"),
                   Figure("Success %", say(r["success"], ".1f"), f"{say(r['success_diff'], '+.1f')} against the league"),
                   Figure(word.capitalize(), f"{raw['plays']:,.0f}", "small sample" if raw["plays"] < situations.SMALL else ""),
                   Figure("Yards per play", say(raw["yards"] / raw["plays"], ".1f"), f"{raw['yards']:,.0f} yards"),
                   Figure("Touchdowns", f"{raw['touchdowns']:.0f}"), Figure("First downs", f"{raw['first_downs']:.0f}")]
        card = Card(who, f"{r['situation']} · {detail}", tuple(figures), color, number)
        if t in ("card", ""):
            title, scope = f"{who}: {_lower(r['situation'])}, {season}", f"{when} · {role} · {_lower(r['situation'])}"
            sub = f"{raw['plays']:,.0f} {word}"
            notes = ["Defence = what opponents did, so less EPA is better." if role == "defence" else "", "Small samples are noisy: one big play can "
                     "decide a split." if raw["plays"] < 100 else "", "Success = a play that added expected points.", EPA_NOTE]
    if not ranked["rows"] and not card:
        raise NoGraphic(f"No situation has {situations.SMALL} {word} yet, too few to compare.")
    c = Content(title, sub, scope, _updated(w), tuple(filter(None, notes)), label, **ranked, card=card, file=_file(title))
    return replace(back, content=c)


# --- one game -------------------------------------------------------------------------------------

def _game(a: dict, w, t: str) -> Built:
    played = _loaded(w.games(), "Games")
    hit = played[played["game_id"] == a.get("game", "").upper()]
    if hit.empty:
        raise NoGraphic("No played game with that id.")
    g, teams = hit.iloc[0], _Teams(w)
    season, away, home = int(g["season"]), g["away_team"], g["home_team"]
    if not g["has_plays"]:
        raise NoGraphic("The source has no record of this game's plays, so there is no win probability or box score to draw.")
    name, nick = teams.names(season), teams.names(season, "team_nick")
    neutral = g["game_type"] == "SB"
    round_ = _round(g["week"], g["game_type"])
    line = gp.wp_line(w.game_plays(season, g["game_id"]), g["home_score"], g["away_score"])
    points, quarters, moments = (), (), ()
    if len(line):
        x, wp = line["elapsed_seconds"].astype(float).tolist(), line["home_wp"].astype(float).tolist()
        # an estimate is for the moment before its play, so the play's own time is where the next one starts
        points = tuple(zip([x[0], *x[:-1], x[-1]], [*wp, wp[-1]]))
        starts, _ = gp.periods(line)
        quarters = tuple((float(s), gp.quarter(q)) for q, s in sorted(starts.items()))
        moments = tuple((float(r["elapsed_seconds"]), float(r["home_wp_after"]),
                         f"{gp.quarter(r['qtr'])} {gp.clock(r['quarter_seconds_remaining'])}",
                         f"{nick[home if r['swing'] > 0 else away]} +{round(100 * abs(r['swing']))}: {r['text']}")
                        for _, r in gp.biggest_plays(line).iterrows())
    status = "Tie" if g["home_score"] == g["away_score"] else "Final"
    game = Game(name[away], name[home], f"{g['away_score']:.0f}", f"{g['home_score']:.0f}", points, quarters, moments,
                teams.color(away), teams.color(home), neutral, status + ("/OT" if g["overtime"] else ""))
    title = f"{nick[away]} {'vs' if neutral else 'at'} {nick[home]}: {round_}, {season}"
    sub = f"{pd.Timestamp(g['gameday']):%-d %B %Y}"
    notes = ["Win probability is nflverse's estimate from score, time and field position. It doesn't know how strong the teams are."]
    if season == 1999:
        notes.append("The 1999 files record the clock on about one play in four, so the steps are coarse.")
    scope = f"{sub} · chance of winning after every play" + (
        " · +number = percentage points of that chance a play added" if moments else "")
    # the team box score, side by side
    b = w.team_games()
    b = b[b["game_id"] == g["game_id"]]
    versus = ()
    if len(b) == 2:
        box = gp.team_box(b, away, home)
        raw = b.assign(epa_per_play=b["total_epa"] / b["plays"]).set_index("team")
        columns = {label: c for label, c, _ in gp.TEAM_ROWS}

        def side(which, code):
            figures = [Figure("Points", f"{g[f'{which}_score']:.0f}", "", float(g[f"{which}_score"]))]
            figures += [Figure(r["measure"], r[which], "", float(raw.at[code, columns[r["measure"]]]), neutral=r["measure"] == "Plays")
                        for _, r in box.iterrows()]
            return Card(nick[code], "neutral field" if neutral else which, tuple(figures), teams.color(code, True))
        versus = (side("away", away), side("home", home))
    if t == "versus":
        scope = f"{sub} · offence, scrimmage plays only"
        notes = ["Passing yards are before sacks, total yards after. Returns, kneel-downs and two-point tries aren't counted, so this can "
                 "differ from the official box score.", EPA_NOTE]
    c = Content(title, sub, scope, _updated(w), tuple(notes), versus=versus, lower_better=frozenset({"Offence's turnovers"}), game=game,
                file=_file(season, round_, nick[away], nick[home]))
    return Built(c, link("games", game=g["game_id"]), "the game's page")


# --- teams ----------------------------------------------------------------------------------------

TEAM_BY = {"net": ("net_epa_play", "Net EPA per play", True), "off": ("off_epa_play", "Offence EPA per play", True),
           "def": ("def_epa_play", "Defence EPA per play allowed", False)}
DEF_NOTE = "Defence = what opponents gained per play, so lower is better."


def _teams(a: dict, w, t: str) -> Built:
    games = _loaded(w.team_games(), "Games")
    s, teams = teamstats.team_seasons(games), _Teams(w)
    code = a.get("team", "").upper()
    if code:
        return _team(a, w, t, s[s["team"] == code], s, teams)
    season = _year(a, s["season"])
    s, when = s[s["season"] == season].reset_index(drop=True), _season_words(w, season)
    by, label, up = TEAM_BY[_pick(a, "by", TEAM_BY, "net")]
    worst = a.get("dir") == "worst"  # search can ask for the worst first
    d = s.sort_values(by, ascending=up == worst, kind="stable")
    ranked = _ranked(d, by, "+.3f", up != worst, lambda r: teams.name(r["team"], season),
                     lambda r: f"offence {say(r['off_epa_play'], '+.3f')} · defence {say(r['def_epa_play'], '+.3f')}" if by == "net_epa_play" else
                     f"{int(r['games'])} games", lambda r: teams.color(r["team"]),
                     lambda r: [("Offence", say(r["off_epa_play"], "+.3f")), ("Defence", say(r["def_epa_play"], "+.3f"))])
    named = charts.standouts(s, "off_epa_play", "def_epa_play", 14, True, False)
    plot = Scatter(tuple(Point(teams.name(r["team"], season, "team_nick"), float(r["off_epa_play"]), float(r["def_epa_play"]), i in named,
                               teams.color(r["team"])) for i, r in s.iterrows()),
                   "Offence: EPA per play", "Defence: EPA per play allowed", "+.2f", "+.2f", True, False, "good at both")
    title, sub = f"{'Worst' if worst else 'Best'} teams by {_lower(label)}, {season}", when
    notes = [DEF_NOTE if by != "off_epa_play" else "", "Net = offence minus defence." if by == "net_epa_play" else "", EPA_NOTE]
    if t == "scatter":
        title, sub, notes = f"Offence against defence, {season}", "Each dot is one team; the names stand out most", [EPA_NOTE]
    missing = _missing_games(w, season)
    if missing:
        notes.append(f"{missing} game{'' if missing == 1 else 's'} missing from the source {'is' if missing == 1 else 'are'} not counted.")
    c = Content(title, sub, f"{when} · all {len(s)} teams · scrimmage plays only", _updated(w), tuple(filter(None, notes)), label, **ranked,
                scatter=plot, file=_file(title))
    return Built(c, link("teams", season=season), "Teams")


def _missing_games(w, season: int, team: str = "") -> int:
    g = w.games()
    if g.empty:
        return 0
    g = g[(g["season"] == season) & (g["season_type"] == "REG") & ~g["has_plays"].astype(bool)]
    # the newest games have a score before they have plays
    now, week = teamstats.current_week(w.team_games())
    g = g[(g["season"] < now) | (g["week"] <= week)]
    return int((g["home_team"].eq(team) | g["away_team"].eq(team)).sum()) if team else len(g)


def _team(a: dict, w, t: str, mine: pd.DataFrame, everyone: pd.DataFrame, teams: _Teams) -> Built:
    if mine.empty:
        raise NoGraphic("No team with that code.")
    season = _year(a, mine["season"])
    r, n = mine[mine["season"] == season].iloc[0], int((everyone["season"] == season).sum())
    code, name, when = r["team"], teams.name(r["team"], season), _season_words(w, season)
    played = w.games()
    figures = [Figure("Net EPA per play", say(r["net_epa_play"], "+.3f"), _rank_text(r["net_rank"], n, "teams")),
               Figure("Offence EPA per play", say(r["off_epa_play"], "+.3f"), _rank_text(r["off_rank"], n)),
               Figure("Defence EPA allowed", say(r["def_epa_play"], "+.3f"), _rank_text(r["def_rank"], n)),
               Figure("Offence success", say(r["off_success"], ".1%"), f"{int(r['plays']):,} plays"),
               Figure("Defence success allowed", say(r["def_success"], ".1%"), f"{int(r['def_plays']):,} plays")]
    reg = played[(played["season"] == season) & (played["season_type"] == "REG")] if len(played) else played
    if len(reg) and (reg["home_team"].eq(code) | reg["away_team"].eq(code)).any():
        figures.append(Figure("Record", hub.tally(hub.team_results(reg, code)["result"]), "wins–losses"))
    card = Card(name, f"{season} · {teams.info.at[code, 'division']}", tuple(figures), teams.color(code, True))
    weeks = teamstats.team_weeks(w.team_games()[lambda g: g["season_type"] == "REG"], code, season)
    trend = Trend(tuple(Line(side, tuple(zip(weeks["week"].astype(float), weeks[c].astype(float))))
                        for side, c in (("Offence", "off_epa_play"), ("Defence allowed", "def_epa_play"))),
                  "Week", "EPA per play", "+.2f", tuple((float(x), f"W{x}") for x in weeks["week"]), zero=True)
    title, sub, notes = f"{name}, {season}", when, [DEF_NOTE, "Success = the share of plays that added expected points.", EPA_NOTE]
    if t == "trend":
        title, sub, notes = f"{name}, week by week, {season}", "Offence above defence is a good game", [DEF_NOTE, EPA_NOTE]
    missing = _missing_games(w, season, code)
    if missing:
        notes.append(f"{missing} game{'' if missing == 1 else 's'} missing from the source {'is' if missing == 1 else 'are'} not counted in EPA.")
    c = Content(title, sub, f"{when} · {int(r['games'])} games · scrimmage plays only · ranks among {n} teams", _updated(w), tuple(notes),
                card=card, trend=trend, file=_file(name, season))
    return Built(c, link("teams", team=code, season=season), "the team's page")


# --- the models -----------------------------------------------------------------------------------

AWARDS = {"MVP": "MVP race", "OPOY": "Offensive Player of the Year race", "OROY": "Offensive Rookie of the Year race",
          **{award: f"{name} race" for award, name in awardnotes.DEFENCE_NAMES.items()}}


def _awards(a: dict, w, t: str) -> Built:
    races = _loaded(w.latest_snapshot("AWARD_PROBABILITIES"), "Award estimates")
    award, teams = _pick(a, "award", AWARDS, "MVP"), _Teams(w)
    d = races[races["AWARD"] == award].sort_values("PROB", ascending=False)
    defence = award in awardnotes.DEFENCE_NAMES
    if d.empty:
        raise NoGraphic(f"The {AWARDS[award]} isn't in the data loaded here yet. It arrives with the next weekly update." if defence
                        else f"No candidates are published for the {AWARDS[award]}.")
    season, week = int(d["SEASON"].iloc[0]), int(d["AS_OF_WEEK"].iloc[0])
    facts = ([("Pace sacks", "SACKS", ".1f"), ("Pace tackles", "TACKLES", ".0f"), ("Pace INT", "INTERCEPTIONS", ".1f")] if defence else
             [("Proj. EPA", "EPA", ".1f"), ("Proj. yards", "YARDS", ",.0f"), ("Proj. TDs", "TDS", ".1f")]) + [("Team win %", "WIN_PCT", ".0%")]
    ranked = _ranked(d, "PROB", ".1%", True, lambda r: r["PLAYER_NAME"], lambda r: f"{r['POSITION']} · {r['TEAM']}", lambda r: teams.color(r["TEAM"]),
                     lambda r: [(label, say(r[key], fmt)) for label, key, fmt in facts])
    notes = [ESTIMATE + (" Pace is the total so far, kept up over the games left." if defence else " Projected totals assume no missed games.")]
    if defence and (beaten := awardnotes.sack_note(w.latest_snapshot("AWARD_BACKTEST"), award)):
        notes.append(beaten.replace("**", ""))
    if award == "MVP":
        notes.append("Only quarterbacks are considered: an earlier model." if awardnotes.older_model(races) else
                     "Quarterbacks and running backs only: no other position has won since 1999.")
    title = f"{AWARDS[award]}, {season}"
    c = Content(title, f"Model estimate of each player's chance, as of week {week}",
                f"{season} season as of week {week} · {len(d)} candidates, whose chances add up to 100%", _updated(w), tuple(notes),
                "model estimate", **ranked, file=_file(title, "week", week))
    return Built(c, link("awards", award=award), "Award Races")


PROJECTED = {"YARDS": ("yards", ",.0f", ",.0f"), "TDS": ("TDs", ".1f", ".0f"), "EPA": ("EPA", ".1f", ".1f")}
PROJECTED_WHO = {"QB": "quarterbacks", "RB": "running backs", "WRTE": "receivers and tight ends"}


def _projections(a: dict, w, t: str) -> Built:
    import components as ui
    proj, teams = _loaded(w.latest_snapshot("PLAYER_PROJECTIONS"), "Projections"), _Teams(w)
    pos, by = _pick(a, "pos", PROJECTED_WHO, "QB"), _pick(a, "by", PROJECTED, "YARDS")
    word, fmt, so_far = PROJECTED[by]
    season, week = int(proj["SEASON"].iloc[0]), int(proj["AS_OF_WEEK"].iloc[0])
    most, v = int(proj["GAMES_TO_DATE"].max()), a.get("min", "")
    least = min(int(v) if v.isascii() and v.isdigit() and len(v) < 3 else 4, most)
    d = proj[(proj["POSITION_GROUP"] == pos) & (proj["GAMES_TO_DATE"] >= least)]
    if d.empty:
        raise NoGraphic(f"No projections match for {PROJECTED_WHO[pos]}.")
    column = f"PROJ_{by}_TOTAL"
    d = ui.full_names(d, season).sort_values(column, ascending=False)
    ranked = _ranked(d, column, fmt, True, lambda r: r["PLAYER_NAME"],
                     lambda r: f"{r['TEAM']} · 80% range {span(*ui.season_range(r, by), fmt)}", lambda r: teams.color(r["MAIN_TEAM"]),
                     lambda r: [("So far", say(r[f"TOTAL_{by}"], so_far)), ("Games left", f"{int(r['TEAM_GAMES_REMAINING'])}")])
    held = ui.range_coverage(pos).get(by.lower())
    notes = [ESTIMATE + (" It allows for missed games." if ui.allows_missed_games(proj) else " It assumes no missed games."),
             "80% range = where the model expects the total 80% of the time."
             + (f" In past seasons it held {held:.0%} of the time for these players." if held is not None else "")]
    title = f"Projected {word}: {PROJECTED_WHO[pos]}, {season}"
    c = Content(title, "Expected total by the end of the regular season" + ("" if by == "EPA" else ", passing, rushing and receiving together"),
                f"{season} season as of week {week} · minimum {least} game{'' if least == 1 else 's'} played", _updated(w), tuple(notes),
                f"projected {word}", **ranked, file=_file(title, "week", week))
    return Built(c, link("projections", pos=pos, by=by), "Projections")


# --- defenders, kickers, punters and returners ------------------------------------------------------------------------

# side -> (what is missing without its data, the page, the groups a link can choose from)
SPECIAL = {"defence": ("Defensive stats", "defenders", list(defence.GROUPS)), "kicking": ("Kicking stats", "kickers", ["K"]),
           "punting": ("Punting stats", "punters", ["P"]), "return": ("Return stats", "returners", ["PR", "KR"])}


def _special_seasons(w, side: str) -> pd.DataFrame:
    load = {"defence": w.defender_seasons, "kicking": w.kicker_seasons, "punting": w.punter_seasons, "return": w.returner_seasons}[side]
    d = _loaded(load(), SPECIAL[side][0])
    return defence.prepare(defence.by_kind(d) if side == "return" else d)


def _side(a: dict, w, t: str, side: str) -> Built:
    """A season's leaders among defenders, kickers, punters or returners."""
    seasons, (_, page, groups), kicking = _special_seasons(w, side), SPECIAL[side], side == "kicking"
    season, teams = _year(a, seasons["season"]), _Teams(w)
    group = _pick(a, "group", groups, groups[0])
    have = {s.key: s for s in defence.group_metrics(group, season)}
    asked = defence.STATS.get(a.get("by", ""))
    if asked and asked.key in defence.GROUP_METRICS[group] and asked.key not in have:
        raise NoGraphic(f"{asked.label}: {defence.missing_text(asked)}, so there is nothing to rank in {season}.")
    stat = have[_pick(a, "by", have, next(iter(have)))]
    everyone = a.get("who") == "everyone"
    d = defence.everyone(seasons, season, group) if everyone else defence.pool(seasons, season, group)
    rule = "no minimum" if everyone else f"minimum: {defence.RULES[side]}"
    own = defence.minimum_text(stat)
    limits = [rule] + ([f"at least {own}"] if own and own not in rule else [])
    team = a.get("team", "") if a.get("team", "") in teams.info.index else ""
    if team:
        d = d[d["teams"].str.split("/").map(lambda ts: team in ts)]
        limits.append(f"played for the {teams.name(team, season, 'team_nick')}")
    d = defence.ranked(d, stat)
    who, when = defence.GROUP_NAMES[group], _season_words(w, season)
    if d.empty:
        raise NoGraphic(f"No {who} match these filters, so there is nothing to draw.")
    beside = [s for s in have.values() if s.key != stat.key][:4]
    ranked = _ranked(d, stat.key, stat.fmt, stat.better >= 0, lambda r: r["player_name"],
                     lambda r: " · ".join([*([] if group != "ALL" else [defence.position_text(r["position"])]),
                                           teams.code(r["teams"], season), f"{int(r['games'])} game{'' if r['games'] == 1 else 's'}"]),
                     lambda r: teams.color(r["team"]), lambda r: [(defence.short(s), defence.text(s, r[s.key])) for s in beside])
    of = f"{teams.name(team, season, 'team_nick')} " if team else ""
    title = f"{'Lowest' if stat.better < 0 else 'Longest' if stat.peak else 'Best' if stat.is_rate else 'Most'} " \
            f"{_lower(stat.label).removeprefix('longest ') if stat.peak else _lower(stat.label)}, {of}{who}, {season}"
    notes = []
    if stat.key in ("tackles", "tackles_for_loss"):
        notes.append("Each stadium's crew counts its own tackles, so small differences between teams mean little.")
    if stat.is_rate and kicking and stat.key != "fg_pct":
        notes.append("Even a full season of these kicks is a small sample.")
    c = Content(title, when, " · ".join([who[0].upper() + who[1:], when, *limits]), _updated(w), tuple(notes), stat.label, **ranked, file=_file(title))
    href = {"season": season, "by": stat.key, "team": team or None, "who": "everyone" if everyone else None}
    return Built(c, link(page, group=group if len(groups) > 1 else None, **href), page.capitalize())


def _specialist(a: dict, w, t: str, side: str) -> Built:
    """One defender's, kicker's, punter's or returner's season."""
    seasons, (_, page, _) = _special_seasons(w, side), SPECIAL[side]
    if side == "return":  # both kinds of return have a row: the one asked for, or the one done more
        mine = seasons[seasons["player_id"] == a.get("player", "")]
        most = mine.assign(n=[r["punt_returns"] if r["position_group"] == "PR" else r["kickoff_returns"] for _, r in mine.iterrows()])
        most = most[most["season"].astype(str) == a["season"]] if a.get("season") else most[most["season"] == most["season"].max()]
        kinds = most.sort_values("n", ascending=False)["position_group"].tolist()
        if kinds:
            seasons = seasons[seasons["position_group"] == _pick(a, "group", kinds, kinds[0])]
    row, teams = _row_of(seasons, a), _Teams(w)
    pid, season, name = row["player_id"], int(row["season"]), row["player_name"]
    listed = row["position_group"] if pd.notna(row["position_group"]) else None
    group = listed or "ALL"
    ref = defence.pool(seasons, season, group) if listed else seasons.iloc[:0]
    who, when, games = defence.GROUP_NAMES[group], _season_words(w, season), int(row["games"])

    def figure(s, label="", note=""):
        if not finder.recorded(s, season):
            return Figure(label or s.label, "–", defence.missing_text(s))
        p = defence.percentile(row, s, ref) if row["is_qualified"] else float("nan")
        v = row[s.key]
        volume = f"{row[s.over[1]]:.0f} {defence.VOLUME[s.over[1]]}" if defence.least(s) else ""
        return Figure(label or s.label, defence.text(s, v), defence.rank_text(row, s, ref, group) or note or volume or ("yards" if s.peak else f"{v / games:.1f} per game"),
                      None if pd.isna(v) else float(v), None if pd.isna(p) else float(p))
    notes, rule = [], defence.RULES[side]
    main = defence.main_stat(row, ref, group) if side == "defence" else defence.STATS[defence.RUNNING[group]]
    if side == "kicking":
        made = {b: defence.made(row.to_frame().T, b).iloc[0] for b in ("", "_under_40", "_40_49", "_50", "pat")}
        S = defence.STATS
        figures = [figure(S["fg_pct"], note=f"{made['']} made"),
                   Figure("Field goals", made[""], "made/tried"), figure(S["points"]),
                   Figure("Under 40 yards", made["_under_40"], "made/tried"), Figure("40–49 yards", made["_40_49"], "made/tried"),
                   Figure("50+ yards", made["_50"], "made/tried"), figure(S["fg_long"], note="yards"),
                   Figure("Extra points", made["pat"], "made/tried")]
    elif side != "defence":
        figures = [figure(s) for s in defence.group_metrics(group)]
        figures[1:1] = [Figure(defence.STATS[c].label, f"{row[c]:,}", f"{row[c] / games:.1f} per game") for c in defence.COUNTS[group][:1]]
    else:
        stats = defence.group_metrics(group, season)
        gone = [s.label for s in defence.group_metrics(group) if s not in stats]
        if gone:
            notes.append(f"Not recorded in {season}: {', '.join(map(_lower, gone))}.")
        if "tackles" in {s.key for s in stats[:5]}:
            notes.append("Each stadium's crew counts its own tackles, so small differences between teams mean little.")
        figures = [figure(s) for s in stats[:5]]
        if pd.notna(row["snaps"]):
            figures.append(Figure("Snaps", f"{row['snaps']:,.0f}", f"{row['snap_share']:.0%} of the defence's plays"))
    card = Card(name, f"{teams.name(row['last_team'], season)} · {defence.position_text(row['position'], group)} · {season} · "
                f"{games} game{'' if games == 1 else 's'}", tuple(figures), teams.color(row["last_team"], True), _jersey(row["jersey_number"]))
    ranked = f"ranks among {len(ref)} qualified {who} ({rule})" if len(ref) and row["is_qualified"] else ""
    if listed and not row["is_qualified"]:
        notes.insert(0, f"Below the qualifier ({rule}), so not ranked.")
    title, sub, scope = f"{name}, {season}", when, " · ".join(filter(None, [when, ranked]))
    trend, log = None, w.all_games(side)
    if len(log):
        names = seasons[seasons["season"] == season].set_index("player_id")["player_name"].to_dict()
        run = defence.running(log, season, [*ref["player_id"], pid], main.key, names)
        if pid in set(run["id"]) and row[main.key]:  # a line of zeros says nothing
            last = int(run["week"].max())
            best = run[(run["week"] == last) & (run["id"] != pid)].nlargest(1, "cum")["id"].tolist()
            trend = _running(run, [pid, *best], f"{main.label} so far", main.fmt)
            if t == "trend":
                title, sub, notes = f"{name}'s {season}, week by week", f"{main.label} added up after each week", []
                scope = when + (f" · grey lines: qualified {who} ({rule})" if len(ref) else "")
    c = Content(title, sub, scope, _updated(w), tuple(notes), card=card, trend=trend, file=_file(name, season))
    return Built(c, link(page, player=pid, season=season, group=group if side == "return" else None), f"{name}'s page")


# --- season, matchup, draft -----------------------------------------------------------------------

def _season(a: dict, w, t: str) -> Built:
    records, teams = _loaded(w.team_seasons(), "Season records"), _Teams(w)
    season, played, ahead = _year(a, records["season"]), w.games(), w.upcoming_games()
    d = hub.standings(records, played, season)
    conference = _pick(a, "conf", set(d["conference"]), "")
    if conference:
        d = d[d["conference"] == conference]
    d = d.sort_values(["win_pct", "diff", "team"], ascending=[False, False, True])
    done = bool(d["is_complete"].all())
    ranked = _ranked(d.assign(share=d["win_pct"].round(6)), "share", ".6f", True, lambda r: teams.name(r["team"], season),
                     lambda r: f"{r['division']} · {r['diff']:+.0f} points", lambda r: teams.color(r["team"]),
                     lambda r: [("Points for", f"{r['points_for']:.0f}"), ("Points against", f"{r['points_against']:.0f}"),
                                ("In the division", r["division_record"])]
                     + ([("Playoffs", r["exit"])] if isinstance(r["exit"], str) else []))
    said = d["record"].tolist()  # the record is what the pages print; its win % only orders the rows
    ranked["rows"] = tuple(replace(r, text=said[i]) for i, r in enumerate(ranked["rows"]))
    post = hub.playoffs(season, played, ahead) if len(played) else played
    won = hub.champion(post) if len(post) else None
    done = done or len(post) > 0  # playoffs scheduled or played: the records here are final
    sub = "Regular season" if done else f"Through {hub.progress(season, played, ahead)}" if len(played) else "Regular season so far"
    if won:
        sub = f"{teams.name(won['team'], season, 'team_nick')} beat the {teams.name(won['loser'], season, 'team_nick')} {won['score']} in {won['name']}"
    title = f"{conference + ' records' if conference else 'Best records'}, {season}"
    c = Content(title, sub, f"{season} regular season{'' if done else ' so far'} · {'the ' + conference if conference else 'all'} "
                f"{'' if conference else f'{len(d)} '}teams · by win %, a tie counting as half a win".replace("  ", " "), _updated(w),
                ("Level teams share a place here. The NFL's tiebreakers can order them differently.",), "record, wins–losses", **ranked, file=_file(title))
    return Built(c, link("season", season=season), "Season")


PREVIEW = [("points", "Points a game", "Points allowed a game"), ("pass_epa", "Passing EPA/play", "Passing EPA allowed"),
           ("rush_epa", "Rushing EPA/play", "Rushing EPA allowed"), ("success", "Success rate", "Success allowed"),
           ("sack", "Sacked %", "Sack % forced"), ("turnovers", "Turnovers a game", "Turnovers forced")]


def _matchup(a: dict, w, t: str) -> Built:
    ahead, game = w.upcoming_games(), a.get("game", "").upper()
    hit = ahead[ahead["game_id"].str.upper() == game] if len(ahead) else ahead
    if hit.empty:
        played = w.games()
        if len(played) and (played["game_id"] == game).any():
            return _game({"game": game}, w, t)  # it has been played since the link was made
        raise NoGraphic("No game to come with that id.")
    g, teams = hit.iloc[0], _Teams(w)
    season, away, home = int(g["season"]), g["away_team"], g["home_team"]
    p = hub.team_profile(w.team_games(), w.player_games(season), w.games(), season)
    if p.empty or not {away, home} <= set(p.index):
        raise NoGraphic("One of these teams has no games in the data this season yet, so there are no averages to compare.")
    records = w.team_seasons()
    records = records[records["season"] == season].set_index("team") if len(records) else records
    fmt = {m.key: m.fmt for m in hub.MEASURES}
    n = len(p)

    def side(code, where):
        r = p.loc[code]
        figures = []
        if code in records.index:
            x = records.loc[code]
            figures.append(Figure("Record", hub.record(x["wins"], x["losses"], x["ties"]), "", float(x["win_pct"])))
        figures.append(Figure("Net EPA/play", say(r["net"], "+.3f"), _rank_text(r["net_rank"], n), float(r["net"])))
        for key, off, against in PREVIEW:
            for part, label in (("off", off), ("def", against)):
                v, k = r[f"{part}_{key}"], r[f"{part}_{key}_rank"]
                figures.append(Figure(label, say(v, fmt[key]), "" if pd.isna(k) else _rank_text(k, n), None if pd.isna(v) else float(v)))
        return Card(teams.name(code, season, "team_nick"), "neutral field" if g["neutral"] else where, tuple(figures), teams.color(code, True))
    less = {"Points allowed a game", "Passing EPA allowed", "Rushing EPA allowed", "Success allowed", "Sacked %", "Turnovers a game"}
    nick = teams.names(season, "team_nick")
    round_ = _round(g["week"], g["game_type"])
    title = f"{nick[away]} {'vs' if g['neutral'] else 'at'} {nick[home]}: {round_}, {season}"
    c = Content(title, "Season averages so far", f"{_season_words(w, season)} · ranks among {n} teams, 1st is best for that side", _updated(w),
                ("Averages so far. They don't adjust for opponents or injuries, and they aren't a forecast.", EPA_NOTE),
                versus=(side(away, "away"), side(home, "home")), lower_better=frozenset(less), file=_file(title))
    return Built(c, link("matchups", game=g["game_id"]), "the matchup page")


DRAFT_NOTES = ("Career value = Pro Football Reference's Approximate Value, via nflverse: one number for how much a player contributed over a whole career, "
               "for any team.",
               "Expected = what players taken at that spot usually return, scaled to how the class has done so far.")


def _draft(a: dict, w, t: str) -> Built:
    """A class's picks, one team's picks over some classes, or every team's drafting."""
    d, teams = hub.draft_table(_loaded(w.draft_picks(), "Draft picks")), _Teams(w)
    judged = sorted(int(y) for y in d.loc[d["judged"], "season"].unique())
    code = a.get("team", "").upper()
    if code and code not in set(d["team"]):
        raise NoGraphic("No drafts are held for that team.")
    if not code and a.get("view") != "teams":
        return _draft_class(a, w, t, d, teams)
    if not judged:
        raise NoGraphic("No draft class here is old enough to judge yet.")

    # the span of classes, as the page sets it: the last ten judged unless the link says otherwise
    have = {str(y): int(y) for y in d["season"].unique()}
    last = have.get(a.get("to", ""), judged[-1])
    first = have.get(a.get("from", ""), max(last - 9, min(have.values())))
    first, last = min(first, last), max(first, last)
    span_ = finder.years(first, last)
    late = [y for y in range(first, last + 1) if y in have.values() and y not in judged]
    notes = [*DRAFT_NOTES] + ([f"Too early to judge, so left out: {' and '.join(map(str, late))}."] if late else [])
    if code:
        name = teams.info.at[code, "team_name"] if code in teams.info.index else code
        mine = d[(d["team"] == code) & d["season"].between(first, last)]
        best = mine[mine["judged"]].sort_values(["over", "pick"], ascending=[False, True])
        if best.empty:
            raise NoGraphic(f"The {name} have no picks old enough to judge in {span_}.")
        ranked = _ranked(best, "over", "+.0f", True, lambda r: r["player_name"],
                         lambda r: f"{r['season']}, pick {r['pick']} · {_some(r['position'])} · value {r['value_text']}", lambda r: "",
                         lambda r: [("Career value", r["value_text"]), ("Expected", say(r["slot_value"], ".0f"))])
        k = hub.classes(d, code, first, last).dropna(subset=["over"]).sort_values("season")
        trend = _by_season(name, zip(k["season"], k["over"]), "Career value against expected", "+.0f") if len(k) > 1 else None
        trend = replace(trend, x_title="Draft class", zero=True) if trend else None
        title, sub = f"{name}: best draft picks, {span_}", "Career value above what the spot usually returns"
        if t == "trend":
            title, sub = f"{name}: draft classes, {span_}", "Career value of each class, against what its picks usually return"
        c = Content(title, sub, f"{span_} drafts · {len(best)} picks by the {name}", _updated(w), tuple(notes), "value against expected", **ranked,
                    trend=trend, file=_file(title), credit=PFR_CREDIT)
        return Built(c, link("draft", team=code, **{"from": first, "to": last}), "Draft", "trend" if trend else "")
    table = hub.franchises(d, first, last)
    if table.empty or not table["over_pick"].notna().any():
        raise NoGraphic(f"It is too early to judge the classes of {span_}.")
    table["code"] = table.index
    ranked = _ranked(table, "over_pick", "+.1f", True, lambda r: teams.info["team_name"].get(r["code"], r["code"]),
                     lambda r: f"{r['judged']:.0f} picks · best: {r['best']}", lambda r: teams.color(r["code"]),
                     lambda r: [("Career value", f"{r['value']:,.0f}"), ("Expected", f"{r['expected']:,.0f}")])
    title = f"Best drafting teams, {span_}"
    c = Content(title, "Career value above expected, for each pick made", f"{span_} drafts · all {len(table)} teams, under today's names", _updated(w),
                tuple(notes), "value against expected, a pick", **ranked, file=_file(title), credit=PFR_CREDIT)
    return Built(c, link("draft", view="teams", **{"from": first, "to": last}), "Draft")


def _draft_class(a: dict, w, t: str, d: pd.DataFrame, teams: _Teams) -> Built:
    season = _year(a, d["season"]) if a.get("season") else hub.default_class(d)
    c = d[d["season"] == season]
    known = bool(c["judged"].any())
    if not c["valued"].any():
        raise NoGraphic(f"Nobody in the {season} draft has a career value yet: it is worked out after a season ends.")
    by = "over" if known else "career_value"
    order = c[c[by].notna()].sort_values([by, "pick"], ascending=[False, True])
    ranked = _ranked(order, by, "+.0f" if known else ".0f", True, lambda r: r["player_name"],
                     lambda r: f"pick {r['pick']} · {teams.name(r['team'], season, 'team_nick')} · {_some(r['position'])}"
                     + (f" · value {r['value_text']}" if known else ""), lambda r: teams.color(r["team"]),
                     lambda r: [("Career value", r["value_text"]), ("Expected", say(r["slot_value"], ".0f"))] if known else [])
    title = f"The {season} draft: best picks for their place" if known else f"The {season} draft: most career value"
    sub = "Career value above what the spot usually returns" if known else "Too early to say how the class turned out"
    never = int(c["never"].sum())
    scope = f"{season} draft · {len(c)} picks · {never} never played" + (", counted as 0" if known and never else "")
    dots = c.assign(value=c["career_value"].fillna(0))
    named = set(dots.nlargest(9, by).index) | (set(dots.nsmallest(3, "over").index) if known else set())
    plot = Scatter(tuple(Point(r["player_name"], float(r["pick"]), float(r["value"]), i in named, teams.color(r["team"])) for i, r in dots.iterrows()),
                   "Pick", "Career value", ".0f", ".0f")
    if t == "scatter":
        title, sub = f"The {season} draft, every pick", "Career value by where each player was taken"
    out = Content(title, sub, scope, _updated(w), DRAFT_NOTES if known and t != "scatter" else DRAFT_NOTES[:1],
                  "value against expected" if known else "career value", **ranked, scatter=plot, file=_file(title), credit=PFR_CREDIT)
    return Built(out, link("draft", season=season), "Draft")


# --- a question in words --------------------------------------------------------------------------

@st.cache_resource(ttl=6 * 3600, max_entries=2, show_spinner=False)
def search_context(version: str, _w) -> search.Context:
    """Name lookups over every season, built once per data version for the Search page and the Studio."""
    games = _w.team_games()
    return search.Context(_w.season_table(), _w.teams(), teamstats.team_seasons(games), teamstats.current_week(games),
                          week_words=_w.week_words() if len(games) else "",
                          # large or rarely needed: search.py calls one only when a question needs it
                          loaders=search.Loaders(splits=_w.splits, passing_zones=_w.passing_zones, receiver_usage=_w.receiver_usage,
                                         similar_seasons=_w.similar_seasons, games=_w.games,
                                         defender_seasons=_w.defender_seasons, kicker_seasons=_w.kicker_seasons,
                                         punter_seasons=_w.punter_seasons, returner_seasons=_w.returner_seasons,
                                         award_winners=_w.award_winners, award_races=lambda: _w.latest_snapshot("AWARD_PROBABILITIES"), team_records=_w.team_seasons,
                                         upcoming_games=_w.upcoming_games, game_estimates=lambda: _w.latest_snapshot("GAME_PREDICTIONS"), draft_picks=_w.draft_picks,
                                         ranks=lambda a: (found := su.find(a), su.headline(found)),
                                         roster_players=_w.roster_players, roster_seasons=_w.roster_seasons,
                                         find=lambda q: None if _w.all_games(q.subject.table).empty else fu.answer(q).result,
                                         team_then=_w.team_then, teams_then=_w.teams_then))


def _search(a: dict, w, t: str) -> Built:
    question = a.get("q", "")[:search.MAX_LEN]
    if not question.strip():
        raise NoGraphic("Ask a question on the Search page first, then make a graphic from its answer.")
    _seasons(w)
    _loaded(w.team_games(), "Games")
    x = search.parse(question, search_context(w.data_version(), w))
    back = link("search", q=question)
    built = _answer(x, w, t)
    return replace(built, href=back, page="Search", opens=built.opens or OPENS.get(x.kind, ""))


# what a search answer opens on, by its kind; the rest open on their content's best
OPENS = {"player_seasons": "trend", "player_season": "card", "passing_map": "map", "split": "card", "team_season": "card",
         "team_rank": "leaderboard", "specialist": "card", "specialist_seasons": "trend"}


def drawable(x: search.Answer) -> bool:
    """Whether the Studio can draw this answer: it has numbers, and they belong to one thing."""
    if x.kind in ("ambiguous", "unknown_name", "unsupported"):
        return False
    if x.kind == "specialist" and "season" not in x.links or not x.graphic:
        return False
    return bool(x.links.get("game")) if x.kind == "games" else x.table is not None and len(x.table) > 0


def _answer(x: search.Answer, w, t: str) -> Built:
    if not drawable(x):
        raise NoGraphic("That answer lists several games. Open one of them and make its graphic there." if x.kind == "games"
                        and x.table is not None else x.headline or "That question has no answer to draw.")
    k, season = x.links, str(x.links.get("season", ""))
    if x.kind == "games":
        return _game({"game": k["game"]}, w, t)
    if x.kind == "compare":
        return _compare({"p": ",".join(f"{p}:{season}" for p in k["players"])}, w, t)
    if x.kind in ("player_season", "passing_map"):
        return _player({"player": k["player"], "season": season}, w, t or ("map" if x.kind == "passing_map" else "card"))
    if x.kind == "similar":
        return _similar({"player": k["player"], "season": season}, w, t)
    if x.kind == "player_seasons":
        return _career({"player": k["player"], "by": x.chart["y"]}, w, t)
    if x.kind == "team_season":
        return _teams({"team": k["team"], "season": season}, w, t)
    if x.kind == "team_rank":
        _, column, lowest = x.ranked
        by = next(key for key, (c, _, _) in TEAM_BY.items() if c == column)
        return _teams({"season": season, "by": by, "dir": "worst" if lowest == TEAM_BY[by][2] else ""}, w, t)
    if x.kind == "split":
        r = x.table[x.table["asked"]]
        r = r.iloc[0] if len(r) else x.table.iloc[0]
        who = {"player": k["player"]} if "player" in k else {"team": k["team"]}
        return _situations({**who, "season": season, "role": r["role"], "split": f"{r['split']}:{r['value']}"}, w, t)
    if x.kind == "usage":
        return _usage(x, w)
    if x.kind == "finder":
        return _finder(x.query.params(), w, t)
    if x.kind == "specialist":
        return _specialist({"player": k["player"], "season": str(season), "group": k.get("group") or ""}, w, t, k["side"])
    if x.board:
        return _search_board(x, w)
    if x.kind == "season":
        return _division(_season({"season": season, "conf": k.get("conf", "")}, w, t), k.get("div", ""))
    if x.kind == "draft":
        return _draft({key: str(v) for key, v in k.items() if v}, w, t)
    return _search_leaders(x, w)


def _search_board(x: search.Answer, w) -> Built:
    """A ranking whose words the answer brings along: its own rows, in its own order."""
    d, column, lowest = x.ranked
    b, teams = x.board, _Teams(w)
    ranked = _ranked(d, column, b.fmt, not lowest, lambda r: r["player_name"], lambda r: r["detail"], lambda r: teams.color(r["team"]))
    trend, first = None, None
    if x.kind == "specialist_seasons" and len(d) > 1:
        s = d.sort_values("season")
        trend, first = _by_season(b.title.split(":")[0], zip(s["season"], s[column]), b.label, b.fmt), "trend"
    sub, scope, notes = b.scope.split(" · ")[1] if x.kind == "specialists" else "Regular season" if first else b.scope, b.scope, b.notes
    if x.kind == "draft":
        never = int(d["never"].sum())
        sub, notes = "Career value against what the spot usually returns", DRAFT_NOTES
        scope += f" · {never} never played, counted as 0" if never else ""
    c = Content(b.title, sub, scope, _updated(w), notes,
                b.label, **ranked, trend=trend, file=_file(b.title), credit=PFR_CREDIT if x.kind == "draft" else CREDIT)
    return Built(c, "", "Search", first or "leaderboard")


def _division(built: Built, division: str) -> Built:
    """The season's records with only one division's teams, ranked among themselves."""
    if not division:
        return built
    c = built.content
    rows = [r for r in c.rows if r.detail.startswith(f"{division} ·")]
    rows = tuple(replace(r, rank=1 + sum(o.value > r.value for o in rows)) for r in rows)
    title = f"{division} records, {c.title.split(', ')[-1]}"
    return replace(built, content=replace(c, title=title, scope=c.scope.replace(f"the {division.split()[0]} teams", f"the {division}"), rows=rows,
                                          more_rows=0, more_tied=0, file=_file(title)))


def _search_leaders(x: search.Answer, w) -> Built:
    d, column, lowest = x.ranked
    teams, season = _Teams(w), int(x.links["season"])
    fmt = next(fmt for key, _, fmt in x.columns if key == column)
    label = x.chart["title"][0].upper() + x.chart["title"][1:]  # the column's own heading has lost its capitals: "Passing tds"
    main = w.season_table()
    main = main[main["season"] == season].set_index("player_id")["team"]
    rate = column in search.RATES or column in search.USAGE_COLS or column.endswith("_pg")
    games = "games_with_target" if "games_with_target" in d else "games"
    ranked = _ranked(d, column, fmt, not lowest, lambda r: r["player_name"],
                     lambda r: f"{r['group'] if isinstance(r['group'], str) else '?'} · {teams.code(r['teams'], season)} · {int(r[games])} games",
                     lambda r: teams.color(main.get(r["player_id"])))
    when = _season_words(w, season)
    groups = d["group"].dropna().unique()
    who = metrics.GROUP_NAMES[groups[0]] if len(groups) == 1 else "WRs and TEs" if column in search.USAGE_COLS else "All positions"
    held = "qualified" in d and bool(d["qualified"].all())
    group = groups[0] if len(groups) == 1 else "WR"
    limit = metrics.qualifier_text(group) if len(groups) == 1 or column in search.USAGE_COLS else "each position's NFL minimum"
    title = f"{'Fewest' if lowest and not rate else 'Lowest' if lowest else 'Highest' if rate else 'Most'} {_lower(label)}, {season}"
    notes = [EPA_NOTE if "epa" in column else "", search._usage_note(column).capitalize() + "." if column in search.USAGE_COLS else ""]
    c = Content(title, when, f"{who} · {when}" + (f" · minimum {limit}" if held else " · no minimum"), _updated(w), tuple(filter(None, notes)),
                label, **ranked, file=_file(title))
    return Built(c, "", "Search")


def _usage(x: search.Answer, w) -> Built:
    r, teams = x.table.iloc[0], _Teams(w)
    season = int(r["season"])
    row = _row_of(_seasons(w), {"player": x.links["player"], "season": str(season)})
    # the stat asked about first: it is the one a single-number graphic draws
    first = next((c for c, (label, _) in search.USAGE_COLS.items() if f" · {label} · " in x.interpretation[0]), "target_share")
    asked = sorted(((key, label, fmt) for key, label, fmt in x.columns if key not in ("season", "teams", "teams_then")),
                   key=lambda c: c[0] != first)
    figures = tuple(Figure({"G": "Games with a target"}.get(label, label), say(r[key], fmt),
                           value=None if pd.isna(r[key]) else float(r[key])) for key, label, fmt in asked)
    name, when = row["player_name"], _season_words(w, season)
    card = Card(name, f"{teams.name(row['last_team'], season)} · {_some(row['position'])} · {season}", figures,
                teams.color(row["last_team"], True), _jersey(row["jersey_number"]))
    c = Content(f"{name}: how often the ball came, {season}", when, f"{when} · games the player was targeted in", _updated(w),
                ("Shares are of the team's targets and air yards. Air yards = how far downfield each target was thrown, caught or not"
                 + (", recorded since 2006." if season < 2006 else "."),), card=card, file=_file(name, "usage", season))
    return Built(c, "", "Search")


# --- the way in -----------------------------------------------------------------------------------

# source -> (its function, the template a link without one opens on)
SOURCES = {
    "finder": (_finder, "leaderboard"), "ranks": (_ranks, "leaderboard"), "player": (_player, "card"), "compare": (_compare, "versus"),
    "leaders": (_leaders, "leaderboard"), "risers": (_risers, "leaderboard"), "career": (_career, "trend"),
    "similar": (_similar, "leaderboard"), "situations": (_situations, "leaderboard"), "game": (_game, "winprob"),
    "teams": (_teams, "scatter"), "awards": (_awards, "leaderboard"), "projections": (_projections, "leaderboard"),
    "search": (_search, ""), **{page: (partial(_side, side=side), "leaderboard") for side, (_, page, _) in SPECIAL.items()},
    **{page.removesuffix("s"): (partial(_specialist, side=side), "card") for side, (_, page, _) in SPECIAL.items()}, "season": (_season, "leaderboard"),
    "matchup": (_matchup, "versus"), "draft": (_draft, "leaderboard"),
}


def make(spec: Spec, warehouse) -> Built:
    """The content with its page, or NoGraphic. Title and scope suit spec.template, else the source's own."""
    if spec.source not in SOURCES:
        raise NoGraphic("This link doesn't name a stat the Studio knows.")
    build_, default = SOURCES[spec.source]
    args = dict(spec.args)
    if spec.source == "teams" and args.get("team"):
        default = "card"
    asked = spec.template or default
    built = build_(args, warehouse, asked)
    built = replace(built, opens=built.opens or default)
    drawn = first_template(spec, built)
    # words are written for a template, so one this stat can't fill needs those of the one drawn instead
    return built if drawn == asked else replace(build_(args, warehouse, drawn), opens=built.opens)


def first_template(spec: Spec, built: Built) -> str:
    """What to draw: the template asked for if the content can fill it, else the source's own, else its best."""
    can = built.content.templates()
    return next((t for t in (spec.template, built.opens) if t in can), can[0] if can else "")


def build(spec: Spec, warehouse) -> Content:
    return make(spec, warehouse).content
