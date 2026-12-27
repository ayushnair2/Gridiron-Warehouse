"""Graphics of the week: up to five rare, checked stats from the latest finished week, drawn as images.

    python snapshot/weekly.py <file.parquet>

export.py runs this in a process of its own, with GRIDIRON_DATA_SOURCE=snapshot and the address of
the files it has just written. Everything is a fixed rule; nothing is written by a language model.

Each rule in RULES names the week's best at one thing and says how rare that is:
    interest = the share of weeks since 1999 whose best was at least this good
A 400-yard passing game and a 4-sack game can't be compared by size, or by their place among all
such games (there are 20 times as many games by defenders). "How often does a week give us one of
these?" is the same question for every rule. Season and streak rules ask it of seasons instead.

The five are the rarest that also pass check(): the number, its rank and the count behind it worked
out again without the dashboard's code, and found on the finished drawing. One that differs is
logged and dropped.
"""

import io
import os
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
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
SEASON_FROM_WEEK = 4   # season totals and paces mean little before this
STREAK_FROM = 3
TEAM_PLAYS = 40
EPA_FROM = 2001        # EPA runs on a wider scale in 1999-2000
COLUMNS = ["rank", "title", "subtitle", "filters", "minimum", "rarity", "query", "alt", "file", "png", "preview", "label", "season", "week"]
PREVIEW = 720          # pixels: sharp in a phone's full width, a third of the file


class Dropped(Exception):
    """Why a candidate isn't published."""


@dataclass(frozen=True)
class Pick:
    kind: str
    title: str
    subtitle: str
    filters: str
    minimum: str
    rarity: str
    interest: float                     # smaller is rarer
    query: dict                         # the Studio's own parameters
    numbers: tuple                      # every number the words use
    recount: Callable[[], tuple]        # the same numbers by another path; raises Dropped
    drawn: Callable[[object], bool]     # whether the graphic's content shows this value
    player: str = ""
    game: str = ""


class Week:
    """The week being reported on, and the data up to its end."""

    def __init__(self, w):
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
        self.end = self.season * 100 + self.week

    def cut(self, d: pd.DataFrame) -> pd.DataFrame:
        """Nothing after this week: a later one may be part-played."""
        s, k = ("SEASON", "WEEK") if "SEASON" in d else ("season", "week")
        return d[d[s].astype("int32") * 100 + d[k] <= self.end]

    def is_now(self, d: pd.DataFrame) -> pd.Series:
        return (d["season"] == self.season) & (d["week"] == self.week)

    @cached_property
    def tables(self) -> dict[str, pd.DataFrame]:
        return {t: self.cut(self.w.all_games(t)) for t in ("offence", "defence", "kicking")}

    def ask(self, q: finder.Query) -> pd.DataFrame:
        """The Stat Finder's answer, every row of it, best first."""
        table = self.tables[q.subject.table]
        return finder.run(q, table).rows if len(table) else pd.DataFrame()

    def nick(self, team: str) -> str:
        return self.w.teams_in(self.season).at[team, "team_nick"]

    # --- the second path: the exported files as they are, no dashboard code ---------------------

    def raw(self, name: str, columns: list[str] | None = None) -> pd.DataFrame:
        folder, files = Path(os.environ["GRIDIRON_SNAPSHOT_DIR"]), self.w.snapshot_status().manifest["files"]
        return pd.read_parquet(folder / files[name]["file"], columns=columns)

    @cached_property
    def raw_offence(self) -> pd.DataFrame:
        """The one-season files, which the Stat Finder doesn't read."""
        columns = ["SEASON", "WEEK", "SEASON_TYPE", "GAME_ID", "TEAM", "PLAYER_ID", "DROPBACKS", "SACKS", "CARRIES", "TARGETS", "RECEPTIONS",
                   "PASSING_YARDS", "RUSHING_YARDS", "RECEIVING_YARDS", "RUSHING_TDS", "RECEIVING_TDS", "INTERCEPTIONS"]
        names = [n for n in self.w.snapshot_status().manifest["files"] if n.startswith("player_games/")]
        d = pd.concat([self.raw(n, columns) for n in names], ignore_index=True)
        d["ATTEMPTS"], d["TDS"] = d["DROPBACKS"] - d["SACKS"], d["RUSHING_TDS"].astype(int) + d["RECEIVING_TDS"]
        return self.cut(d)

    @cached_property
    def raw_defence(self) -> pd.DataFrame:
        d = self.raw("defender_games", ["SEASON", "WEEK", "SEASON_TYPE", "GAME_ID", "TEAM", "PLAYER_ID", "POSITION", "SACKS", "INTERCEPTIONS"])
        return self.cut(d[d["POSITION"].isin(["DE", "DT", "NT", "DL", "LB", "ILB", "OLB", "MLB", "CB", "S", "SS", "FS", "SAF", "DB"])])

    @cached_property
    def raw_kicking(self) -> pd.DataFrame:
        return self.cut(self.raw("kicker_games", ["SEASON", "WEEK", "SEASON_TYPE", "GAME_ID", "TEAM", "PLAYER_ID", "FG_MADE", "FG_LONG"]))

    @cached_property
    def raw_teams(self) -> pd.DataFrame:
        return self.cut(self.raw("team_games")).set_index(["GAME_ID", "TEAM"])

    def raw_plays(self, game: str) -> pd.DataFrame:
        d = self.raw(f"game_plays/{self.season}")
        return d[d["GAME_ID"] == game].sort_values("PLAY_NUMBER")


# --- words -----------------------------------------------------------------------------------------

def standing(rank: int, others: int, most: str) -> str:
    """ "3rd most", "tied for 3rd most (12 others)"."""
    if others:
        return f"tied for {theme.ordinal(rank)} {most} ({others:,} other{'' if others == 1 else 's'})"
    return most if rank == 1 else f"{theme.ordinal(rank)} {most}"


def say(v: float) -> str:
    return f"{v:,.1f}" if v % 1 else f"{v:,.0f}"


def often(k: int, n: int, unit: str) -> str:
    return f"{k:,} of {n:,} {unit} since 1999 had a best at least this good, this one included."


# --- the best game of the week by one player ------------------------------------------------------

@dataclass(frozen=True)
class GameRule:
    kind: str
    who: str                       # the Stat Finder's group
    stat: str                      # what it is ranked by there
    did: str                       # "threw for {} yards"
    floor: tuple[str, float]       # least volume to be compared
    floor_text: str                # "15+ pass attempts"
    raw: tuple[str, str]           # (ranked column, volume column) of the exported file
    most: str = "most"

    def __call__(self, wk: Week) -> Pick | None:
        q = finder.Query(who=self.who, season_type=wk.type, filters=((self.floor[0], "gte", self.floor[1]),), sort=self.stat)
        d = wk.ask(q)
        now = d[wk.is_now(d)] if len(d) else d
        if now.empty:
            return None
        best = now.iloc[0]
        v, rank, n = float(best[self.stat]), int(best["rank"]), len(d)
        others = int((d["rank"] == rank).sum()) - 1
        weeks = d.groupby(["season", "week"])[self.stat].max()
        k, of = int((weeks >= v).sum()), len(weeks)
        pid, name, game = str(best["player_id"]), str(best["player_name"]), str(best["game_id"])
        if rank + others <= 10:  # the ten best since 1999 have it: show them
            query, row, place = {**q.params(), "t": "leaderboard"}, name, 10
        else:
            only = finder.Query(who=self.who, first=wk.season, last=wk.season, season_type=wk.type, sort=self.stat, player=pid,
                                opponent=str(best["opponent"]))
            query, row, place = {**only.params(), "t": "stat"}, "", 1
        when = f"{wk.name}, {wk.season}"  # as the Studio writes it
        when = when.replace("championships", "championship")

        def drawn(c) -> bool:
            return any(r.value == v and row in ("", r.name) and when in f"{r.name} · {r.detail}" for r in c.rows[:place])

        def recount() -> tuple:
            confirm(wk, self.stat, pid, game, v)
            side = finder.WHO[self.who].table
            raw = {"offence": wk.raw_offence, "defence": wk.raw_defence, "kicking": wk.raw_kicking}[side]
            raw = raw[(raw["SEASON_TYPE"] == wk.type) & (raw[self.raw[1]] >= self.floor[1])]
            x, tops = raw[self.raw[0]], raw.groupby(["SEASON", "WEEK"])[self.raw[0]].max()
            mine = float(raw.loc[(raw["PLAYER_ID"] == pid) & (raw["GAME_ID"] == game), self.raw[0]].iloc[0])
            return mine, int((x > mine).sum()) + 1, int((x == mine).sum()) - 1, int(x.notna().sum()), int((tops >= mine).sum()), len(tops)
        did = self.did.format(say(v))
        did = did.removesuffix("s") if v <= 1 else did
        return Pick(self.kind, f"{name} {did} against the {wk.nick(best['opponent'])}",
                    f"{wk.label} · {standing(rank, others, self.most)} of {n:,} {wk.games_word} games with {self.floor_text} since 1999",
                    f"{finder.WHO[self.who].label}, {wk.games_word} games since 1999, one player in one game",
                    f"{self.floor_text} in the game", often(k, of, f"{wk.games_word} weeks"), k / of,
                    {"src": "finder", **query}, (v, rank, others, n, k, of), recount, drawn, pid, game)


def confirm(wk: Week, stat: str, pid: str, game: str, v: float) -> None:
    """One player's number in one game, from a different source: nflverse's play-by-play for what its
    player stats say, or the other side of the ball. A credit to one player is what is left of the
    team's total after everyone else's."""
    offence, teams = wk.raw_offence, wk.raw_teams
    if stat in ("sacks", "interceptions"):
        d = wk.raw("defender_games", ["GAME_ID", "TEAM", "PLAYER_ID", stat.upper()])
        d = d[d["GAME_ID"] == game]
        team = d.loc[d["PLAYER_ID"] == pid, "TEAM"].iloc[0]
        total = offence.loc[(offence["GAME_ID"] == game) & (offence["TEAM"] != team), stat.upper()].sum()
        left, room = total - d.loc[(d["TEAM"] == team) & (d["PLAYER_ID"] != pid), stat.upper()].sum(), 0
    elif stat in ("fg_made", "fg_long"):
        k = wk.raw_kicking[wk.raw_kicking["GAME_ID"] == game]
        team, plays = k.loc[k["PLAYER_ID"] == pid, "TEAM"].iloc[0], wk.raw_plays(game)
        side = "HOME" if (wk.raw_teams.loc[game]["HOME_TEAM"] == team).all() else "AWAY"
        good = plays[plays[f"{side}_SCORE"] - plays[f"{side}_SCORE_BEFORE"] == 3]
        if stat == "fg_made":
            left, room = len(good) - k.loc[(k["TEAM"] == team) & (k["PLAYER_ID"] != pid), "FG_MADE"].sum(), 0
        else:
            told = good["DESCRIPTION"].dropna().str.extract(r"(\d+) yard field goal is GOOD")[0].dropna().astype(int)
            if len(told) < len(good) and v not in set(told):
                raise Dropped("the export holds the play text of a game's ten biggest plays only, and this kick isn't one")
            left, room = told.max(), 0
    else:
        mine, column = {"passing_yards": ("PASSING_YARDS", "PASSING_YARDS"), "receiving_yards": ("RECEIVING_YARDS", "PASSING_YARDS"),
                        "rushing_yards": ("RUSHING_YARDS", "RUSHING_YARDS"), "scrimmage_tds": ("TDS", "TOUCHDOWNS")}[stat]
        d = offence[offence["GAME_ID"] == game]
        team = d.loc[d["PLAYER_ID"] == pid, "TEAM"].iloc[0]
        d, total = d[d["TEAM"] == team], teams.loc[(game, team)]
        left = total[column] - d.loc[d["PLAYER_ID"] != pid, mine].sum()
        # kneel-downs count as carries in the player stats and aren't in the team's plays: up to 3 yards each
        room = 3 * (d["CARRIES"].sum() - total["RUSH_ATTEMPTS"]) if stat == "rushing_yards" else 0
    if not 0 <= left - v <= room:
        raise Dropped(f"{stat} {v:g}, but the team's total leaves {left:g} for this player")


# --- one game, or one team in it ------------------------------------------------------------------

def comeback(wk: Week) -> Pick | None:
    """The winner that had been the least likely to win."""
    played = wk.cut(wk.w.games())
    played = played[(played["season_type"] == wk.type) & played["has_plays"] & (played["home_score"] != played["away_score"])]
    ends = []
    for season in sorted(played["season"].unique()):
        plays = wk.w.dataset("game_plays", season)
        if plays is not None:
            ends.append(plays.groupby("GAME_ID")["HOME_WP"].agg(["min", "max"]))
    if not ends:
        return None
    d = played.merge(pd.concat(ends), left_on="game_id", right_index=True)
    d["low"] = d["min"].where(d["home_score"] > d["away_score"], 1 - d["max"]).round(4)
    now = d[wk.is_now(d)].sort_values(["low", "game_id"])
    if now.empty:
        return None
    g = now.iloc[0]
    v, n = float(g["low"]), len(d)
    rank, others = int((d["low"] < v).sum()) + 1, int((d["low"] == v).sum()) - 1
    weeks = d.groupby(["season", "week"])["low"].min()
    k, of, home = int((weeks <= v).sum()), len(weeks), bool(g["home_score"] > g["away_score"])
    won, lost = (g["home_team"], g["away_team"]) if home else (g["away_team"], g["home_team"])
    score = (int(max(g["home_score"], g["away_score"])), int(min(g["home_score"], g["away_score"])))
    chance = f"{v:.1%}" if v >= 0.001 else "under 0.1%"

    def drawn(c) -> bool:
        if not c.game or (int(c.game.home_score), int(c.game.away_score)) != (int(g["home_score"]), int(g["away_score"])):
            return False
        line = [p if home else 1 - p for _, p in c.game.line]
        return abs(min(line) - v) < 0.0001

    def recount() -> tuple:
        plays = wk.raw_plays(g["game_id"])
        after = plays["HOME_WP_AFTER"] if home else 1 - plays["HOME_WP_AFTER"]
        # the chance after one play is the chance before the next, so this column holds the low point too
        low, final = round(float(after.min()), 4), plays.iloc[-1]
        points = (int(final["HOME_SCORE"]), int(final["AWAY_SCORE"]))
        everyone = []
        results = wk.cut(wk.raw("games")).set_index("GAME_ID")
        results = results[results["SEASON_TYPE"] == wk.type]
        for season in results["SEASON"].unique():
            if f"game_plays/{season}" in wk.w.snapshot_status().manifest["files"]:
                p = wk.raw(f"game_plays/{season}", ["GAME_ID", "HOME_WP"])
                r = results.reindex(p["GAME_ID"])
                margin = pd.Series((r["HOME_SCORE"] - r["AWAY_SCORE"]).to_numpy(), index=p.index)
                chances = p["HOME_WP"].where(margin > 0, 1 - p["HOME_WP"])[margin.notna() & (margin != 0)]
                everyone.append(chances.groupby(p["GAME_ID"]).min().round(4))
        x = pd.concat(everyone)
        tops = x.groupby([results["SEASON"].reindex(x.index), results["WEEK"].reindex(x.index)]).min()
        return (low, int((x < low).sum()) + 1, int((x == low).sum()) - 1, len(x), int((tops <= low).sum()), len(tops),
                (max(points), min(points)))
    return Pick("comeback", f"The {wk.nick(won)} beat the {wk.nick(lost)} from an estimated win chance of {chance}",
                f"{wk.label} · {standing(rank, others, 'lowest point for a winner')} in {n:,} {wk.games_word} games since 1999",
                f"Every {wk.games_word} game since 1999 with a winner and recorded plays; the chance is nflverse's estimate, play by play",
                "none", often(k, of, f"{wk.games_word} weeks"), k / of, {"src": "game", "game": g["game_id"], "t": "winprob"},
                (v, rank, others, n, k, of, score), recount, drawn, "", g["game_id"])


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
        better = (lambda x, y: x < y) if defence else (lambda x, y: x > y)
        v, n = float(r["each"]), len(d)
        rank, others = int(better(d["each"], v).sum()) + 1, int((d["each"] == v).sum()) - 1
        weeks = d.groupby(["season", "week"])["each"].agg("min" if defence else "max")
        k, of = int((better(weeks, v) | (weeks == v)).sum()), len(weeks)
        ran = r["opponent"] if defence else r["team"]  # whose plays they were

        def drawn(c) -> bool:
            card = next((x for x in c.versus if x.name == wk.nick(ran)), None)
            return bool(card) and any(f.label == "EPA per play" and f.text == f"{v + 0.0:+.3f}" for f in card.figures)

        def recount() -> tuple:
            t = wk.raw_teams.loc[(r["game_id"], ran)]
            split = (t["PASS_EPA"] + t["RUSH_EPA"]) / (t["PASS_ATTEMPTS"] + t["RUSH_ATTEMPTS"])
            if abs(split - v) > 0.001:
                raise Dropped(f"{v:+.3f} EPA per play, but its passes and runs come to {split:+.3f}")
            x = wk.raw_teams[(wk.raw_teams["SEASON_TYPE"] == wk.type) & (wk.raw_teams["SEASON"] >= EPA_FROM) & (wk.raw_teams["PLAYS"] >= TEAM_PLAYS)]
            sign = -1 if defence else 1
            each, mine = sign * (x["TOTAL_EPA"] / x["PLAYS"]).round(3), sign * round(float(t["TOTAL_EPA"] / t["PLAYS"]), 3)
            tops = each.groupby([x["SEASON"], x["WEEK"]]).max()
            return sign * mine, int((each > mine).sum()) + 1, int((each == mine).sum()) - 1, len(each), int((tops >= mine).sum()), len(tops)
        title = (f"The {wk.nick(r['team'])} defence held the {wk.nick(ran)} to {v:+.2f} EPA per play" if defence else
                 f"The {wk.nick(r['team'])} offence averaged {v:+.2f} EPA per play against the {wk.nick(r['opponent'])}")
        return Pick("team", title, f"{wk.label} · {standing(rank, others, 'lowest' if defence else 'highest')} of {n:,} {wk.games_word} "
                    f"games by {'a defence' if defence else 'an offence'} since {EPA_FROM}",
                    f"Every team in {wk.games_word} games since {EPA_FROM} (EPA was on a wider scale before), passes and runs only",
                    f"{TEAM_PLAYS} plays by the offence", often(k, of, f"{wk.games_word} weeks").replace("1999", str(EPA_FROM)), k / of,
                    {"src": "game", "game": r["game_id"], "t": "versus"}, (v, rank, others, n, k, of), recount, drawn, "", r["game_id"])
    rule.__name__ = f"team_{side}"
    return rule


# --- the season so far ----------------------------------------------------------------------------

def season_leader(stat: str, noun: str, floor: str, floor_text: str) -> Callable[[Week], Pick | None]:
    """The season's leader, against everyone's total through the same week of their season."""
    def rule(wk: Week) -> Pick | None:
        table = wk.tables["offence"]
        if wk.type != "REG" or wk.week < SEASON_FROM_WEEK or wk.so_far or table.empty:
            return None
        q = finder.Query(who="ANY", level="season", filters=((floor, "gte", 1.0),), sort=stat)
        d = finder.run(q, table[table["week"] <= wk.week]).rows
        now = d[d["season"] == wk.season]
        before = finder.run(q, table[table["season"] < wk.season]).rows
        if now.empty or before.empty:
            return None
        best = now.iloc[0]
        v, rank, n = int(best[stat]), int(best["rank"]), len(d)
        others = int((d["rank"] == rank).sum()) - 1
        tops = d.groupby("season")[stat].max()
        k, of, record = int((tops >= v).sum()), len(tops), int(before[stat].iloc[0])
        pid, name, team = str(best["player_id"]), str(best["player_name"]), str(best["team"]).split("/")[-1]
        played, ahead = wk.w.games(), wk.w.upcoming_games()
        played = played[(played["season"] == wk.season) & (played["season_type"] == "REG")]
        mine = played[(played["home_team"] == team) | (played["away_team"] == team)]
        games = int((mine["week"] <= wk.week).sum())
        left = 0 if ahead.empty else int((((ahead["home_team"] == team) | (ahead["away_team"] == team)) & (ahead["game_type"] == "REG")
                                          & (ahead["season"] == wk.season)).sum())
        total = len(mine) + left
        pace = round(v / games * total)

        def drawn(c) -> bool:
            return c.rows[0].name == name and c.rows[0].value == v

        def recount() -> tuple:
            raw = wk.raw_offence[wk.raw_offence["SEASON_TYPE"] == "REG"]
            for _, g in raw[(raw["PLAYER_ID"] == pid) & (raw["SEASON"] == wk.season)].iterrows():
                confirm(wk, stat, pid, g["GAME_ID"], float(g[stat.upper()]))
            volume = {"attempts": "ATTEMPTS", "carries": "CARRIES", "receptions": "RECEPTIONS"}[floor]
            to = raw[raw["WEEK"] <= wk.week].groupby(["SEASON", "PLAYER_ID"])[[stat.upper(), volume]].sum()
            x = to.loc[to[volume] >= 1, stat.upper()]
            most = x.groupby("SEASON").max()
            y = int(x.loc[(wk.season, pid)])
            past = raw[raw["SEASON"] < wk.season].groupby(["SEASON", "PLAYER_ID"])[stat.upper()].sum().max()
            t = wk.raw_teams.reset_index()
            had = int(((t["TEAM"] == team) & (t["SEASON"] == wk.season) & (t["SEASON_TYPE"] == "REG")).sum())
            return (y, int((x > y).sum()) + 1, int((x == y).sum()) - 1, len(x), int((most >= y).sum()), len(most), int(past), had,
                    round(y * total / had))
        through = f"through week {wk.week}"
        ending = (f" · on pace for {pace:,} over {total} games (most in a season: {record:,})" if total > games else
                  f" · most in an earlier season: {record:,}")
        return Pick("season", f"{name} has {v:,} {noun} {through} of {wk.season}",
                    f"{standing(rank, others, 'most')[:1].upper()}{standing(rank, others, 'most')[1:]} {through} of {n:,} player seasons since 1999{ending}",
                    f"All players, regular seasons since 1999, each counted {through}; pace = the total per team game, times the team's games",
                    f"{floor_text} in the season", f"{k} of {of} seasons since 1999 had a leader with this many by then, this one included.",
                    k / of, {"src": "leaders", "pos": "ALL", "season": str(wk.season), "by": stat, "t": "leaderboard"},
                    (v, rank, others, n, k, of, record, games, pace), recount, drawn, pid)
    rule.__name__ = f"season_{stat}"
    return rule


def touchdown_streak(wk: Week) -> Pick | None:
    """Games in a row this season with a rushing or receiving touchdown, still running."""
    if wk.type != "REG" or wk.so_far or wk.tables["offence"].empty:
        return None
    d = wk.ask(finder.Query(who="ANY", sort="scrimmage_tds")).sort_values(["player_id", "season", "week"])
    d = d.assign(player_id=d["player_id"].astype(str), hit=d["scrimmage_tds"] > 0)
    d["run"] = (~d["hit"]).groupby([d["player_id"], d["season"]]).cumsum()
    runs = d[d["hit"]].groupby(["season", "player_id", "run"]).agg(
        n=("week", "size"), first=("week", "min"), last=("week", "max"), name=("player_name", "last"), game=("game_id", "last")).reset_index()
    now = runs[(runs["season"] == wk.season) & (runs["last"] == wk.week)].sort_values(["n", "name"], ascending=[False, True])
    if now.empty or now["n"].iloc[0] < STREAK_FROM:
        return None
    r = now.iloc[0]
    v, first, pid = int(r["n"]), int(r["first"]), r["player_id"]
    tops = runs.groupby("season")["n"].max()
    k, of, same = int((tops >= v).sum()), int(d["season"].nunique()), int((runs["n"] >= v).sum())
    weeks = d.loc[(d["player_id"] == pid) & (d["season"] == wk.season) & d["week"].between(first, wk.week), "week"].tolist()

    def drawn(c) -> bool:
        return {f"Week {x}, {wk.season}" for x in weeks} <= {x.name for x in c.rows if x.value >= 1}

    def recount() -> tuple:
        raw = wk.raw_offence[wk.raw_offence["SEASON_TYPE"] == "REG"].sort_values("WEEK")
        longest, long_enough, mine = {}, 0, (0, 0)
        for (season, player), g in raw[raw["TDS"].groupby([raw["SEASON"], raw["PLAYER_ID"]]).transform(lambda t: (t > 0).sum()) >= v].groupby(
                ["SEASON", "PLAYER_ID"]):
            count, start = 0, 0
            for week, tds in [*zip(g["WEEK"], g["TDS"]), (99, 0)]:
                if tds:
                    count, start = count + 1, start or week
                    if (season, player, week) == (wk.season, pid, wk.week):
                        mine = (count, start)
                else:
                    long_enough += count >= v
                    longest[season] = max(longest.get(season, 0), count)
                    count, start = 0, 0
        for _, g in raw[(raw["PLAYER_ID"] == pid) & (raw["SEASON"] == wk.season) & raw["WEEK"].between(first, wk.week)].iterrows():
            confirm(wk, "scrimmage_tds", pid, g["GAME_ID"], float(g["TDS"]))
        return (*mine, sum(x >= v for x in longest.values()), raw["SEASON"].nunique(), long_enough)
    seasons = f"{k} of {of} seasons since 1999 had a streak this long, this one included."
    return Pick("streak", f"{r['name']} has scored in {v} games in a row",
                f"Weeks {first}–{wk.week}, {wk.season} · {same:,} streak{'' if same == 1 else 's'} this long within a regular season since 1999",
                "All players, regular-season games since 1999, streaks within one season; rushing and receiving touchdowns. "
                "A game without a pass, carry or target isn't counted either way",
                "one touchdown in each game", seasons, k / of,
                {"src": "finder", **finder.Query(who="ANY", first=wk.season, last=wk.season, filters=(("scrimmage_tds", "gte", 1.0),),
                                                 sort="scrimmage_tds", player=pid).params(), "t": "leaderboard", "rows": "15"},
                (v, first, k, of, same), recount, drawn, pid, r["game"])


# the fixed order settles equal interest
RULES: dict[str, Callable[[Week], Pick | None]] = {
    "passing yards": GameRule("passing", "ANY", "passing_yards", "threw for {} yards", ("attempts", 15), "15+ pass attempts",
                              ("PASSING_YARDS", "ATTEMPTS")),
    "rushing yards": GameRule("rushing", "ANY", "rushing_yards", "ran for {} yards", ("carries", 10), "10+ carries", ("RUSHING_YARDS", "CARRIES")),
    "receiving yards": GameRule("receiving", "ANY", "receiving_yards", "had {} receiving yards", ("targets", 5), "5+ targets",
                                ("RECEIVING_YARDS", "TARGETS")),
    "touchdowns": GameRule("scoring", "ANY", "scrimmage_tds", "scored {} touchdowns", ("scrimmage_tds", 1),
                           "a rushing or receiving touchdown", ("TDS", "TDS")),
    "sacks": GameRule("defence", "DEF", "sacks", "had {} sacks", ("sacks", 0.5), "at least half a sack", ("SACKS", "SACKS")),
    "interceptions": GameRule("defence", "DEF", "interceptions", "made {} interceptions", ("interceptions", 1), "an interception",
                              ("INTERCEPTIONS", "INTERCEPTIONS")),
    "longest field goal": GameRule("kicking", "K", "fg_long", "made a {}-yard field goal", ("fg_made", 1), "a field goal made",
                                   ("FG_LONG", "FG_MADE"), "longest"),
    "field goals": GameRule("kicking", "K", "fg_made", "made {} field goals", ("fg_made", 1), "a field goal made", ("FG_MADE", "FG_MADE")),
    "comeback": comeback,
    "team offence": team_epa(False),
    "team defence": team_epa(True),
    "season passing yards": season_leader("passing_yards", "passing yards", "attempts", "one pass attempt"),
    "season rushing yards": season_leader("rushing_yards", "rushing yards", "carries", "one carry"),
    "season receiving yards": season_leader("receiving_yards", "receiving yards", "receptions", "one catch"),
    "touchdown streak": touchdown_streak,
}


# --- choosing -------------------------------------------------------------------------------------

def check(wk: Week, p: Pick) -> tuple[bytes, model.Spec, str]:
    """The finished image, once its numbers have been worked out twice and found on it."""
    again = p.recount()
    if len(again) != len(p.numbers) or any(a != b for a, b in zip(again, p.numbers)):
        raise Dropped(f"worked out again it is {again}, not {p.numbers}")
    spec = model.parse({**p.query, "title": p.title, "sub": p.subtitle})
    if (spec.title, spec.subtitle) != (p.title, p.subtitle):
        raise Dropped("its words don't fit a graphic")
    try:
        content = sources.build(spec, wk.w)
    except sources.NoGraphic as err:
        raise Dropped(f"the Studio can't draw it: {err}") from err
    if not p.drawn(content):
        raise Dropped("the graphic the Studio draws doesn't show this number")
    return templates.png(content, spec), spec, content.file


def small(png: bytes) -> bytes:
    """What Home shows: the image goes to every visitor, the full file only to whoever downloads it."""
    out = io.BytesIO()
    Image.open(io.BytesIO(png)).resize((PREVIEW, PREVIEW), Image.Resampling.LANCZOS).save(out, "WEBP", quality=82, method=6)
    return out.getvalue()


def choose(w, log=print) -> pd.DataFrame:
    """Up to PICKS rows, rarest first: one per player and per game, PER_KIND of a kind."""
    if w.games().empty:
        return pd.DataFrame(columns=COLUMNS)
    wk = Week(w)
    found = []
    for name, rule in RULES.items():
        try:
            p = rule(wk)
        except Exception as err:  # one rule's trouble with this week's data must not cost the others
            log(f"  {name}: FAILED {type(err).__name__}: {err}")
            continue
        if p is None:
            log(f"  {name}: no data")
        else:
            found.append((name, p))
    rows, kinds, used = [], Counter(), set()
    for name, p in sorted(found, key=lambda x: x[1].interest):  # sorted() keeps the order of RULES when equal
        mine = {x for x in (p.player, p.game) if x}
        if len(rows) == PICKS or kinds[p.kind] == PER_KIND or mine & used:
            log(f"  {name}: {p.title}: not needed ({p.interest:.1%})")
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
        log(f"  {name}: PICKED {len(rows)}. {p.title} ({p.interest:.1%})")
    return pd.DataFrame(rows, columns=COLUMNS)


def main() -> None:
    import warehouse
    if warehouse.SOURCE != "snapshot":
        sys.exit("weekly.py reads an export: set GRIDIRON_DATA_SOURCE=snapshot, GRIDIRON_SNAPSHOT_URL and GRIDIRON_SNAPSHOT_DIR")
    choose(warehouse).to_parquet(sys.argv[1], index=False)


if __name__ == "__main__":
    main()
