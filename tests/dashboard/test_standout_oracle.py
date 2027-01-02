"""The ranking engine against a second calculation written from the page's rules, in plain loops.

Only definitions come from finder.py: a stat's columns, format, minimums and gaps. Nothing here may call
standout.py's or finder.py's ranking code. rank_check.py runs the same calculation on the published data.
"""

import datetime as dt
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import finder  # noqa: E402
import standout  # noqa: E402
from standout import Ask  # noqa: E402

STATS = {"offence": finder.OFFENCE, "defence": finder.DEFENCE, "kicking": finder.KICKING, "punting": finder.PUNTING, "return": finder.RETURNS}
GROUPS = {"offence": {"QB": {"QB"}, "RB": {"RB", "FB"}, "WR": {"WR"}, "TE": {"TE"}},
          "defence": {"DL": {"DE", "DT", "NT", "DL"}, "LB": {"LB", "ILB", "OLB", "MLB"}, "DB": {"CB", "S", "SS", "FS", "SAF", "DB"}}}
USAGE = {"attempts", "carries", "fg_att", "punt_yards"}
PASSING = {"passing_yards", "passing_tds", "completions", "interceptions", "sacks", "completion_pct", "yards_per_attempt", "passer_rating"}
RUSHING = {"rushing_yards", "rushing_tds", "yards_per_carry"}
RECEIVING = {"receiving_yards", "receiving_tds", "receptions", "targets", "yards_per_catch", "catch_pct"}
OTHER_JOBS = {"QB": RECEIVING | {"scrimmage_yards", "scrimmage_tds"}, "RB": PASSING, "WR": PASSING | RUSHING, "TE": PASSING | RUSHING}
# fewer is better: (the volume counted, the rate whose minimum applies)
FEWER = {("offence", "interceptions"): ("attempts", "completion_pct"), ("offence", "sacks"): ("attempts", "completion_pct"),
         **{("punting", k): ("punts", "punt_avg") for k in ("touchbacks", "return_yards_allowed", "punts_blocked")}}
GAMES = {"game": 1, "season": 8, "career": 50}
RATING = ("attempts", "completions", "passing_yards", "passing_tds", "interceptions")
# a game's figure worked out from other columns: (columns added, columns taken away)
BUILT = {"attempts": (("dropbacks",), ("sacks",)), "plays": (("dropbacks", "carries", "targets"), ()),
         "scrimmage_yards": (("rushing_yards", "receiving_yards"), ()), "scrimmage_tds": (("rushing_tds", "receiving_tds"), ()),
         "total_tds": (("passing_tds", "rushing_tds", "receiving_tds"), ()), "tackle_tries": (("tackles", "missed_tackles"), ()),
         "punt_tries": (("punts", "punts_blocked"), ()), "return_yards": (("punt_return_yards", "kickoff_return_yards"), ()),
         "return_tds": (("punt_return_tds", "kickoff_return_tds"), ())}


def columns(table):
    return list(dict.fromkeys(c for s in STATS[table].values() for c in ((s.column,) if s.column else s.over[:2] if s.over else RATING)))


def game_columns(table):
    """What those are worked out from, as the tables hold it."""
    return list(dict.fromkeys(x for c in columns(table) for x in (sum(BUILT[c], ()) if c in BUILT else (c,))))


def printed(value, stat):
    return float(format(value, stat.fmt).replace(",", ""))


class Oracle:
    """`tables` and `schedule` are lists of dicts, None where a figure is missing."""

    def __init__(self, tables, schedule):
        self.tables = {t: sorted(rows, key=lambda r: (r["season"], r["week"])) for t, rows in tables.items()}
        self.schedule = schedule
        self.day = {g["game_id"]: str(g["gameday"])[:10] for g in schedule}
        self.latest = max(g["season"] for g in schedule)
        self.cache = {}

    def inside(self, r, a):
        first, last = {"now": (self.latest, self.latest), "season": (a.first, a.first), "range": (a.first, a.last)}.get(a.when, (1999, self.latest))
        return (first <= r["season"] <= last and a.season_type in ("ALL", r["season_type"])
                and (a.when != "dates" or a.start <= self.day[r["game_id"]] <= a.end))

    def rows(self, table, a):
        rows = [r for r in self.tables[table] if self.inside(r, a)]
        if a.when != "last":
            return rows
        newest = self.tables[table][-1]["season"]
        active = {r["player_id"] for r in self.tables[table] if r["season"] == newest}
        each = defaultdict(list)
        for r in rows:
            each[r["player_id"]].append(r)
        return [r for p, mine in each.items() if p in active and len(mine) >= a.games for r in mine[-a.games:]]

    def added_up(self, table, a):
        key = (table, a.when, a.first, a.last, a.games, a.start, a.end, a.season_type)
        if key not in self.cache:
            people, peaks = {}, {s.column for s in STATS[table].values() if s.peak}
            cols = [(c, *BUILT.get(c, ((c,), ()))) for c in columns(table)]
            for r in self.rows(table, a):
                p = people.setdefault(r["player_id"], {"games": 0, "seasons": set(), "listed": [], "sum": {}})
                p["games"] += 1
                p["seasons"].add(r["season"])
                p["listed"].append(r.get("position"))
                p["name"], total = r["player_name"], p["sum"]
                for c, plus, minus in cols:
                    parts = [r[x] for x in plus] + [r[x] for x in minus]
                    if None in parts:
                        continue
                    v = sum(r[x] for x in plus) - sum(r[x] for x in minus)
                    total[c] = v if c not in total else max(total[c], v) if c in peaks else total[c] + v
            for p in people.values():
                p["group"] = next((g for g, codes in GROUPS.get(table, {}).items() if self.mostly(p["listed"], codes)), None)
                p["defends"] = table == "defence" and self.mostly(p["listed"], set().union(*GROUPS["defence"].values()))
            self.cache[key] = people
        return self.cache[key]

    @staticmethod
    def mostly(listed, codes):
        n = sum(x in codes for x in listed)
        return 2 * n > len(listed) or (2 * n == len(listed) and listed[-1] in codes)

    def minimum(self, floor, a):
        """A season's minimum scaled to the window. A rate is never worked out from fewer than three."""
        lowest = 1 if floor is GAMES else 3
        if a.when == "last":
            part = a.games / 17
        else:
            games = [g for g in self.schedule if self.inside(g, a)]
            regular = [g for g in games if g["season_type"] == "REG"]
            if not regular:
                years, quarter = len({g["season"] for g in games}), floor["season"] / 4
                return max(lowest, round(min(quarter * years, max(floor["career"] / 10, quarter))))
            played = defaultdict(Counter)
            for g in regular:
                played[g["season"]].update((g["home_team"], g["away_team"]))
            part = sum(min(1, max(c.values()) / (17 if y >= 2021 else 16)) for y, c in played.items())
        return max(lowest, floor["game"], round(min(floor["season"] * part, floor["career"])))

    def over_a_season(self, a):
        """Whether the window is longer than one season, or one year's playoffs."""
        if a.when == "last":
            return a.games > 17
        games = [g for g in self.schedule if self.inside(g, a)]
        regular = [g for g in games if g["season_type"] == "REG"]
        whole = {"game": 0, "season": 1000, "career": 10**9}
        return self.minimum(whole, a) > 1000 if regular else len({g["season"] for g in games}) > 1

    @staticmethod
    def value(s, total):
        if s.column:
            return total.get(s.column)
        need = s.over[:2] if s.over else RATING
        if any(total.get(c) is None for c in need):
            return None
        if s.over:
            return s.over[2] * total[need[0]] / total[need[1]] if total[need[1]] > 0 else None
        n, done, yards, tds, picks = (total[c] for c in RATING)
        if n <= 0:
            return None
        parts = (done / n - 0.3) * 5, (yards / n - 3) / 4, tds / n * 20, 2.375 - picks / n * 25
        return sum(min(max(x, 0), 2.375) for x in parts) / 6 * 100

    def rivals(self, table, pid, versus, people):
        """(who is compared, the player's position). None when nobody is."""
        me = people[pid]
        if table == "defence":
            # someone with no one main position is compared with all defenders, and a two-way player with everyone who has a stat
            if versus == "position" and me["group"]:
                return {p for p, x in people.items() if x["group"] == me["group"]}, None
            if me["defends"]:
                return {p for p, x in people.items() if x["defends"]}, None
            return (set(people), None) if versus == "all" and me["sum"]["tackles"] >= standout.TWO_WAY else None
        if table != "offence" or versus == "all":
            return set(people), me["group"]
        if not me["group"]:
            return None
        backs = {"RB", "WR", "TE"}
        wanted = backs if versus == "wider" and me["group"] in backs else {me["group"]}
        return {p for p, x in people.items() if x["group"] in wanted}, me["group"]

    def ranks(self, table, a):
        """key -> value, rank, tied, of, percentile, least, leaders for every stat this player is ranked in."""
        people = self.added_up(table, a)
        who = self.rivals(table, a.player, a.versus, people) if a.player in people else None
        if not who:
            return {}
        rivals, role = who
        seasons = people[a.player]["seasons"] if a.when == "last" else set().union(*(p["seasons"] for p in people.values()))
        out = {}
        for key, s in STATS[table].items():
            missing = lambda ys: any(lo <= y <= hi for y in ys for lo, hi in s.gaps)  # noqa: E731, B023
            if not s.better or key in USAGE or key in OTHER_JOBS.get(role, ()) or missing(seasons):
                continue
            rate, fewer = bool(s.over or s.formula), (table, key) in FEWER
            if a.weak and not (rate or fewer or key == "epa"):
                continue
            if fewer and self.over_a_season(a):  # a career's interceptions mostly count its length
                continue
            highest = (s.better > 0) != a.weak
            exact = {p: self.value(s, people[p]["sum"]) for p in rivals if not missing(people[p]["seasons"])}
            shown = {p: printed(v, s) for p, v in exact.items() if v is not None}
            if a.player not in shown:
                continue
            mine = shown[a.player]
            if rate or (fewer and not a.weak):
                volume, model = FEWER[table, key] if fewer else ((s.over[1] if s.over else "attempts"), key)
                least = self.minimum(STATS[table][model].floor, a)
                pool = {p: v for p, v in shown.items() if people[p]["sum"].get(volume, 0) >= least}
            else:
                if highest and mine <= 0:  # not in the rules: a total of nothing is not a place from the top
                    continue
                least = a.games if a.when == "last" else self.minimum(GAMES, a)
                pool = {p: v for p, v in shown.items() if people[p]["games"] >= least or (highest and v >= mine)}
            if a.player not in pool or len(pool) < 5:
                continue
            ahead = lambda x, y: x > y if highest else x < y  # noqa: E731, B023
            best = max(pool.values()) if highest else min(pool.values())
            tied = sum(v == mine for v in pool.values())
            beaten = sum(v < mine if s.better > 0 else v > mine for v in pool.values())
            out[key] = {"value": exact[a.player], "rank": 1 + sum(ahead(v, mine) for v in pool.values()), "tied": tied, "of": len(pool),
                        "percentile": 100 * (beaten + tied / 2) / len(pool) if len(pool) >= 20 else None, "least": least,
                        "leaders": sorted(people[p]["name"] for p, v in pool.items() if v == best and p != a.player)}
        return out


def engine_lines(a, tables, load, latest):
    """Every line find() ranks, whatever its standing."""
    real, standout.holds = standout.holds, lambda line, top: True
    try:
        found = standout.find(a, tables, load, latest, "")
    finally:
        standout.holds = real
    return {(x.table, x.stat.key): x for line in found.lines for x in (line, *line.also)}


def compare(a, oracle, load):
    """(lines both sides ranked, [what differs])"""
    tables = [t for t, rows in oracle.tables.items() if any(r["player_id"] == a.player for r in rows)]
    theirs = engine_lines(a, tables, load, oracle.latest)
    ours, compared = {}, False
    for t in tables:
        people = oracle.added_up(t, a)
        if a.player not in people or not oracle.rivals(t, a.player, a.versus, people):
            continue
        # returns, kicks and punts count only for somebody with the games for it, when they have another job
        if t in ("return", "kicking", "punting") and compared and people[a.player]["games"] < (a.games if a.when == "last" else oracle.minimum(GAMES, a)):
            continue
        compared = True
        ours |= {(t, k): v for k, v in oracle.ranks(t, a).items()}
    wrong = [f"{a} {k}: only the {'engine' if k in theirs else 'check'} ranks it, {theirs.get(k) or ours[k]}" for k in sorted(theirs.keys() ^ ours.keys())]
    for k in sorted(theirs.keys() & ours.keys()):
        line, want = theirs[k], ours[k]
        for name, w in want.items():
            got = sorted(line.leaders) if name == "leaders" else getattr(line, name)
            if got != (pytest.approx(w, rel=1e-6, abs=1e-6) if isinstance(w, float) else w):
                wrong.append(f"{a} {k} {name}: engine {got}, check {w} (value {want['value']}, rank {want['rank']} of {want['of']})")
    return theirs, wrong


# --- made-up seasons ------------------------------------------------------------------------

SEASONS = (2010, 2012, 2017, 2018, 2020, 2021, 2022)
TEAMS = ("AA", "BB", "CC", "DD")
NULLABLE = {"snaps": 2011, "tackles_for_loss": 2011, "targets": 2017, "yards_allowed": 2017, "pressures": 2017, "missed_tackles": 2017}


def made_schedule(rng):
    games = []
    for y in SEASONS:
        for week in range(1, 10 if y == SEASONS[-1] else 22):
            kind = "REG" if week <= 17 else "POST"
            teams = rng.sample(TEAMS, 4)
            pairs = [teams[:2], teams[2:]][:1 if week in (5, 20, 21) else 2]
            games += [{"game_id": f"{y}_{week:02d}_{v}_{h}", "season": y, "week": week, "season_type": kind, "home_team": h, "away_team": v,
                       "gameday": dt.date(y, 9, 8) + dt.timedelta(weeks=week - 1, days=i)} for i, (h, v) in enumerate(pairs)]
    return games


def made_tables(rng, schedule):
    tables = {t: [] for t in STATS}
    jobs = ["QB"] * 9 + ["RB"] * 9 + ["WR"] * 14 + ["TE"] * 6 + ["DE"] * 8 + ["LB"] * 8 + ["CB"] * 9 + ["K"] * 7 + ["P"] * 7
    moves = {"QB": "WR", "RB": "FB", "WR": "RB", "TE": "WR", "DE": "OLB", "LB": "SS", "CB": "LB", "K": "K", "P": "P"}
    for i, job in enumerate(jobs):
        pid, first, last = f"00-{i:07d}", *sorted(rng.choices(SEASONS, k=2))
        if rng.random() < 0.6:
            last = SEASONS[-1]
        idle, plays, mover, team = i % 11 == 0, rng.choice((0.3, 0.8, 1)), rng.random() < 0.4, rng.choice(TEAMS)
        gone = rng.choice([(y, w) for y in SEASONS for w in (1, 9)])  # when the position changes
        for g in schedule:
            y = g["season"]
            if rng.random() < 0.02:
                team = rng.choice(TEAMS)
            if not first <= y <= last or team not in (g["home_team"], g["away_team"]) or rng.random() > plays:
                continue
            spot = moves[job] if mover and (y, g["week"]) >= gone else job
            row = {"player_id": pid, "player_name": f"Player {i}", "season": y, "week": g["week"], "season_type": g["season_type"],
                   "game_id": g["game_id"], "team": team, "opponent": g["away_team"] if team == g["home_team"] else g["home_team"]}
            n = lambda *few: 0 if idle else rng.choice(few)  # noqa: E731, B023
            if job in ("QB", "RB", "WR", "TE"):
                # now and then a trick play: another position's job
                trick = rng.random() < 0.1
                passes, runs, catches = n(20, 30) if spot == "QB" else 2 * trick, n(0, 5, 10), trick if spot == "QB" else n(0, 2, 4)
                sacked, done = n(0, 1, 2) if passes > 2 else 0, passes // 2
                tables["offence"].append(row | {
                    "position": spot, "dropbacks": passes, "sacks": sacked, "completions": done, "passing_yards": done * n(8, 10, 12),
                    "passing_tds": n(0, 1, 2) if passes else 0, "interceptions": n(0, 1) if passes else 0, "carries": runs,
                    "rushing_yards": runs * n(2, 4, 5), "rushing_tds": n(0, 0, 1) if runs else 0, "targets": catches * 2, "receptions": catches,
                    "receiving_yards": catches * n(5, 10), "receiving_tds": n(0, 0, 1) if catches else 0, "epa": n(-6.5, -2.0, 0.5, 2.0, 5.5)})
            if job in ("DE", "LB", "CB") or (job == "WR" and rng.random() < 0.1):
                tries = n(0, 2, 5)
                full = {c: n(0, 0, 1, 2) for c in columns("defence") if c not in BUILT} | {
                    "position": spot, "sacks": n(0.0, 0.0, 0.5, 1.0), "tackles": tries, "solo_tackles": tries // 2, "targets": n(0, 3, 5),
                    "missed_tackles": n(0, 1), "yards_allowed": n(0, 20, 40)}
                tables["defence"].append(row | full | {c: None for c, until in NULLABLE.items() if y <= until})
            if job == "K":
                tries = {c: n(0, 1, 2) for c in ("fg_att_50", "fg_att_40_49", "pat_att")}
                made = {c.replace("att", "made"): max(0, v - n(0, 0, 1)) for c, v in tries.items()}
                fg = made["fg_made_50"] + made["fg_made_40_49"]
                tables["kicking"].append(row | tries | made | {
                    "fg_made": fg, "fg_att": tries["fg_att_50"] + tries["fg_att_40_49"], "fg_long": n(45, 51, 55) if fg else None,
                    "points": 3 * fg + made["pat_made"], "winning_fg_made": n(0, 0, 1) if fg else 0})
            if job == "P":
                kicks = n(0, 3, 5)
                tables["punting"].append(row | {
                    "punts": kicks, "punts_blocked": n(0, 0, 0, 1), "punt_yards": kicks * n(40, 45), "net_yards": kicks * n(36, 40),
                    "punt_long": n(50, 55, 60) if kicks else None, "inside_20": n(0, 1, 2) if kicks else 0, "touchbacks": n(0, 1) if kicks else 0,
                    "fair_catches": n(0, 1) if kicks else 0, "return_yards_allowed": n(0, 5, 10) if kicks else 0})
            if job in ("RB", "CB"):
                back = {f"{k}_returns": n(0, 1, 3) for k in ("punt", "kickoff")}
                tables["return"].append(row | {"position": spot} | back | {
                    f"{k}_return_{c}": back[f"{k}_returns"] and v for k in ("punt", "kickoff") for c, v in (("yards", n(5, 10, 25)), ("tds", n(0, 0, 0, 1)))})
    return tables


def random_ask(rng, pid, seasons, day):
    """`day(season)` is a random date in it."""
    when = rng.choice(list(standout.WHEN))
    a = {"when": when, "versus": rng.choice(list(standout.VERSUS)), "season_type": rng.choice(("REG", "REG", "POST", "ALL")), "weak": rng.random() < 0.35}
    first, last = sorted((rng.choice(seasons), rng.choice(seasons)))
    if when in ("season", "range"):
        a |= {"first": first, "last": first if when == "season" else last}
    elif when == "last":
        a["games"] = rng.choice((3, 5, 10, 17, 30))
    elif when == "dates":
        a["start"], a["end"] = sorted((day(first), day(last)))
    return Ask(player=pid, **a)


def loader(frames, schedule):
    cache = {}

    def load(table, w):
        if (table, w) not in cache:
            cache[table, w] = standout.totals(table, frames[table], w, schedule)
        return cache[table, w]
    return load


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_rank_matches_a_second_calculation(seed):
    rng = random.Random(seed)
    schedule = made_schedule(rng)
    tables = made_tables(rng, schedule)
    oracle = Oracle(tables, schedule)
    load = loader({t: pd.DataFrame(rows) for t, rows in tables.items()}, pd.DataFrame(schedule))
    people = sorted({(r["player_id"], y) for rows in tables.values() for r in rows for y in [r["season"]]})
    days = {y: [str(g["gameday"]) for g in schedule if g["season"] == y] for y in SEASONS}
    wrong, seen = [], Counter()
    for _ in range(240):
        pid, year = rng.choice(people)
        a = random_ask(rng, pid, [year, *SEASONS], lambda y: rng.choice(days[y]))
        lines, bad = compare(a, oracle, load)
        wrong += bad
        seen.update({"asks with ranks": bool(lines), "lines": len(lines), "weak": a.weak and len(lines), a.when: len(lines), a.versus: len(lines),
                     a.season_type: len(lines), "ties": sum(x.tied > 1 for x in lines.values()), "percentiles": sum(x.percentile is not None for x in lines.values())})
        seen.update(t for t, _ in lines)
    print(dict(seen))
    assert not wrong, f"{len(wrong)} differences:\n" + "\n".join(wrong[:10])
    assert seen["asks with ranks"] >= 90, seen
    assert all(seen[k] for k in (*STATS, *standout.WHEN, *standout.VERSUS, *finder.TYPES, "weak", "ties", "percentiles")), seen


def test_a_rank_follows_the_value_as_printed():
    """247 / 20 is stored just under 12.35 and printed 12.3, so it ties with 12.3 and isn't ahead of it."""
    schedule = [{"game_id": f"2022_{w:02d}_BB_AA", "season": 2022, "week": w, "season_type": "REG", "home_team": "AA", "away_team": "BB",
                 "gameday": dt.date(2022, 9, 8) + dt.timedelta(weeks=w)} for w in range(1, 18)]
    rows = [{"player_id": f"00-{i:07d}", "player_name": f"Player {i}", "position": "WR", "season": 2022, "week": w, "season_type": "REG",
             "game_id": schedule[w - 1]["game_id"], "team": "AA", **dict.fromkeys(game_columns("offence"), 0), "targets": 20, "receptions": 20, "receiving_yards": y}
            for i, y in enumerate((247, 246, 240, 230, 220, 210)) for w in range(1, 18)]
    oracle = Oracle({"offence": rows}, schedule)
    load = loader({"offence": pd.DataFrame(rows)}, pd.DataFrame(schedule))
    lines, wrong = compare(Ask(player="00-0000000"), oracle, load)
    assert format(lines["offence", "yards_per_catch"].value, ".1f") == "12.3"
    assert not wrong, "\n".join(wrong)
