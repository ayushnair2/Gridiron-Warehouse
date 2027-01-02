"""The ranking engine against the second calculation in test_standout_oracle.py, on the published data. Read-only, run by hand:

GRIDIRON_DATA_SOURCE=snapshot GRIDIRON_SNAPSHOT_DIR=<folder with current.json> .venv/bin/python tests/dashboard/rank_check.py [seed]

The check reads the parquet files itself; only the engine goes through warehouse.py.
"""

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import pytest

from test_standout_oracle import FEWER, STATS, Oracle, compare, game_columns, loader, random_ask

import finder
import standout
import warehouse

FILES = {"offence": "all_player_games", "defence": "defender_games", "kicking": "kicker_games", "punting": "punter_games", "return": "returner_games"}
WINDOWS, PLAYERS, QUERIES = 60, 10, 500


def read(name, cols):
    entry = json.loads((warehouse.SNAPSHOT_DIR / "current.json").read_text())["files"][name]
    path = str(warehouse.SNAPSHOT_DIR / (entry if isinstance(entry, str) else entry["file"]))
    rows = duckdb.execute(f"select {', '.join(cols)} from read_parquet(?)", [path]).fetchall()
    return [dict(zip(cols, r)) for r in rows]


def own_tables():
    who = ["player_id", "player_name", "season", "week", "season_type", "game_id", "team"]
    out = {}
    for t, name in FILES.items():
        out[t] = read(name, who + ["position"] * (t in ("offence", "defence")) + game_columns(t))
    return out


def kinds_of_player(tables):
    """Who was traded in a season, who changed position, and who kicks, punts or returns."""
    out = defaultdict(set)
    for t, rows in tables.items():
        teams, spots = defaultdict(set), defaultdict(set)
        for r in rows:
            out[t].add(r["player_id"])
            out[f"{t} {r['season_type']}"].add(r["player_id"])
            teams[r["player_id"], r["season"]].add(r["team"])
            spots[r["player_id"]].add(r.get("position"))
        out["traded"] |= {p for (p, _), x in teams.items() if len(x) > 1}
        out["moved"] |= {p for p, x in spots.items() if len(x) > 1}
    return out


def halves(oracle):
    """Season leaderboards' rates that fall halfway between two printed values, where rounding can differ from printing."""
    for season in range(1999, oracle.latest + 1):
        a = standout.Ask(when="season", first=season, last=season, versus="all")
        for t in FILES:
            for s in (s for s in STATS[t].values() if s.is_rate):
                scale, volume = 10 ** int(s.fmt[1]), s.over[1] if s.over else "attempts"
                for p, x in oracle.added_up(t, a).items():
                    v = oracle.value(s, x["sum"])
                    if v is not None and x["sum"][volume] >= s.floor["season"] and abs(v * scale % 1 - 0.5) < 1e-6:
                        yield standout.replace(a, player=p, weak=s.better < 0), (t, s.key)


def main(seed):
    rng = random.Random(seed)
    tables, schedule = own_tables(), read("games", ["game_id", "season", "week", "season_type", "gameday", "home_team", "away_team"])
    oracle, kinds = Oracle(tables, schedule), kinds_of_player(tables)
    frames = {t: warehouse.all_games(t) for t in FILES}
    load = loader(frames, warehouse.games())
    days = defaultdict(list)
    for g in schedule:
        days[g["season"]].append(str(g["gameday"]))
    wrong, seen, queries = [], Counter(), []
    for i in range(WINDOWS):
        base = random_ask(rng, "", sorted(days), lambda y: rng.choice(days[y]))
        present = {t: sorted({r["player_id"] for r in oracle.rows(t, base)}) for t in FILES}
        for j in range(PLAYERS):
            pool = present[list(FILES)[j % 5]]
            special = [p for p in pool if p in kinds["traded" if j < 5 else "moved"]]
            if not pool:
                continue
            pid = rng.choice(special if special and i % 2 else pool)
            a = standout.replace(base, player=pid, versus=rng.choice(list(standout.VERSUS)), weak=rng.random() < 0.3)
            lines, bad = compare(a, oracle, load)
            wrong += bad
            seen["asks"] += 1
            if not lines:
                seen["asks with nothing ranked"] += 1
                continue
            for k in (f"window {a.when}", f"games {a.season_type}", f"against {a.versus}", *(["weak"] * a.weak), *(k for k in ("traded", "moved") if pid in kinds[k])):
                seen[f"asks: {k}"] += 1
            for (t, key), x in lines.items():
                seen.update(["lines", f"lines: {t}", *(["lines: tied"] * (x.tied > 1)), *(["lines: lower is better"] * (x.stat.better < 0)),
                             *(["lines: with a percentile"] * (x.percentile is not None))])
                q = standout.query(x, a, oracle.latest)
                if q:
                    queries.append((q, a, x))
    halfway = []
    for a, key in halves(oracle):
        _, bad = compare(a, oracle, load)
        seen["halfway values"] += 1
        halfway += [x for x in bad if str(key) in x]
    off, runs = [], {}
    for q, a, x in rng.sample(queries, min(QUERIES, len(queries))):
        if q not in runs:
            runs[q] = finder.run(q, frames[x.table]).rows.set_index("player_id")
        rows, kind = runs[q], "fewer" if (x.table, x.stat.key) in FEWER else "rate" if x.stat.is_rate else "total"
        seen.update(["finder", f"finder: {kind}", f"finder: {q.level}"])
        got = (int(rows.at[a.player, "rank"]), float(rows.at[a.player, x.stat.key])) if a.player in rows.index else None
        if got is None or got != (x.rank, pytest.approx(x.value, rel=1e-5, abs=1e-5)):
            off.append(f"{a} {x.table} {x.stat.key}: finder {got}, engine {(x.rank, x.value)} {q.url()}")
    for k, n in sorted(seen.items()):
        print(f"{k:32} {n:,}")
    for title, items in (("engine and check differ", wrong), ("they differ on a halfway value", halfway), ("Stat Finder differs", off)):
        print(f"\n{title}: {len(items)}", *items, sep="\n  ")
    return bool(wrong or halfway or off)


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 1))
