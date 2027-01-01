"""Graphics of the week: up to five rare, checked stats from the latest finished week, drawn as images.

    python snapshot/weekly.py <official stats.parquet> <result.parquet>

export.py runs this in a process of its own, over the files it has just written. Each rule in RULES
names the week's best at one thing, and how rare that is: the share of weeks since 1999 whose best
was at least this good. A 400-yard passing game and a 4-sack game can't be compared by size, but
"how often does a week give us one of these?" is the same question for both. A best that more than
half of weeks matched is an ordinary one and is left out, even if that leaves fewer than five.

A pick is published only if
  - a player's number is the one in nflverse's official player stats, which the offence on this site
    is not built from: its numbers are added up from the play-by-play
  - a defender's or a kicker's, built from those official stats, also agrees with the play-by-play
  - its rank and the counts behind it come out the same from the exported file, counted by other code
  - the Studio's own graphic shows that number
Anything else is logged and dropped.
"""

import io
import os
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dashboard"))

import finder  # noqa: E402
import gamepage  # noqa: E402
import theme  # noqa: E402
from studio import model, sources, templates  # noqa: E402

PICKS, PER_KIND = 5, 2
COMMON = 0.5           # matched in more of the weeks than this: not a standout
SEASON_FROM_WEEK = 4   # season totals and paces mean little before this
TEAM_PLAYS = 40
EPA_FROM = 2001        # EPA runs on a wider scale in 1999-2000
PREVIEW = 720          # pixels: sharp in a phone's full width, a third of the file
COLUMNS = ["rank", "title", "subtitle", "filters", "minimum", "rarity", "query", "alt", "file", "png", "preview", "label", "season", "week"]


class Dropped(Exception):
    """Why a candidate isn't published."""


# --- how rare a number is, worked out twice -------------------------------------------------------

@dataclass(frozen=True)
class Place:
    value: float
    rank: int
    others: int    # how many more have exactly this value
    n: int         # everything it is ranked among
    k: int         # weeks (or seasons) whose best was at least this good
    of: int

    def text(self, most: str) -> str:
        """ "3rd most", "tied for 3rd most (12 others)"."""
        words = most if self.rank == 1 else f"{theme.ordinal(self.rank)} {most}"
        return f"tied for {words} ({self.others:,} other{'' if self.others == 1 else 's'})" if self.others else words


def place(values: pd.Series, spans: list[pd.Series], v: float, up: bool = True) -> Place:
    x, v = (values, v) if up else (-values, -v)
    tops = x.groupby(spans, observed=True).max()
    return Place(v if up else -v, int((x > v).sum()) + 1, int((x == v).sum()) - 1, len(x), int((tops >= v).sum()), len(tops))


def recount(rows: Iterable[tuple], v: float, up: bool = True) -> Place:
    """The same from (span, value) rows of an exported file, counted one by one."""
    better = same = n = 0
    best = {}
    for span, x in rows:
        n += 1
        better += x > v if up else x < v
        same += x == v
        best[span] = x if span not in best else max(best[span], x) if up else min(best[span], x)
    return Place(v, better + 1, same - 1, n, sum(x >= v if up else x <= v for x in best.values()), len(best))


# --- the week -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pick:
    kind: str
    title: str
    subtitle: str
    filters: str
    minimum: str
    rarity: str
    place: Place
    query: dict                         # the Studio's own parameters
    again: Callable[[], Place]          # the place worked out again; raises Dropped if a source disagrees
    drawn: Callable[[object], bool]     # whether the graphic's content shows this value
    player: str = ""
    game: str = ""


class Week:
    """The week being reported on, and the data up to its end."""

    def __init__(self, w, official: pd.DataFrame):
        self.w = w
        played, ahead = w.games(), w.upcoming_games()
        self.season = int(played["season"].max())
        now = played[played["season"] == self.season]
        waiting = set(ahead.loc[ahead["season"] == self.season, "week"]) if len(ahead) else set()
        whole = now.groupby("week")["has_plays"].all()
        done = [int(x) for x in whole.index[whole] if x not in waiting]
        # a season's first week, still being played, is all there is
        self.so_far = not done
        self.week = max(done) if done else int(now["week"].min())
        this = now[now["week"] == self.week]
        self.type = this["season_type"].iloc[0]
        self.name = gamepage.round_name(self.week, this["game_type"].iloc[0])
        self.label = f"{self.name}, {self.season}" + (" so far" if self.so_far else "")
        self.games_word = "regular-season" if self.type == "REG" else "playoff"
        self.official = official.assign(TDS=official["RUSHING_TDS"] + official["RECEIVING_TDS"])

    def cut(self, d: pd.DataFrame) -> pd.DataFrame:
        """Nothing after this week: a later one may be part-played."""
        s, k = ("SEASON", "WEEK") if "SEASON" in d else ("season", "week")
        return d[d[s].astype("int32") * 100 + d[k] <= self.season * 100 + self.week]

    def is_now(self, d: pd.DataFrame) -> pd.Series:
        return (d["season"] == self.season) & (d["week"] == self.week)

    @cached_property
    def tables(self) -> dict[str, pd.DataFrame]:
        return {t: self.cut(self.w.all_games(t)) for t in ("offence", "defence", "kicking")}

    @cached_property
    def raw(self) -> dict[str, pd.DataFrame]:
        """The exported files as they are."""
        offence = self.file("all_player_games")
        offence["ATTEMPTS"], offence["TDS"] = offence["DROPBACKS"] - offence["SACKS"], offence["RUSHING_TDS"].astype(int) + offence["RECEIVING_TDS"]
        return {k: self.cut(d) for k, d in (("offence", offence), ("defence", self.file("defender_games")), ("kicking", self.file("kicker_games")),
                                            ("teams", self.file("team_games")), ("games", self.file("games")))}

    def file(self, name: str) -> pd.DataFrame | None:
        entry = self.w.snapshot_status().manifest["files"].get(name)
        return pd.read_parquet(Path(os.environ["GRIDIRON_SNAPSHOT_DIR"]) / entry["file"]) if entry else None

    def nick(self, team: str) -> str:
        return self.w.teams_in(self.season).at[team, "team_nick"]

    def rarity(self, p: Place, since: int = finder.FIRST_SEASON) -> str:
        return f"{p.k:,} of {p.of:,} {self.games_word} weeks since {since} had a best at least this good, this one included."


def say(v: float) -> str:
    return f"{v:,.1f}" if v % 1 else f"{v:,.0f}"


# --- the best game of the week by one player ------------------------------------------------------

@dataclass(frozen=True)
class GameRule:
    kind: str
    who: str                       # the Stat Finder's group
    stat: str                      # what it is ranked by there
    did: str                       # "threw for {} yards"
    floor: tuple[str, float]       # least volume to be compared
    floor_text: str                # "15+ pass attempts"
    raw: tuple[str, str, str]      # the ranked and the volume column of the exported file, and the official one
    most: str = "most"

    def __call__(self, wk: Week) -> Pick | None:
        table = wk.tables[finder.WHO[self.who].table]
        q = finder.Query(who=self.who, season_type=wk.type, filters=((self.floor[0], "gte", self.floor[1]),), sort=self.stat)
        d = finder.run(q, table).rows if len(table) else table
        now = d[wk.is_now(d)] if len(d) else d
        if now.empty:
            return None
        best = now.iloc[0]
        v, pid, name, game = float(best[self.stat]), str(best["player_id"]), str(best["player_name"]), str(best["game_id"])
        p = place(d[self.stat].astype("float64"), [d["season"], d["week"]], v)
        mine = replace(q, first=wk.season, last=wk.season, player=pid)
        if p.rank + p.others <= 10:  # the ten best since 1999 have it: show them
            query, row, shown = {**q.params(), "t": "leaderboard"}, name, 10
        elif ((d["player_id"] == pid) & (d["season"] == wk.season) & (d["opponent"] == best["opponent"])).sum() > 1:
            # they have met twice, so the game can't be asked for on its own: show the player's season
            query, row, shown = {**mine.params(), "t": "leaderboard", "rows": "15"}, "", 15
        else:
            query, row, shown = {**replace(mine, opponent=str(best["opponent"])).params(), "t": "stat"}, "", 1
        when = f"{wk.name}, {wk.season}".replace("championships", "championship")  # as the Studio writes it

        def again() -> Place:
            ranked, volume, official = self.raw
            o = wk.official
            agree(official.lower(), v, o.loc[(o["PLAYER_ID"] == pid) & (o["GAME_ID"] == game), official].sum(), "nflverse's official player stats")
            if self.who in ("DEF", "K"):
                agree(official.lower(), v, from_plays(wk, self.stat, pid, game), "the play-by-play")
            x = wk.raw[finder.WHO[self.who].table]
            x = x[(x["SEASON_TYPE"] == wk.type) & (x[volume] >= self.floor[1])]
            if self.who == "DEF":  # offensive players make a few tackles and sacks too
                x = x[x["POSITION"].isin(["DE", "DT", "NT", "DL", "LB", "ILB", "OLB", "MLB", "CB", "S", "SS", "FS", "SAF", "DB"])]
            return recount(zip(zip(x["SEASON"], x["WEEK"]), x[ranked]), v)
        did = self.did.format(say(v))
        did = did.removesuffix("s") if v <= 1 else did
        return Pick(self.kind, f"{name} {did} against the {wk.nick(best['opponent'])}",
                    f"{wk.label} · {p.text(self.most)} of {p.n:,} {wk.games_word} games with {self.floor_text} since 1999",
                    f"{finder.WHO[self.who].label}, {wk.games_word} games since 1999, one player in one game", f"{self.floor_text} in the game",
                    wk.rarity(p), p, {"src": "finder", **query}, again,
                    lambda c: any(r.value == v and row in ("", r.name) and when in f"{r.name} · {r.detail}" for r in c.rows[:shown]), pid, game)


def agree(what: str, here: float, there: float, source: str) -> None:
    if here != there:
        raise Dropped(f"{what} is {here:g} here and {there:g} in {source}")


def from_plays(wk: Week, stat: str, pid: str, game: str) -> float:
    """A defender's or a kicker's number as the play-by-play has it: the sacks or interceptions the
    other offence gave up that no teammate is credited with, or the field goals on the scoreboard."""
    if stat in ("sacks", "interceptions"):
        d, o, column = wk.raw["defence"], wk.raw["offence"], stat.upper()
        d = d[d["GAME_ID"] == game]
        team = d.loc[d["PLAYER_ID"] == pid, "TEAM"].iloc[0]
        given = o.loc[(o["GAME_ID"] == game) & (o["TEAM"] != team), column].sum()
        return float(given - d.loc[(d["TEAM"] == team) & (d["PLAYER_ID"] != pid), column].sum())
    k, plays = wk.raw["kicking"], wk.file(f"game_plays/{wk.season}")
    k, plays = k[k["GAME_ID"] == game], plays[plays["GAME_ID"] == game]
    team, home = k.loc[k["PLAYER_ID"] == pid, "TEAM"].iloc[0], wk.raw["games"].set_index("GAME_ID").at[game, "HOME_TEAM"]
    side = "HOME" if team == home else "AWAY"
    good = plays[plays[f"{side}_SCORE"] - plays[f"{side}_SCORE_BEFORE"] == 3]
    if stat == "fg_made":
        return float(len(good) - k.loc[(k["TEAM"] == team) & (k["PLAYER_ID"] != pid), "FG_MADE"].sum())
    told = good["DESCRIPTION"].str.extract(r"(\d+) yard field goal is GOOD")[0].astype(float)
    if told.isna().any() and told.max() != k.loc[k["PLAYER_ID"] == pid, "FG_LONG"].iloc[0]:
        raise Dropped("the export holds the play text of a game's ten biggest plays only, and this kick isn't one")
    return float(told.max())


# --- one game, or one team in it ------------------------------------------------------------------

def comeback(wk: Week) -> Pick | None:
    """The winner that had been the least likely to win."""
    played = wk.cut(wk.w.games())
    played = played[(played["season_type"] == wk.type) & played["has_plays"] & (played["home_score"] != played["away_score"])]
    plays = [wk.w.dataset("game_plays", season) for season in sorted(played["season"].unique())]
    ends = [d.groupby("GAME_ID")["HOME_WP"].agg(["min", "max"]) for d in plays if d is not None]
    d = played.merge(pd.concat(ends), left_on="game_id", right_index=True) if ends else played.iloc[:0].assign(min=0.0, max=0.0)
    d["low"] = d["min"].where(d["home_score"] > d["away_score"], 1 - d["max"]).round(4)
    now = d[wk.is_now(d)].sort_values(["low", "game_id"])
    if now.empty:
        return None
    g = now.iloc[0]
    v, home, score = float(g["low"]), bool(g["home_score"] > g["away_score"]), (int(g["home_score"]), int(g["away_score"]))
    p = place(d["low"], [d["season"], d["week"]], v, up=False)
    won, lost = (g["home_team"], g["away_team"]) if home else (g["away_team"], g["home_team"])

    def drawn(c) -> bool:
        return bool(c.game) and (int(c.game.home_score), int(c.game.away_score)) == score \
            and abs(min(x if home else 1 - x for _, x in c.game.line) - v) < 0.0001

    def again() -> Place:
        this = wk.file(f"game_plays/{wk.season}")
        this = this[this["GAME_ID"] == g["game_id"]].sort_values("PLAY_NUMBER")
        # the chance after a play is the chance before the next: another column with the same low point
        agree("win probability", v, round(float((this["HOME_WP_AFTER"] if home else 1 - this["HOME_WP_AFTER"]).min()), 4), "the column after each play")
        agree("the margin", score[0] - score[1], this["HOME_SCORE"].iloc[-1] - this["AWAY_SCORE"].iloc[-1], "the last play")
        x = wk.raw["games"]
        margin = dict(zip(x["GAME_ID"], (x["HOME_SCORE"] - x["AWAY_SCORE"]).where(x["SEASON_TYPE"] == wk.type, 0)))
        low = {}  # the winner's lowest chance in each game
        for season in sorted(x["SEASON"].unique()):
            plays = wk.file(f"game_plays/{season}")
            if plays is None:
                continue
            for game, chance in plays.groupby("GAME_ID")["HOME_WP"]:
                if margin.get(game, 0) > 0:
                    low[game] = round(float(chance.min()), 4)
                elif margin.get(game, 0) < 0:
                    low[game] = round(float(1 - chance.max()), 4)
        return recount((((r.SEASON, r.WEEK), low[r.GAME_ID]) for r in x.itertuples() if r.GAME_ID in low), v, up=False)
    winners = f"{p.n:,} {wk.games_word} winners since 1999"
    return Pick("comeback", f"The {wk.nick(won)} beat the {wk.nick(lost)} from an estimated win chance of {f'{v:.1%}' if v >= 0.001 else 'under 0.1%'}",
                f"{wk.label} · " + (f"only {p.rank - 1:,} of {winners} came back from a lower chance" if p.rank > 1 else
                                    f"no other of {winners} came back from a lower chance"),
                f"Every {wk.games_word} game since 1999 with a winner and recorded plays; the chance is nflverse's estimate, play by play",
                "none, every such game counts", wk.rarity(p), p, {"src": "game", "game": g["game_id"], "t": "winprob"}, again, drawn, "", g["game_id"])


def team_epa(defence: bool) -> Callable[[Week], Pick | None]:
    """The best game by an offence, or by a defence: the fewest points its opponent's plays added."""
    side = "defence" if defence else "offence"

    def rule(wk: Week) -> Pick | None:
        d = wk.cut(wk.w.team_games())
        epa, plays = ("def_epa", "def_plays") if defence else ("total_epa", "plays")
        d = d[(d["season_type"] == wk.type) & (d["season"] >= EPA_FROM) & (d[plays] >= TEAM_PLAYS)]
        d = d.assign(each=(d[epa] / d[plays]).round(3))
        now = d[wk.is_now(d)].sort_values(["each", "team"], ascending=[defence, True])
        if now.empty:
            return None
        r = now.iloc[0]
        v, ran = float(r["each"]), r["opponent"] if defence else r["team"]  # whose plays they were
        p = place(d["each"], [d["season"], d["week"]], v, up=not defence)

        def again() -> Place:
            x = wk.raw["teams"]
            x = x[(x["SEASON_TYPE"] == wk.type) & (x["SEASON"] >= EPA_FROM) & (x["PLAYS"] >= TEAM_PLAYS)]
            mine = x[(x["GAME_ID"] == r["game_id"]) & (x["TEAM"] == ran)].iloc[0]
            agree("EPA per play", v, round(mine["TOTAL_EPA"] / mine["PLAYS"], 3), "the exported file")
            return recount(((w, round(a / b, 3)) for w, a, b in zip(zip(x["SEASON"], x["WEEK"]), x["TOTAL_EPA"], x["PLAYS"])), v, up=not defence)
        title = (f"The {wk.nick(r['team'])} defence held the {wk.nick(ran)} to {v:+.2f} EPA per play" if defence else
                 f"The {wk.nick(r['team'])} offence averaged {v:+.2f} EPA per play against the {wk.nick(r['opponent'])}")
        return Pick("team", title, f"{wk.label} · {p.text('lowest' if defence else 'highest')} of {p.n:,} {wk.games_word} games "
                    f"{'against' if defence else 'by'} an offence with {TEAM_PLAYS}+ plays since {EPA_FROM}",
                    f"Every team in {wk.games_word} games since {EPA_FROM} (EPA was on a wider scale before), passes and runs only",
                    f"{TEAM_PLAYS}+ plays by the offence", wk.rarity(p, EPA_FROM), p, {"src": "game", "game": r["game_id"], "t": "versus"}, again,
                    lambda c: any(f.label == "EPA per play" and f.text == f"{v + 0.0:+.3f}"
                                  for x in c.versus if x.name == wk.nick(ran) for f in x.figures), "", r["game_id"])
    return rule


# --- the season so far ----------------------------------------------------------------------------

def season_leader(stat: str, noun: str, floor: str, floor_text: str) -> Callable[[Week], Pick | None]:
    """The season's leader, against everyone's total through the same week of their season."""
    def rule(wk: Week) -> Pick | None:
        table = wk.tables["offence"]
        if wk.type != "REG" or wk.week < SEASON_FROM_WEEK or table.empty:
            return None
        q = finder.Query(who="ANY", level="season", filters=((floor, "gte", 1.0),), sort=stat)
        d = finder.run(q, table[table["week"] <= wk.week]).rows
        now, before = d[d["season"] == wk.season], finder.run(q, table[table["season"] < wk.season]).rows
        if now.empty or before.empty:
            return None
        best = now.iloc[0]
        v, record, pid, name = float(best[stat]), int(before[stat].iloc[0]), str(best["player_id"]), str(best["player_name"])
        p = place(d[stat].astype("float64"), [d["season"]], v)
        # the pace: the total for each game the team has played, times the games it plays
        team, dates = str(best["team"]).split("/")[-1], pd.concat([wk.w.games(), wk.w.upcoming_games()])
        dates = dates[(dates["season"] == wk.season) & (dates["game_type"] == "REG") & ((dates["home_team"] == team) | (dates["away_team"] == team))]
        games, total = int((dates["week"] <= wk.week).sum()), len(dates)

        def again() -> Place:
            o = wk.official[(wk.official["SEASON_TYPE"] == "REG") & (wk.official["WEEK"] <= wk.week)]
            agree(stat, v, o.loc[o["PLAYER_ID"] == pid, stat.upper()].sum(), "nflverse's official player stats")
            x = wk.raw["offence"]
            x = x[x["SEASON_TYPE"] == "REG"]
            agree("the most in a season", record, x[x["SEASON"] < wk.season].groupby(["SEASON", "PLAYER_ID"])[stat.upper()].sum().max(), "the exported file")
            to = x[x["WEEK"] <= wk.week].groupby(["SEASON", "PLAYER_ID"])[[stat.upper(), floor.upper()]].sum()
            to = to[to[floor.upper()] >= 1]
            return recount(zip(to.index.get_level_values(0), to[stat.upper()]), v)
        words, through = p.text("most"), f"through week {wk.week}"
        pace = f"pace {round(v / games * total):,} over {total} games; most" if total > games else "most"
        return Pick("season", f"{name} has {v:,.0f} {noun} {through} of {wk.season}",
                    f"{words[0].upper()}{words[1:]} by week {wk.week} of {p.n:,} player seasons with {floor_text} since 1999 · "
                    f"{pace} in a season since 1999: {record:,}",
                    f"All players, regular seasons since 1999, each counted {through}; pace = the total per team game, times the team's games",
                    f"{floor_text} in the season", f"{p.k} of {p.of} seasons since 1999 had a leader with this many by then, this one included.",
                    p, {"src": "finder", **replace(q, first=wk.season, last=wk.season).params(), "t": "leaderboard"}, again,
                    lambda c: c.rows[0].name == name and c.rows[0].value == v, pid)
    return rule


# the fixed order settles equal interest
RULES: dict[str, Callable[[Week], Pick | None]] = {
    "passing yards": GameRule("passing", "ANY", "passing_yards", "threw for {} yards", ("attempts", 15), "15+ pass attempts",
                              ("PASSING_YARDS", "ATTEMPTS", "PASSING_YARDS")),
    "rushing yards": GameRule("rushing", "ANY", "rushing_yards", "ran for {} yards", ("carries", 10), "10+ carries",
                              ("RUSHING_YARDS", "CARRIES", "RUSHING_YARDS")),
    "receiving yards": GameRule("receiving", "ANY", "receiving_yards", "had {} receiving yards", ("targets", 5), "5+ targets",
                                ("RECEIVING_YARDS", "TARGETS", "RECEIVING_YARDS")),
    "touchdowns": GameRule("scoring", "ANY", "scrimmage_tds", "scored {} rushing or receiving touchdowns", ("scrimmage_tds", 1),
                           "a rushing or receiving touchdown", ("TDS", "TDS", "TDS")),
    "sacks": GameRule("defence", "DEF", "sacks", "had {} sacks", ("sacks", 0.5), "half a sack or more", ("SACKS", "SACKS", "DEF_SACKS")),
    "interceptions": GameRule("defence", "DEF", "interceptions", "made {} interceptions", ("interceptions", 1), "an interception",
                              ("INTERCEPTIONS", "INTERCEPTIONS", "DEF_INTERCEPTIONS")),
    "longest field goal": GameRule("kicking", "K", "fg_long", "made a {}-yard field goal", ("fg_made", 1), "a field goal made",
                                   ("FG_LONG", "FG_MADE", "FG_LONG"), "longest"),
    "field goals": GameRule("kicking", "K", "fg_made", "made {} field goals", ("fg_made", 1), "a field goal made", ("FG_MADE", "FG_MADE", "FG_MADE")),
    "comeback": comeback,
    "team offence": team_epa(False),
    "team defence": team_epa(True),
    "season passing yards": season_leader("passing_yards", "passing yards", "attempts", "a pass attempt"),
    "season rushing yards": season_leader("rushing_yards", "rushing yards", "carries", "a carry"),
    "season receiving yards": season_leader("receiving_yards", "receiving yards", "receptions", "a catch"),
}


# --- choosing -------------------------------------------------------------------------------------

def check(wk: Week, p: Pick) -> tuple[bytes, model.Spec, str]:
    """The finished image, once its number has been confirmed and found on it."""
    again = p.again()
    if again != p.place:
        raise Dropped(f"counted again it is {again}, not {p.place}")
    spec = model.parse({**p.query, "title": p.title, "sub": p.subtitle})
    if (spec.title, spec.subtitle) != (p.title, p.subtitle):
        raise Dropped("its words don't fit a graphic")
    content = sources.build(spec, wk.w)
    if not p.drawn(content):
        raise Dropped("the graphic the Studio draws doesn't show this number")
    return templates.png(content, spec), spec, content.file


def small(png: bytes) -> bytes:
    """What Home shows: the image goes to every visitor, the full file only to whoever downloads it."""
    out = io.BytesIO()
    Image.open(io.BytesIO(png)).resize((PREVIEW, PREVIEW), Image.Resampling.LANCZOS).save(out, "WEBP", quality=82, method=6)
    return out.getvalue()


def choose(w, official: pd.DataFrame, log=print) -> pd.DataFrame:
    """Up to PICKS rows, rarest first, none COMMON: one per player, PER_KIND of a kind and, in the regular season, one
    per game. A playoff week has too few games for that."""
    wk, found = Week(w, official), []
    for name, rule in RULES.items():
        try:
            p = rule(wk)
        except Exception as err:  # one rule's trouble with this week's data must not cost the others
            log(f"  {name}: FAILED {err!r}")
            continue
        if p is None:
            log(f"  {name}: no data")
        else:
            found.append((p.place.k / p.place.of, name, p))
    rows, kinds, used = [], Counter(), set()
    for interest, name, p in sorted(found, key=lambda x: x[0]):  # sorted() keeps the order of RULES when equal
        mine = {x for x in (p.player, p.game if wk.type == "REG" else "") if x}
        if interest > COMMON:
            log(f"  {name}: {p.title}: too common ({interest:.1%})")
            continue
        if len(rows) == PICKS or kinds[p.kind] == PER_KIND or mine & used:
            log(f"  {name}: {p.title}: not needed ({interest:.1%})")
            continue
        try:
            png, spec, file = check(wk, p)
        except Exception as err:  # Dropped, or no rows to check it against: either way it isn't checked
            log(f"  {name}: DROPPED {p.title}: {err if isinstance(err, Dropped) else repr(err)}")
            continue
        kinds[p.kind] += 1
        used |= mine
        rows.append([len(rows) + 1, p.title, p.subtitle, p.filters, p.minimum, p.rarity, urlencode(spec.params()),
                     f"{p.title}. {p.subtitle}.", f"{file}-{spec.template}-square.png", png, small(png), wk.label, wk.season, wk.week])
        log(f"  {name}: PICKED {len(rows)}. {p.title} ({interest:.1%})")
    return pd.DataFrame(rows, columns=COLUMNS)


def main() -> None:
    import warehouse
    official, result = map(Path, sys.argv[1:])
    if warehouse.SOURCE != "snapshot":
        sys.exit("weekly.py reads an export: set GRIDIRON_DATA_SOURCE=snapshot, GRIDIRON_SNAPSHOT_URL and GRIDIRON_SNAPSHOT_DIR")
    if not official.exists():
        sys.exit("no official player stats to check the picks against, so no graphics")
    choose(warehouse, pd.read_parquet(official)).to_parquet(result, index=False)


if __name__ == "__main__":
    main()
