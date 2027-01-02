"""Render every dashboard page with Streamlit's AppTest, against canned data.

The app imports `connect` from ingest/db.py. A fake `db` module is put in
sys.modules first, so these tests need no database and no secrets.
"""

import re
import sys
import types
from html import unescape
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fake_extras import RUSHER, extras

APP = str(Path(__file__).resolve().parents[2] / "dashboard" / "app.py")
PAGES = ["views/home.py", "views/search.py", "views/teams.py", "views/player.py", "views/compare.py",
         "views/explorer.py", "views/games.py", "views/qb.py", "views/awards.py", "views/projections.py",
         "views/methods.py", "views/finder.py", "views/records.py", "views/defenders.py", "views/kickers.py",
         "views/punters.py", "views/returners.py", "views/season.py", "views/matchup.py", "views/draft.py", "views/studio.py", "views/roster.py"]
TEAM_CODES = ["BUF", "KC", "NYG", "GB", "BAL", "LAC", "NYJ", "DAL"]
REPO = "https://github.com/ayushnair2/Gridiron-Warehouse"
EXECUTED: list[str] = []  # every SQL string the fake database received in the current test
DASHBOARD_MODULES = ["search", "warehouse", "components", "metrics", "theme", "charts", "teamstats",
                     "queries", "snapshot", "passingmap", "situations", "gamepage", "awardnotes", "finder", "finderui", "defence", "specialists",
                     "seasonhub", "rosters", "ai", "aicheck", "standout", "standoutui", "studio", "studio.model", "studio.sources", "studio.templates", "studio.draw"]
SNAP = {"SEASON": 2026, "AS_OF_WEEK": 15, "MODEL_VERSION": "test-v1",
        "RUN_TS": pd.Timestamp("2026-12-23 08:00")}
ZERO = {c: 0.0 for c in ["DROPBACKS", "COMPLETIONS", "PASSING_YARDS", "PASSING_TDS", "INTERCEPTIONS",
                         "SACKS", "CARRIES", "RUSHING_YARDS", "RUSHING_TDS", "TARGETS", "RECEPTIONS",
                         "RECEIVING_YARDS", "RECEIVING_TDS", "PASSING_EPA", "RUSHING_EPA", "RECEIVING_EPA"]}

# ids the tests address directly
ALLEN, ONE_GAME, TRADED, WILLIAMS_LAC, WILLIAMS_NYJ = "QB-ALLEN", "RB-ONE", "WR-TRADED", "WR-W1", "WR-W2"


def _season_row(pid, name, pos, season, team, games, team_games=14, teams=None, last=None,
                jersey=None, **stats):
    return {**ZERO, "PLAYER_ID": pid, "PLAYER_NAME": name, "POSITION": pos, "SEASON": season,
            "TEAM": team, "TEAMS": teams or team, "LAST_TEAM": last or team, "GAMES": games,
            "TEAM_GAMES": team_games, "JERSEY_NUMBER": jersey, **{k.upper(): v for k, v in stats.items()}}


def _season_totals() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = [
        _season_row(ALLEN, "Josh Allen", "QB", 2025, "BUF", 17, 17, jersey=17, dropbacks=600,
                    sacks=30, completions=380, passing_yards=4300, passing_tds=30, interceptions=10,
                    passing_epa=90.0, carries=100, rushing_yards=550, rushing_tds=12, rushing_epa=20.0),
        _season_row(ALLEN, "Josh Allen", "QB", 2026, "BUF", 14, jersey=17, dropbacks=480, sacks=20,
                    completions=300, passing_yards=3400, passing_tds=26, interceptions=8,
                    passing_epa=70.0, carries=80, rushing_yards=420, rushing_tds=9, rushing_epa=15.0),
        # one regular-season game: below every qualifier, rolling average of one point
        _season_row(ONE_GAME, "Solo Back", "RB", 2026, "NYG", 1, jersey=33, carries=9,
                    rushing_yards=41, rushing_tds=1, rushing_epa=1.5, targets=2, receptions=1,
                    receiving_yards=8, receiving_epa=0.2),
        # traded mid-season: more games for GB, finished in BAL
        _season_row(TRADED, "Sammy Moves", "WR", 2026, "GB", 12, teams="GB/BAL", last="BAL",
                    jersey=82, targets=70, receptions=45, receiving_yards=600, receiving_tds=4,
                    receiving_epa=12.0),
        # same name, same position: only team and id tell them apart
        _season_row(WILLIAMS_LAC, "Mike Williams", "WR", 2026, "LAC", 14, jersey=81, targets=90,
                    receptions=60, receiving_yards=910, receiving_tds=7, receiving_epa=25.0),
        # both qualify (1.875 receptions per team game), so the name can't be narrowed
        _season_row(WILLIAMS_NYJ, "Mike Williams", "WR", 2026, "NYJ", 14, jersey=18, targets=40,
                    receptions=30, receiving_yards=260, receiving_tds=1, receiving_epa=-3.0),
    ]
    for i in range(6):  # comparison groups
        rows.append(_season_row(f"QB{i}", f"Passer {i}", "QB", 2026, "KC", 14, dropbacks=450 + 10 * i,
                                sacks=25, completions=280 + i, passing_yards=3100 + 50 * i,
                                passing_tds=20 + i, interceptions=9 - i, passing_epa=rng.normal(40, 20)))
        rows.append(_season_row(f"WR{i}", f"Catcher {i}", "WR", 2026, "KC", 14, targets=80 + 5 * i,
                                receptions=50 + 3 * i, receiving_yards=700 + 40 * i,
                                receiving_tds=4 + i, receiving_epa=rng.normal(10, 8)))
        rows.append(_season_row(f"RB{i}", f"Runner {i}", "RB", 2026, "KC", 14, carries=150 + 10 * i,
                                rushing_yards=600 + 50 * i, rushing_tds=5 + i, rushing_epa=rng.normal(0, 5)))
    return pd.DataFrame(rows)


def _game_logs(totals: pd.DataFrame) -> dict[str, pd.DataFrame]:
    logs = {}
    for pid, rows in totals.groupby("PLAYER_ID"):
        out = []
        for _, r in rows.iterrows():
            teams = r["TEAMS"].split("/")
            for w in range(1, int(r["GAMES"]) + 1):
                team = teams[0] if w <= r["GAMES"] - 2 or len(teams) == 1 else teams[-1]
                out.append({**{k: r[k] / r["GAMES"] for k in ZERO if k not in ("PASSING_EPA", "RUSHING_EPA", "RECEIVING_EPA")},
                            "SEASON": r["SEASON"], "WEEK": w, "SEASON_TYPE": "REG",
                            "GAME_ID": f"{r['SEASON']}_{w:02d}", "TEAM": team, "OPPONENT": "DAL",
                            "VENUE": "@" if w % 2 else "vs",
                            "EPA": (r["PASSING_EPA"] + r["RUSHING_EPA"] + r["RECEIVING_EPA"]) / r["GAMES"]})
        logs[pid] = pd.DataFrame(out)
    return logs


def _team_games() -> pd.DataFrame:
    """Each pair of teams plays once a week (rotating pairs); one row per team per game."""
    rng = np.random.default_rng(1)
    rows = []
    for season, weeks in [(2025, 17), (2026, 14)]:
        for w in range(1, weeks + 1):
            order = TEAM_CODES[:1] + TEAM_CODES[1:][w % 7:] + TEAM_CODES[1:][:w % 7]
            for home, away in zip(order[::2], order[1::2]):
                gid = f"{season}_{w:02d}_{away}_{home}"
                for team, opp in [(home, away), (away, home)]:
                    rows.append({"TEAM": team, "GAME_ID": gid, "SEASON": season, "WEEK": w,
                                 "SEASON_TYPE": "REG", "OPPONENT": opp, "HOME_TEAM": home,
                                 "PLAYS": 60, "TOTAL_EPA": rng.normal(2, 6), "SUCCESS_RATE": 0.45,
                                 "PASS_EPA": 1.0, "RUSH_EPA": 1.0, "PASS_ATTEMPTS": 35,
                                 "RUSH_ATTEMPTS": 25, "COMPLETIONS": 22, "PASSING_YARDS": 230,
                                 "RUSHING_YARDS": 100, "FIRST_DOWNS": 20, "TOTAL_YARDS": 330, "TOUCHDOWNS": 3,
                                 "TURNOVERS": 1})
    return pd.DataFrame(rows)


def _player_games(totals: pd.DataFrame) -> pd.DataFrame:
    """Every player-game. The 2026 comparison passers have flat weeks, except that
    Passer 0 gets much better in the last four, which the risers table must catch."""
    g = pd.concat([log.assign(PLAYER_ID=pid) for pid, log in _game_logs(totals).items()], ignore_index=True)
    who = totals.drop_duplicates("PLAYER_ID").set_index("PLAYER_ID")
    g["PLAYER_NAME"], g["POSITION"] = g["PLAYER_ID"].map(who["PLAYER_NAME"]), g["PLAYER_ID"].map(who["POSITION"])
    flat = g["PLAYER_ID"].str.fullmatch(r"QB\d") & (g["SEASON"] == 2026)
    g.loc[flat, ["DROPBACKS", "CARRIES", "TARGETS"]] = [38, 0, 0]
    g.loc[flat, "EPA"] = 2.0 + 20.0 * ((g["PLAYER_ID"] == "QB0") & (g["WEEK"] > 10))
    return g


def _games(team_games: pd.DataFrame) -> pd.DataFrame:
    home = team_games[team_games["TEAM"] == team_games["HOME_TEAM"]]
    return pd.DataFrame({
        "GAME_ID": home["GAME_ID"], "SEASON": home["SEASON"], "WEEK": home["WEEK"], "SEASON_TYPE": "REG",
        "GAME_TYPE": "REG", "GAMEDAY": pd.Timestamp("2026-09-13"), "HOME_TEAM": home["TEAM"],
        "AWAY_TEAM": home["OPPONENT"], "HOME_SCORE": 24, "AWAY_SCORE": 20, "OVERTIME": False,
        "HAS_PLAYS": True}).reset_index(drop=True)


def _game_plays(games: pd.DataFrame) -> pd.DataFrame:
    """Forty plays a game drifting from even to a home win, with ten labelled swings."""
    rows = []
    for _, g in games.iterrows():
        for i in range(40):
            swing = 0.05 + 0.001 * i if i % 4 == 0 else 0.004
            after = 0.5 + 0.012 * (i + 1) if i < 39 else 1.0
            rows.append({"SEASON": g["SEASON"], "GAME_ID": g["GAME_ID"], "PLAY_NUMBER": i + 1, "QTR": i // 10 + 1,
                         "QUARTER_SECONDS_REMAINING": 900 - 90 * (i % 10), "ELAPSED_SECONDS": 90 * i,
                         "POSTEAM": g["HOME_TEAM"] if i % 2 else g["AWAY_TEAM"],
                         "HOME_WP": 0.5 + 0.012 * i, "HOME_WP_AFTER": after, "SWING": swing,
                         "HOME_SCORE_BEFORE": 24 * max(i - 1, 0) // 39, "AWAY_SCORE_BEFORE": 20 * max(i - 1, 0) // 39,
                         "HOME_SCORE": 24 * i // 39, "AWAY_SCORE": 20 * i // 39, "SWING_RANK": 0, "DESCRIPTION": None})
    p = pd.DataFrame(rows)
    p["SWING_RANK"] = p.groupby("GAME_ID")["SWING"].rank(ascending=False, method="first").astype(int)
    p.loc[p["SWING_RANK"] <= 10, "DESCRIPTION"] = "(8:21) (Shotgun) 17-J.Allen pass deep left to 14-S.Moves for 32 yards"
    return p


def _passing_zones(totals: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, t in totals[totals["POSITION"].isin(["QB", "WR"])].iterrows():
        role, n = ("passer", 24) if t["POSITION"] == "QB" else ("receiver", 6)
        for depth in ["behind", "short", "medium", "deep"]:
            for direction in ["left", "middle", "right"]:
                rows.append({"SEASON": t["SEASON"], "ROLE": role, "PLAYER_ID": t["PLAYER_ID"], "DEPTH": depth,
                             "DIRECTION": direction, "ATTEMPTS": n, "COMPLETIONS": n // 2, "YARDS": n * 7.0,
                             "TOUCHDOWNS": 1, "INTERCEPTIONS": 0, "EPA": n * 0.1})
        rows.append({**rows[-1], "DEPTH": "unknown", "DIRECTION": "unknown", "ATTEMPTS": 2, "COMPLETIONS": 0})
    z = pd.DataFrame(rows)
    keys = ["SEASON", "ROLE", "DEPTH", "DIRECTION"]
    league = z.groupby(keys, as_index=False).sum(numeric_only=True).assign(PLAYER_ID="LEAGUE")
    return pd.concat([z, league], ignore_index=True)


SPLIT_VALUES = {"down": ["1", "2", "3", "4"], "distance": ["short", "medium", "long"],
                "red_zone": ["inside 20", "outside 20"], "quarter": ["1", "2", "3", "4", "OT"],
                "score": ["within 8", "ahead by 9+", "behind by 9+"]}


def _splits(totals: pd.DataFrame) -> pd.DataFrame:
    who = [("player", {"QB": "passing", "RB": "rushing", "WR": "receiving"}[t["POSITION"]], t["PLAYER_ID"], t["SEASON"])
           for _, t in totals.iterrows()]
    who += [("team", role, code, y) for code in TEAM_CODES for role in ("offence", "defence") for y in (2025, 2026)]
    who += [(e, role, "LEAGUE", y) for y in (2025, 2026) for e, role in
            [("player", "passing"), ("player", "rushing"), ("player", "receiving"), ("team", "offence"), ("team", "defence")]]
    return pd.DataFrame([
        {"SEASON": y, "ENTITY": e, "ROLE": role, "ENTITY_ID": i, "SPLIT": sp, "VALUE": v, "PLAYS": 40, "EPA": 4.0,
         "SUCCESSES": 18, "YARDS": 230, "TOUCHDOWNS": 2, "FIRST_DOWNS": 12, "PASS_ATTEMPTS": 30,
         "COMPLETIONS": 20, "INTERCEPTIONS": 1, "SACKS": 2}
        for e, role, i, y in who for sp, vals in SPLIT_VALUES.items() for v in vals])


def _receiver_usage(totals: pd.DataFrame) -> pd.DataFrame:
    w = totals[totals["TARGETS"] > 0]
    return pd.DataFrame({
        "PLAYER_ID": w["PLAYER_ID"], "SEASON": w["SEASON"], "GAMES_WITH_TARGET": w["GAMES"], "TARGETS": w["TARGETS"],
        "RECEPTIONS": w["RECEPTIONS"], "RECEIVING_YARDS": w["RECEIVING_YARDS"], "AIR_YARDS": w["TARGETS"] * 9.0,
        "TEAM_TARGETS": 500.0, "TEAM_AIR_YARDS": 4200.0, "TARGET_SHARE": w["TARGETS"] / 500,
        "AIR_YARDS_SHARE": w["TARGETS"] * 9.0 / 4200, "DEPTH_OF_TARGET": 9.0}).reset_index(drop=True)


def _similar(totals: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (pos, _), g in totals.groupby(["POSITION", "SEASON"]):
        for _, a in g.iterrows():
            others = [b for _, b in g.iterrows() if b["PLAYER_ID"] != a["PLAYER_ID"]][:10]
            rows += [{"PLAYER_ID": a["PLAYER_ID"], "SEASON": a["SEASON"], "SIMILARITY_RANK": k + 1,
                      "SIMILAR_PLAYER_ID": b["PLAYER_ID"], "SIMILAR_SEASON": b["SEASON"],
                      "DISTANCE": 0.3 + 0.1 * k} for k, b in enumerate(others)]
    return pd.DataFrame(rows)


def _warehouse() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(0)
    teams = pd.DataFrame({"TEAM": ["A", "B"], "EPA_PER_PLAY": [0.1, -0.05],
                          "SUCCESS_RATE": [0.48, 0.42], "GAMES": [15, 15]})
    qbs = pd.DataFrame({"SEASON": [2026], "PLAYER_ID": [ALLEN], "PLAYER_NAME": ["J.Allen"], "TEAM": ["A"], "EPA_PER_DROPBACK": [0.2],
                        "CPOE": [3.0], "COMPLETION_PCT": [68.0], "ATTEMPTS": [450],
                        "DROPBACKS": [480], "GAMES": [15], "TEAM_GAMES": [15]})
    splits = pd.DataFrame({
        "TEAM": [f"T{i}" for i in range(40)], "SEASON": [2014 + i % 12 for i in range(40)],
        "EARLY_EPA": rng.normal(0, 0.1, 40), "LATE_EPA": rng.normal(0, 0.1, 40),
        "EARLY_GAMES": 9, "LATE_GAMES": 8,
    })
    proj = pd.DataFrame([{
        **SNAP, "PLAYER_ID": pid, "PLAYER_NAME": f"Player {i}", "POSITION_GROUP": grp,
        "POSITION": grp[:2], "TEAM": "A", "GAMES_TO_DATE": 14, "TOTAL_EPA": 50.0,
        "TOTAL_YARDS": 1200.0 + i, "TOTAL_TDS": 8.0, "EPA_PG": 3.5, "YARDS_PG": 85.0,
        "TDS_PG": 0.6, "TEAM_GAMES_REMAINING": 3,
        **{f"PROJ_{t}_{k}{s}": v for t in ["EPA", "YARDS", "TDS"] for k in ["PG", "TOTAL"]
           for s, v in [("", 10.0), ("_LO", 8.0), ("_HI", 12.0)]},
    } for i, (pid, grp) in enumerate([(ALLEN, "QB"), ("P1", "RB"), ("P2", "WRTE"), ("P3", "WRTE")])])
    awards = pd.DataFrame([{
        **SNAP, "AWARD": aw, "PLAYER_ID": f"P{i}", "PLAYER_NAME": f"Player {i}", "POSITION": "QB",
        "POSITION_GROUP": ["QB", "RB", "QB"][i], "TEAM": "A", "GAMES": 17, "EPA": 100.0 - i, "YARDS": 4000.0,
        "TDS": 30.0, "WIN_PCT": 0.7, "IS_ROOKIE": 0, "PROB": [0.6, 0.3, 0.1][i],
        "RACE_RANK": i + 1, "CONTRIB_EPA_Z": 1.2 - i, "CONTRIB_WIN_PCT": 0.4, "CONTRIB_IS_QB": 0.8,
    } for aw in ["MVP", "OPOY", "OROY"] for i in range(3)])
    bt = pd.DataFrame([{**SNAP, "POSITION_GROUP": g, "TARGET": t, "N": 100, "SEASONS": "2016-2025",
                        "MAE_PRED": 1.0, "MAE_PACE": 1.2, "MAE_SHRUNK": 1.05, "R2_PRED": 0.2,
                        "COVERAGE_80": 0.8} for g in ["QB", "RB", "WRTE"] for t in ["epa", "yards", "tds"]])
    totals_bt = pd.DataFrame([{**SNAP, "POSITION_GROUP": g, "TARGET": t, "COVERAGE_80": c, "N": 100,
                               "MAE_PRED": 50.0, "MAE_PACE": 60.0, "MAE_SHRUNK": 55.0,
                               "MISSED_GAMES_SHARE": 0.5}
                              for g, t, c in [("QB", "yards", 0.647), ("QB", "epa", 0.884), ("QB", "tds", 0.711), ("RB", "tds", 0.774)]])
    award_bt = pd.DataFrame([{**SNAP, "AWARD": aw, "SEASONS": 12, "TOP1_MODEL": 6, "TOP3_MODEL": 11,
                              "TOP1_EPA": 6, "TOP3_EPA": 9, "LOGLOSS_MODEL": 1.4,
                              "LOGLOSS_EPA": 1.5} for aw in ["MVP", "OPOY", "OROY"]])
    award_ip = pd.DataFrame([{**SNAP, "AWARD": aw, "WEEK": w, "SEASONS": 10, "TOP1_MODEL": 5,
                              "TOP3_MODEL": 8, "TOP1_EPA": 4, "TOP3_EPA": 7}
                             for aw in ["MVP", "OPOY", "OROY"] for w in [6, 9, 12, 15]])
    team_colors = pd.read_csv(Path(__file__).resolve().parents[2] / "dbt/gridiron/seeds/teams.csv")
    team_colors.columns = [c.upper() for c in team_colors.columns]
    totals = _season_totals()
    team_games = _team_games()
    games = _games(team_games)
    player_games = _player_games(totals)
    return {**extras(player_games), "team_games": team_games, "player_games": player_games, "games": games,
            "game_plays": _game_plays(games), "passing_zones": _passing_zones(totals),
            "splits": _splits(totals), "receiver_usage": _receiver_usage(totals),
            "similar_seasons": _similar(totals),
            "last_updated": pd.DataFrame({"TABLE_NAME": ["FCT_PLAYER_GAME"],
                                          "LAST_ALTERED": [pd.Timestamp("2026-12-23 08:54")]}),
            "teams": teams, "qbs": qbs, "team_halves": splits,
            "PLAYER_PROJECTIONS": proj, "AWARD_PROBABILITIES": awards,
            "PROJECTION_BACKTEST": bt, "PROJECTION_BACKTEST_TOTALS": totals_bt,
            "AWARD_BACKTEST": award_bt, "AWARD_IN_PROGRESS_BACKTEST": award_ip,
            # empty here: test_game_predictions.py publishes its own
            **{t: pd.DataFrame(columns=["GAME_ID", *SNAP]) for t in ("GAME_PREDICTIONS", "GAME_BACKTEST", "GAME_CALIBRATION")},
            "season_totals": totals, "team_colors": team_colors,
            "team_names": pd.DataFrame({"TEAM": ["LAC"], "FIRST_SEASON": [2025], "LAST_SEASON": [2025],
                                        "TEAM_NAME": ["San Diego Chargers"], "TEAM_NICK": ["Chargers"]})}


def _route(sql: str, params, data: dict, predictions_exist: bool,
           predictions_error: str | None = None) -> pd.DataFrame:
    if "PREDICTIONS." in sql and predictions_error:
        raise RuntimeError(predictions_error)
    if "PREDICTIONS." in sql:
        # check the longer names first: PROJECTION_BACKTEST is a prefix of _TOTALS
        for table in ["AWARD_IN_PROGRESS_BACKTEST", "AWARD_BACKTEST", "AWARD_PROBABILITIES",
                      "PROJECTION_BACKTEST_TOTALS", "PROJECTION_BACKTEST", "PLAYER_PROJECTIONS",
                      "GAME_PREDICTIONS", "GAME_BACKTEST", "GAME_CALIBRATION"]:
            if f"PREDICTIONS.{table}" in sql:
                if not predictions_exist:
                    raise RuntimeError(f"Object 'NFL_ANALYTICS.PREDICTIONS.{table}' does not exist")
                return data[table]
    marker = re.search(r"-- q:(\w+)", sql)
    if marker:
        name = marker.group(1)
        df = data[{"teams": "team_colors", "qb_seasons": "qbs", "team_splits": "team_halves"}.get(name, name)]
        season = re.search(r"where season = (\d+) order by [^)]*$", sql)  # one season of a large dataset
        return df[df["SEASON"] == int(season.group(1))].reset_index(drop=True) if season else df
    raise AssertionError(f"the fake warehouse has no route for this query:\n{sql}")


def _fake_db(predictions_exist: bool, predictions_error: str | None = None,
             empty: bool = False) -> types.ModuleType:
    data = _warehouse()
    if empty:  # a fresh warehouse: tables exist, no rows
        for name in ["season_totals", "team_games", "player_games", "qbs", "splits", "team_halves", "games",
                     "game_plays", "passing_zones", "receiver_usage", "similar_seasons", "all_player_games",
                     "defender_games", "kicker_games", "defender_seasons", "kicker_seasons", "team_seasons",
                     "punter_games", "returner_games", "punter_seasons", "returner_seasons",
                     "award_winners", "draft_picks", "upcoming_games", "injuries", "roster_players", "roster_seasons"]:
            data[name] = data[name].iloc[0:0]

    class Cursor:
        def execute(self, sql, params=None):
            EXECUTED.append(sql)
            self.result = _route(sql, params, data, predictions_exist, predictions_error)
            return self

        def fetch_pandas_all(self):
            return self.result.copy()

        def close(self):
            pass

    class Conn:
        def cursor(self):
            return Cursor()

        def is_closed(self):
            return False

        def close(self):
            pass

    mod = types.ModuleType("db")
    mod.connect = lambda read_only=False: Conn()
    return mod


def _no_db() -> types.ModuleType:
    """Stands in for ingest/db.py in snapshot mode: any attempt to connect fails the test."""
    mod = types.ModuleType("db")

    def connect(read_only=False):
        raise AssertionError("snapshot mode tried to open the warehouse")
    mod.connect = connect
    return mod


@pytest.fixture(scope="session")
def published(tmp_path_factory) -> Path:
    """The fake warehouse exported by the pipeline's own export code, as a release would hold it."""
    sys.path.insert(0, str(Path(APP).parents[1] / "snapshot"))
    import export
    out = tmp_path_factory.mktemp("release")
    export.export(_fake_db(predictions_exist=True).connect(), out)
    return out


@pytest.fixture
def run_app(monkeypatch, tmp_path):
    def _run(page: str | None = None, params: dict | None = None, predictions_exist: bool = True,
             predictions_error: str | None = None, empty: bool = False,
             snapshot_from: Path | None = None) -> AppTest:
        if snapshot_from is None:
            monkeypatch.delenv("GRIDIRON_DATA_SOURCE", raising=False)
            monkeypatch.setitem(sys.modules, "db", _fake_db(predictions_exist, predictions_error, empty))
        else:
            monkeypatch.setenv("GRIDIRON_DATA_SOURCE", "snapshot")
            monkeypatch.setenv("GRIDIRON_SNAPSHOT_URL", snapshot_from.as_uri())
            monkeypatch.setenv("GRIDIRON_SNAPSHOT_DIR", str(tmp_path / "cache"))
            monkeypatch.setitem(sys.modules, "db", _no_db())
        # pages import these modules once per process; evict them so each test's fake db
        # is the one bound, and nothing reaches a real warehouse
        for mod in DASHBOARD_MODULES:
            monkeypatch.delitem(sys.modules, mod, raising=False)
        st.cache_data.clear()  # query() results would otherwise leak between tests
        st.cache_resource.clear()  # and so would the shared connection
        EXECUTED.clear()
        at = AppTest.from_file(APP, default_timeout=60)
        for k, v in (params or {}).items():
            at.query_params[k] = v
        at.run()
        if page:
            at.switch_page(page).run()
        return at
    return _run


def _errors(at):
    return [e.value for e in at.exception]


def _html(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _words(at) -> str:
    """The text a visitor reads, notes and captions included: no tags, no hidden definitions."""
    text = " ".join([m.value for m in at.markdown if "<style>" not in m.value] + [c.value for c in at.caption])
    text = re.sub(r'<span class="gw-tip".*?</span>', "", text)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", text)).replace("**", "").split())


def _pane(at, title: str) -> str:
    """The visible text of one pane: no footer, no hidden definitions, no other pane."""
    parts = [""]
    for m in at.markdown:
        if "<style>" in m.value or "gw-foot" in m.value:
            continue
        if 'class="gw-section' in m.value:
            parts.append("")
        shown = re.sub(r'<span class="gw-tip".*?</span>', "", m.value)
        parts[-1] += " " + unescape(re.sub(r"<[^>]+>", " ", shown))
    found = [t for t in (" ".join(x.split()) for x in parts) if t.startswith(title)]
    assert len(found) == 1, (title, [x[:40] for x in parts])
    return found[0]


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(run_app, page):
    at = run_app(page, params={"player": ALLEN})
    assert not _errors(at), _errors(at)


def test_explorer_shades_against_the_qualified_group_and_states_it(run_app):
    at = run_app("views/explorer.py")
    assert [t.value for t in at.title] == ["Explorer"]
    html = _html(at)
    assert 'class="gw-table"' in html
    # the kicker states the comparison group and its qualifier above the data
    assert "qualified (14 attempts per team game)" in html


@pytest.mark.parametrize("key", ["ex_x_QB", "ex_y_QB"])
def test_explorer_plots_a_stat_against_itself(run_app, key):
    at = run_app("views/explorer.py")
    other = at.selectbox(key="ex_y_QB" if key == "ex_x_QB" else "ex_x_QB").value
    at.selectbox(key=key).set_value(other).run()
    assert not _errors(at), _errors(at)
    assert at.selectbox(key="ex_x_QB").value == at.selectbox(key="ex_y_QB").value
    assert "Josh Allen" in _pane(at, "Leaderboard")


def test_explorer_empty_result_shows_a_message(run_app):
    at = run_app("views/explorer.py")
    at.multiselect(key="ex_team").set_value(["ARI"]).run()  # no fake player is on ARI
    assert not _errors(at), _errors(at)
    assert any("No players match" in i.value for i in at.info)
    assert 'class="gw-table"' not in _html(at)


def test_explorer_team_filter_counts_a_traded_player_for_both_teams(run_app):
    for team in ["GB", "BAL"]:
        at = run_app("views/explorer.py")
        at.segmented_control(key="ex_group").set_value("WR").run()
        at.slider(key="ex_min_WR").set_value(0.0).run()
        at.multiselect(key="ex_team").set_value([team]).run()
        assert not _errors(at), _errors(at)
        assert ">Sammy Moves</a>" in _html(at)


def test_player_page_header_percentiles_projection_and_coverage(run_app):
    at = run_app("views/player.py", {"player": ALLEN, "season": "2026"})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "Josh Allen" in html and "Buffalo Bills" in html and ">17<" in html  # jersey badge
    assert "3,400" in html  # pass yards tile from the season totals
    captions = _words(at)
    assert "qualified QBs" in captions and "14 attempts per team game" in captions
    assert "misses no games" in captions
    # the measured coverage for this position, not a range over all of them
    assert "held 65% for yards, 71% for TDs, 88% for EPA for quarterbacks" in captions and "held 65%" in html
    assert at.query_params["player"] == [ALLEN]  # shareable URL keyed on player_id


def test_player_with_one_game(run_app):
    at = run_app("views/player.py", {"player": ONE_GAME})
    assert not _errors(at), _errors(at)
    assert "1 game" in _html(at) and "1 games" not in _html(at)
    captions = _words(at)
    assert "Below the qualifier" in captions
    career = _html(at).split("Career")[-1]
    assert career.count("<tr") == 2  # header + the one season


def test_traded_player_shows_both_teams_and_finishing_team(run_app):
    at = run_app("views/player.py", {"player": TRADED})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "Baltimore Ravens" in html  # header: where he finished
    assert "played for GB, then BAL" in html
    assert re.search(r'<td class="l[^"]*">GB/BAL</td>', _html(at))


def test_players_with_the_same_name_stay_separate(run_app):
    at = run_app("views/player.py", {"player": WILLIAMS_NYJ})
    # AppTest exposes the formatted labels the search box shows
    williams = [o for o in at.selectbox(key="player_search").options if o.startswith("Mike Williams")]
    assert len(williams) == 2 and len(set(williams)) == 2
    assert any("LAC" in w for w in williams) and any("NYJ" in w for w in williams)
    assert "New York Jets" in _html(at) and "260" in _html(at)
    at = run_app("views/player.py", {"player": WILLIAMS_LAC})
    assert "Los Angeles Chargers" in _html(at) and "910" in _html(at)


def test_unknown_player_id_warns_instead_of_failing(run_app):
    at = run_app("views/player.py", {"player": "00-9999999"})
    assert not _errors(at), _errors(at)
    assert any("No player with id 00-9999999" in w.value for w in at.warning)


def test_projection_and_award_filters_rerender(run_app):
    at = run_app("views/projections.py")
    at.segmented_control(key="proj_group").set_value("RB").run()
    assert not _errors(at), _errors(at)
    at = run_app("views/awards.py")
    at.segmented_control(key="award").set_value("OROY").run()
    assert not _errors(at), _errors(at)


def test_missing_prediction_tables_show_a_message_not_an_error(run_app):
    at = run_app("views/projections.py", predictions_exist=False)
    assert not _errors(at), _errors(at)
    assert any("No projections published yet" in i.value for i in at.info)
    at = run_app("views/awards.py", predictions_exist=False)
    assert any("No award probabilities published yet" in i.value for i in at.info)
    # the player page still works without predictions
    at = run_app("views/player.py", {"player": ALLEN}, predictions_exist=False)
    assert not _errors(at), _errors(at)


def test_other_prediction_errors_are_not_disguised_as_missing_data(run_app):
    at = run_app("views/projections.py",
                 predictions_error="Insufficient privileges to operate on schema 'PREDICTIONS'")
    assert at.exception, "a permissions error must surface, not read as 'no projections yet'"
    assert not any("No projections published yet" in i.value for i in at.info)


def test_projected_totals_state_the_no_missed_games_assumption_and_coverage(run_app):
    at = run_app("views/projections.py")
    captions = _words(at)
    assert "misses no games" in captions
    assert "contained the real season total 65%–88% of the time" in captions
    assert "some under the 80% they aim for and some over" in captions  # 88% is over it, so "only" would mislead


def test_projections_hide_small_samples_and_floor_touchdowns(run_app, monkeypatch):
    real = _warehouse
    def small():
        d = real()
        p = d["PLAYER_PROJECTIONS"]
        extra = p[p["PLAYER_ID"] == ALLEN].assign(PLAYER_ID="QB1", GAMES_TO_DATE=2, TOTAL_TDS=1.0, PROJ_TDS_TOTAL=3.0,
                                                  PROJ_TDS_TOTAL_LO=-2.0, PROJ_TDS_TOTAL_HI=6.0)
        d["PLAYER_PROJECTIONS"] = pd.concat([p, extra], ignore_index=True)
        return d
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", small)
    at = run_app("views/projections.py")
    every = _pane(at, "Every projection")
    assert "Josh Allen" in every and "Passer 1" not in every  # full names, and two games is under the floor
    assert "1 of 2 quarterbacks: those with 4 or more games" in every
    at.slider(key="proj_games").set_value(1).run()
    every = _pane(at, "Every projection")
    assert "Passer 1" in every and "1.0–6.0" in every and "-2.0 to 6.0" not in every
    assert "Touchdowns already scored can't be lost" in every
    assert 'href="methods"' in _html(at)


def test_mvp_race_warns_about_non_quarterback_estimates(run_app):
    at = run_app("views/awards.py")
    at.segmented_control(key="award").set_value("MVP").run()
    assert "quarterbacks and running backs only" in _words(at)
    assert "Lamar Jackson, 2023" in _words(at)


@pytest.mark.parametrize("page", PAGES)
def test_every_page_handles_an_empty_warehouse(run_app, page):
    at = run_app(page, empty=True, predictions_exist=False)
    assert not _errors(at), _errors(at)
    assert at.info, "an empty warehouse should explain itself, not render blank"


def test_home_shows_week_freshness_leaders_favourites_and_risers(run_app):
    at = run_app("views/home.py")
    assert not _errors(at), _errors(at)
    assert at.title[0].value == "NFL analytics since 1999"
    assert "the 2026 regular season through week 14" in _words(at)
    html = _html(at)
    assert len(re.findall(r"\d\d:\d\d UTC", html)) == 1 and "23 Dec 2026, 08:54 UTC" in _footer(at)
    assert "Passing yards" in html and "Josh Allen" in html
    assert "model estimates as of week 15" in _pane(at, "MVP race")
    for award in ("Offensive player", "Offensive rookie"):
        assert "Model est." in _pane(at, award) and "60.0%" in _pane(at, award)
    # the runner-up's bar is as long as its chance, not as long as its share of the leader's
    assert "width:30.0%" in html.split("Offensive rookie")[1].split("Team board")[0]
    assert "nflverse play-by-play → Snowflake, now DuckDB → dbt → this app" in _words(at)
    assert 'href="methods"' in html and f'href="{REPO}"' in html.split("gw-foot gw-bleed")[-1].split("</div>", 1)[1]
    # Passer 0 jumps in the last four weeks and must lead the risers
    assert re.search(r"For example: in weeks 1–10, Passer 0 was at percentile \d+ .* among the \d+ QBs", _pane(at, "Rising"))
    assert re.search(r"[+-]\d\.\d{3} → [+-]\d\.\d{3}", _pane(at, "Rising"))
    risers = html.split("Rising")[1]
    assert re.search(r'player\?player=[^"]+"[^>]*>([^<]+)</a>', risers).group(1) == "Passer 0"


def test_freshness_is_converted_to_utc(run_app, monkeypatch):
    # a database returns LAST_ALTERED in the session's time zone (Pacific here)
    pacific = pd.DataFrame({"TABLE_NAME": ["FCT_PLAYER_GAME"],
                            "LAST_ALTERED": [pd.Timestamp("2026-12-23 19:06", tz="America/Los_Angeles")]})
    real = _warehouse
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", lambda: {**real(), "last_updated": pacific})
    at = run_app("views/home.py")
    assert "Data updated 24 Dec 2026, 03:06 UTC" in _footer(at)


def test_home_lists_the_sack_and_interception_leaders(run_app):
    at = run_app("views/home.py")
    sacks, picks = _pane(at, "Sacks"), _pane(at, "Interceptions")
    assert "2026, top 5 # Player Team G Total 1 DT Player 4 NYG 14 17.5 2 Max Rusher BUF 14 14.0 2 DT Player 3" in sacks
    assert sacks.endswith("5 DT Player 1 NYG 14 7.0"), "five places and no more"
    assert picks.endswith("1 Lee Corner KC 14 2"), "nobody without an interception is listed"
    html = _html(at)
    assert f"defenders?player={RUSHER}&amp;season=2026" in html
    assert "src=defenders&amp;group=ALL&amp;season=2026&amp;by=sacks" in html


def test_home_says_how_many_more_are_level_with_the_last_place(run_app, monkeypatch):
    real = _warehouse

    def level():
        data = real()
        d = data["defender_seasons"]
        return {**data, "defender_seasons": d.assign(INTERCEPTIONS=(d["SEASON"] == 2026).astype(int))}
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", level)
    assert "2026, top 5 · 12 more on 1" in _pane(run_app("views/home.py"), "Interceptions")


def test_home_search_box_is_there(run_app):
    at = run_app("views/home.py")
    assert at.selectbox(key="home_player") is not None


def test_teams_overview_labels_defence_as_allowed(run_app):
    at = run_app("views/teams.py")
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "offensive EPA per play in the same games (EPA allowed), so lower is better" in _words(at)
    assert html.count('href="teams?team=') == len(TEAM_CODES)


def test_team_page_has_tiles_trend_and_top_players(run_app):
    at = run_app("views/teams.py", {"team": "KC", "season": "2026"})
    assert not _errors(at), _errors(at)
    assert at.title[0].value == "Kansas City Chiefs"
    html = _html(at)
    assert "Defence EPA / play allowed" in html and "of 8" in html
    assert "Passer 0" in html  # KC players listed under their main team
    # the note itself: the tile above is labelled "allowed" whether or not anything explains it
    notes = " ".join(m.value for m in at.markdown if 'class="gw-note"' in m.value)
    assert "offensive EPA per play in the same games (EPA allowed), so lower is better" in re.sub(
        r'<span class="gw-tip".*?</span>|<[^>]+>', "", unescape(notes))


def test_a_team_goes_by_its_name_of_the_season(run_app):
    assert run_app("views/teams.py", {"team": "LAC", "season": "2025"}).title[0].value == "San Diego Chargers"
    assert run_app("views/teams.py", {"team": "LAC", "season": "2026"}).title[0].value == "Los Angeles Chargers"


def test_unknown_team_warns_and_falls_back_to_the_overview(run_app):
    at = run_app("views/teams.py", {"team": "ZZZ"})
    assert not _errors(at), _errors(at)
    assert any("No team with that code" in w.value for w in at.warning)
    assert at.title[0].value == "Teams"


def test_compare_needs_two_players(run_app):
    at = run_app("views/compare.py", {"pos": "QB", "p": f"{ALLEN}:2026"})
    assert not _errors(at), _errors(at)
    assert any("Pick 2 to 4" in i.value for i in at.info)


def test_compare_side_by_side_from_a_shared_link(run_app):
    at = run_app("views/compare.py", {"pos": "QB", "p": f"{ALLEN}:2026,{ALLEN}:2025,QB1:2026"})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "Josh Allen 2026" in html and "Josh Allen 2025" in html and "Passer 1 2026" in html
    assert "<b>▸4,300</b>" in html  # best pass-yards cell in the row is bolded
    assert at.query_params["p"] == [f"{ALLEN}:2026,{ALLEN}:2025,QB1:2026"]


def test_compare_drops_players_from_another_position(run_app):
    at = run_app("views/compare.py", {"pos": "QB", "p": f"{ALLEN}:2026,{WILLIAMS_LAC}:2026,QB1:2026"})
    assert not _errors(at), _errors(at)
    assert any("left out" in w.value for w in at.warning)
    assert at.multiselect(key="cmp_sel_QB").value == [f"{ALLEN}:2026", "QB1:2026"]


def test_award_races_label_estimates_and_show_factors(run_app):
    at = run_app("views/awards.py")
    assert not _errors(at), _errors(at)
    html = _html(at)
    kicker = next(m.value for m in at.markdown if "gw-kicker" in m.value and "<style>" not in m.value)
    assert "percentages are model estimates" in kicker
    why = _pane(at, "Why")
    assert "Model est." in why
    # words, not signs on a label: the fake field's best and worst EPA, and a team that wins 70%
    assert "+ high EPA" in why and "Biggest drag" in why and "− low EPA" in why
    assert "nothing much" in why  # the first candidate has nothing pulling against it
    assert "Small sample" in _words(at)


def test_award_page_says_why_the_model_is_used_over_a_simple_rule(run_app):
    # the fake EPA ranking never wins a count, so the page must not claim that it does
    trust = _pane(run_app("views/awards.py"), "How far to trust it")
    assert "The model did at least as well on every count here" in trust and "1.40 against 1.50" in trust


def test_opoy_says_its_top_pick_is_right_less_often_than_the_older_model(run_app):
    at = run_app("views/awards.py")
    at.segmented_control(key="award").set_value("OPOY").run()
    assert "6 of 12 test seasons. An older version managed 7." in _words(at)
    assert "managed 7" in _words(run_app("views/methods.py"))
    assert "quarterbacks and running backs only" in _html(run_app("views/methods.py"))


def test_award_races_flag_a_snapshot_with_only_quarterbacks(run_app, monkeypatch):
    real = _warehouse
    def qbs_only():
        d = real()
        d["AWARD_PROBABILITIES"] = d["AWARD_PROBABILITIES"].assign(POSITION_GROUP="QB")
        return d
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", qbs_only)
    at = run_app("views/awards.py")
    assert any("considered only quarterbacks" in i.value for i in at.info)
    assert "running backs only" not in _words(at)
    methods = run_app("views/methods.py")  # old results never sit under the new rule
    assert "running backs only" not in _html(methods) and not "managed 7" in _words(methods)


def test_methods_credits_every_source_and_its_licence(run_app):
    words, html = _words(run_app("views/methods.py")), _html(run_app("views/methods.py"))
    pane = words.split("Where the data comes from")[1].split("Words with a dotted")[0]
    for source in ("Play-by-play", "defence and kicking", "Schedules", "Rosters", "Injury reports", "Snap counts",
                   "Coverage, pressures", "Draft picks"):
        assert source in pane
    assert "Pro Football Reference, via nflverse" in pane and "No share-alike data" in pane
    assert "creativecommons.org/licenses/by/4.0" in html.split("Where the data comes from")[1]


def test_methods_has_backtests_and_the_regression(run_app):
    at = run_app("views/methods.py")
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "Ridge MAE" in html and "Winner 1st" in html and "Slope" in html
    built = _pane(at, "How it's built")
    assert "DuckDB since" in built and "dbt tests each table" in built and "2025–2026" in built


def test_search_without_a_question_offers_examples(run_app):
    # the fake league starts in 2025, so examples from earlier seasons are left out
    at = run_app("views/search.py")
    assert not _errors(at), _errors(at)
    assert "search?q=Allen%20vs%20Mahomes%202025" in _html(at)


def test_search_answers_with_interpretation_headline_and_table(run_app):
    at = run_app("views/search.py", {"q": "most passing yards 2026"})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "Read as: Leaders · passing yards · 2026 regular season" in _words(at)
    assert "Josh Allen led the league in passing yards in 2026" in html
    assert 'class="gw-table"' in html


def test_search_lists_options_for_an_ambiguous_name(run_app):
    at = run_app("views/search.py", {"q": "mike williams 2026"})
    html = _html(at)
    assert "matches 2 players" in html
    assert f"player?player={WILLIAMS_LAC}" in html and f"player?player={WILLIAMS_NYJ}" in html


@pytest.mark.parametrize("q", ["<script>alert(1)</script>", "'; drop table fct_player_game; --",
                               "Robert'); DROP TABLE Students;--"])
def test_search_escapes_input_and_never_puts_it_in_sql(run_app, q):
    at = run_app("views/search.py", {"q": q})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert "<script>" not in html
    assert EXECUTED, "the page should have run its fixed queries"
    for sql in EXECUTED:
        assert "drop table" not in sql.lower() and "script" not in sql.lower()


def test_home_question_box_goes_to_search(run_app):
    at = run_app("views/home.py")
    at.text_input(key="home_q").input("best offense 2026").run()
    assert not _errors(at), _errors(at)
    assert at.title[0].value == "Search"


# --- snowflake and snapshot modes give the same pages ---------------------------------

def _elements(at) -> list[tuple[str, str]]:
    """Every rendered leaf element (text, tables, chart specs with their data), except
    the footer, whose data date is worded differently per source by design."""
    out = []

    def walk(node):
        kids = getattr(node, "children", None)
        if isinstance(kids, dict) and kids:
            for k in kids.values():
                walk(k)
        elif getattr(node, "proto", None) is not None:
            text = str(node.proto)
            if 'class=\\"gw-foot' not in text:  # the CSS mentions the class too; keep that
                # statsmodels stamps its summary with the wall clock
                text = re.sub(r"(Date|Time):\s+[^\\]*?(?=\s{2,}|\\n)", r"\1: <clock>", text)
                out.append((node.type, text))
    walk(at._tree)
    return out


def _footer(at) -> str:
    return next(m.value for m in at.markdown if 'class="gw-foot gw-bleed"' in m.value)


PAGE_CASES = [(p, {"player": ALLEN}) for p in PAGES] + [
    ("views/player.py", {"player": TRADED, "season": "2026"}),
    ("views/teams.py", {"team": "KC", "season": "2026"}),
    ("views/compare.py", {"p": f"{WILLIAMS_LAC}:2026,{WILLIAMS_NYJ}:2026", "pos": "WR"}),
    ("views/games.py", {"game": "2026_01_NYG_BUF"}),
]
SEARCH_QUESTIONS = [
    "most passing yards 2026", "top 5 rushing yards 2026", "fewest interceptions 2026",
    "most receiving tds 2026", "most catches 2026", "epa per dropback 2026", "yards per carry 2026",
    "epa per play 2026", "passing yards per game 2026", "rushing yards per game 2026",
    "yards per attempt per game 2026", "best offense 2026", "worst defense 2026", "best defence 2025",
    "best team 2026", "chiefs 2026", "bills 2025", "josh allen 2026", "josh allen by season",
    "josh allen passing yards 2025", "mike williams 2026", "sammy moves 2026",
    "sammy moves vs mike williams 2026", "josh allen vs sammy moves 2026", "solo back 2026",
    "patrik mahomes", "josh allen deep passing 2026", "josh allen third down 2026", "chiefs defense red zone 2026",
    "sammy moves target share 2026", "top target share 2026", "seasons like josh allen 2025", "best quarterback 2026", "who will win mvp", "bills vs chiefs 2026", "kicker stats 2026", "'; drop table fct_player_game; --",
]


@pytest.mark.parametrize("page, params", PAGE_CASES, ids=[f"{p}-{'-'.join(q.values())}" for p, q in PAGE_CASES])
def test_every_page_is_the_same_in_both_modes(run_app, published, page, params):
    live = run_app(page, params)
    snap = run_app(page, params, snapshot_from=published)
    assert not _errors(live) and not _errors(snap), (_errors(live), _errors(snap))
    assert not EXECUTED, "snapshot mode ran a query"
    assert _elements(live) == _elements(snap)


@pytest.mark.parametrize("q", SEARCH_QUESTIONS)
def test_search_answers_are_the_same_in_both_modes(run_app, published, q):
    live = run_app("views/search.py", {"q": q})
    snap = run_app("views/search.py", {"q": q}, snapshot_from=published)
    assert not _errors(live) and not _errors(snap), (_errors(live), _errors(snap))
    assert _elements(live) == _elements(snap)
    assert 'class="gw-answer"' in _html(snap) or snap.info or snap.warning  # it answered something


@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_the_footer(run_app, published, page):
    for at in (run_app(page, {"player": ALLEN}), run_app(page, {"player": ALLEN}, snapshot_from=published),
               run_app(page, empty=True, predictions_exist=False)):  # pages that stop early too
        footer = _footer(at)
        assert "nflverse" in footer and "CC BY 4.0" in footer and "model estimates" in footer
        assert "github.com/ayushnair2/Gridiron-Warehouse" in footer


def test_footer_shows_the_data_date_of_each_source(run_app, published):
    assert "Data updated 23 Dec 2026, 08:54 UTC" in _footer(run_app("views/home.py"))
    snap = _footer(run_app("views/home.py", snapshot_from=published))
    assert re.search(r"Data through week 14 of 2026, exported \d{1,2} [A-Z][a-z]{2} \d{4}, \d\d:\d\d UTC", snap)


def test_snapshot_unreachable_with_no_copy_says_so(run_app, tmp_path):
    at = run_app("views/home.py", snapshot_from=tmp_path / "no-such-release")
    assert not _errors(at), _errors(at)
    assert any("couldn't be downloaded" in e.value and "no earlier copy" in e.value for e in at.error)
    assert "No data loaded" in _footer(at)


def test_snapshot_unreachable_serves_the_last_good_copy(run_app, published, tmp_path):
    good = run_app("views/home.py", snapshot_from=published)  # fills this test's cache dir
    stale = run_app("views/home.py", snapshot_from=tmp_path / "no-such-release")
    assert not _errors(stale), _errors(stale)
    assert any("last good copy" in w.value for w in stale.warning)
    assert [e for e in _elements(stale) if "last good copy" not in e[1]] == _elements(good)
    assert _footer(stale) == _footer(good)  # the date of the copy being shown


@pytest.mark.parametrize("page, params", [("views/player.py", {"player": ALLEN}), ("views/games.py", {"game": "2026_01_NYG_BUF"}),
                                          ("views/teams.py", {"team": "KC"}), ("views/qb.py", {})])
def test_an_outage_explains_a_page_whose_data_was_never_loaded(run_app, published, tmp_path, page, params):
    run_app("views/awards.py", snapshot_from=published)  # the cache holds the startup files only
    at = run_app(page, params, snapshot_from=tmp_path / "no-such-release")
    assert not _errors(at), _errors(at)
    assert any("last good copy" in w.value for w in at.warning)
    if page in ("views/player.py", "views/games.py"):  # the others read only startup files, so they work
        assert any("couldn't be downloaded right now" in e.value for e in at.error)


def test_a_file_the_release_dropped_is_found_through_the_new_manifest(run_app, published, tmp_path):
    """The app's manifest is up to an hour old; the file it names may have been replaced."""
    import json
    import shutil
    rel = tmp_path / "rel"
    shutil.copytree(published, rel)
    run_app("views/awards.py", snapshot_from=rel)
    wh = sys.modules["warehouse"]
    m = json.loads((rel / "manifest.json").read_text())
    entry = m["files"]["splits/2026"]
    wh.snapshot_status().manifest["files"]["splits/2026"] = {**entry, "file": "splits.2026.gone.parquet", "sha256": "0"}
    assert len(wh.splits(2026)) == entry["rows"]


# --- the menu, the award factors, and codes of the time ---------------------------------

def _proto_ids(at, kind: str) -> list[str]:
    out = []

    def walk(node):
        block = getattr(node, "proto", None)
        if block is not None and hasattr(block, "WhichOneof") and kind in str(block):
            out.append(str(block))
        for k in (getattr(node, "children", None) or {}).values():
            walk(k)
    walk(at._tree)
    return out


def test_the_menu_is_a_new_popover_on_every_page(run_app):
    """Keyed by page, so the browser mounts it closed after a page is chosen from it."""
    menus = {tuple(p for p in _proto_ids(run_app(page), "popover") if "Menu" in p) for page in ("views/teams.py", "views/games.py")}
    assert len(menus) == 2 and all(len(m) == 1 for m in menus)
    assert "menu-teams" in str(menus) and "menu-games" in str(menus)


_real_warehouse = _warehouse


def _races():
    """Three OPOY candidates with the contributions of a real one: position is two switches in the model."""
    data = _real_warehouse()
    base = data["AWARD_PROBABILITIES"].drop(columns=["CONTRIB_EPA_Z", "CONTRIB_WIN_PCT", "CONTRIB_IS_QB"])
    base = base.assign(POSITION=["QB", "RB", "WR"] * 3, POSITION_GROUP=["QB", "RB", "WRTE"] * 3)
    data["AWARD_PROBABILITIES"] = base.assign(
        CONTRIB_YARDS_Z=[1.0, 7.9, 9.9] * 3, CONTRIB_WIN_PCT=0.5,
        CONTRIB_IS_QB=[3.27, -0.99, -0.99] * 3, CONTRIB_IS_RB=[-0.95, 2.65, -0.95] * 3)
    return data


def test_position_is_one_factor_that_never_pulls_both_ways(run_app, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", _races)
    at = run_app("views/awards.py", {"award": "OPOY"})
    assert not _errors(at) and at.segmented_control(key="award").value == "OPOY"
    pairs = re.findall(r"\+ (.+?) − (.+?)(?= \d| Player|$)", _pane(at, "Why").split("The average candidate")[0])
    # 3.27 - 0.95 is a quarterback's largest help; 2.65 - 0.99 is not a running back's, and is no drag
    assert [h for h, _ in pairs][0] == "plays quarterback" and pairs[1][1].startswith("nothing much")
    assert pairs[2][1].startswith("plays wide receiver")
    assert "not a " not in _pane(at, "Why")


def _kc_was_kcx():
    """Kansas City under another code in 2025, kept only by the game ids, as with the Rams' STL."""
    data = _real_warehouse()
    for name in ("team_games", "games", "game_plays", "player_games"):
        d = data[name]
        d["GAME_ID"] = [i.replace("KC", "KCX") if s == 2025 else i for i, s in zip(d["GAME_ID"], d["SEASON"])]
    t = data["season_totals"]
    old = t["PLAYER_ID"].isin([ALLEN]) & (t["SEASON"] == 2025)
    t.loc[old, ["TEAM", "TEAMS", "LAST_TEAM"]] = ["KC", "BUF/KC", "KC"]
    g = data["player_games"]
    g.loc[(g["PLAYER_ID"] == ALLEN) & (g["SEASON"] == 2025), "OPPONENT"] = "KC"
    return data


def test_a_past_season_prints_the_codes_of_its_time_and_links_with_todays(run_app, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", _kc_was_kcx)
    at = run_app("views/player.py", {"player": ALLEN, "season": "2025"})
    assert not _errors(at), _errors(at)
    assert ">BUF/KCX</td>" in _html(at) and "played for BUF, then KCX" in _words(at)
    assert "@KCX" in _pane(at, "Game log")
    assert 'href="teams?team=KC&amp;season=2025"' in _html(at)  # the header's team opens that season
    assert ">BUF</td>" in _html(at)  # 2026 in the career table keeps its own
    wh = sys.modules["warehouse"]
    assert (wh.team_then("BUF/KC", 2025), wh.team_then("BUF/KC", 2026)) == ("BUF/KCX", "BUF/KC")
    at = run_app("views/compare.py", {"pos": "QB", "p": f"{ALLEN}:2026,{ALLEN}:2025"})
    assert "Josh Allen · KCX 2025" in at.multiselect(key="cmp_sel_QB").options and "BUF/KCX" in _html(at)
    assert "BUF/KCX" in _html(run_app("views/search.py", {"q": "josh allen by season"}))
    team = run_app("views/teams.py", {"season": "2025"})
    assert "KCX" in str((team.get("vega_lite_chart") or team.get("arrow_vega_lite_chart"))[0].proto)


def test_top_players_need_a_minimum_of_plays_and_say_so(run_app):
    at = run_app("views/teams.py", {"team": "NYG", "season": "2026"})  # one back, with 11 plays in a season
    assert "at least 2 plays per team game" in _words(at) and "Solo Back" not in _html(at)


def test_the_attempts_a_passer_needs_survive_a_column_stored_in_8_bits(run_app, monkeypatch):
    real = _warehouse
    monkeypatch.setattr(sys.modules[__name__], "_warehouse", lambda: (d := real()) | {"qbs": d["qbs"].assign(TEAM_GAMES=lambda q: q["TEAM_GAMES"].astype("int8"))})
    at = run_app("views/qb.py")
    needed = 14 * int(real()["qbs"]["TEAM_GAMES"].max())
    assert needed > 127 and f"{needed} attempts" in _words(at)


def test_qb_efficiency_shows_the_bar_before_cpoe_on_a_phone(run_app):
    html = _html(run_app("views/qb.py"))
    heads = re.findall(r'<th class="([^"]*)">', html)
    assert "wide" not in heads[4].split() and "bar" in heads[4].split()  # rank, player, team, EPA, bar, CPOE
    assert "wide" in heads[5].split()


def test_search_award_answer_links_to_the_race(run_app):
    at = run_app("views/search.py", {"q": "opoy 2026"})
    assert 'href="awards?award=OPOY"' in _html(at) and "Read as: Award race" in _words(at)
    assert not re.search(r"\d%", _pane(at, "See more"))


def test_a_game_page_reads_its_own_plays_and_keeps_no_season_of_them(run_app, published):
    run_app("views/games.py", {"game": _game_plays(_games(_team_games()))["GAME_ID"].iloc[0]}, snapshot_from=published)
    import warehouse
    game = warehouse.games().iloc[0]
    read, real = [], warehouse.pd.read_parquet

    def spy(path, **kw):
        read.append((Path(path).name.split(".")[0], kw.get("filters")))
        return real(path, **kw)
    warehouse.pd.read_parquet = spy
    try:
        plays = warehouse.game_plays(int(game["season"]), game["game_id"])
        again = warehouse.game_plays(int(game["season"]), game["game_id"])
    finally:
        warehouse.pd.read_parquet = real
    assert read == [("game_plays", [("GAME_ID", "==", game["game_id"])])] * 2  # not cached, so nothing builds up
    assert len(plays) and set(plays["game_id"]) == {game["game_id"]} and plays.equals(again)
    assert warehouse.game_plays(int(game["season"]), "1999_01_NO_SUCH").empty


def test_freed_memory_is_handed_back_without_being_asked_too_often(monkeypatch, run_app):
    run_app("views/home.py")
    import warehouse
    calls = []
    pool = types.SimpleNamespace(release_unused=lambda: calls.append(1))
    monkeypatch.setattr(warehouse.pa, "default_memory_pool", lambda: pool)
    monkeypatch.setattr(warehouse, "_tidied", 0.0)
    warehouse.give_back_memory(every=10)
    warehouse.give_back_memory(every=10)
    assert len(calls) == 1
    warehouse.give_back_memory()
    assert len(calls) == 2
    # a page that loads files must not keep putting the ten-second collection off
    monkeypatch.setattr(warehouse, "_tidied", 0.0)
    collected = []
    monkeypatch.setattr(warehouse.gc, "collect", lambda: collected.append(1))
    warehouse.give_back_memory()
    assert not collected
    warehouse.give_back_memory(every=10)
    assert collected


def test_only_a_few_pages_run_at_once_and_a_stopped_page_gives_up_its_turn(run_app, monkeypatch):
    run_app("views/home.py")
    import warehouse
    free = warehouse.PAGES_AT_ONCE._value
    assert free == 3
    monkeypatch.setattr(warehouse, "games", lambda: warehouse.pd.DataFrame())  # Games stops early with a message
    run_app("views/games.py")
    assert warehouse.PAGES_AT_ONCE._value == free


def test_the_server_settings_the_load_test_depends_on():
    import tomllib
    c = tomllib.loads((Path(__file__).parents[2] / ".streamlit/config.toml").read_text())
    assert c["runner"]["postScriptGC"] is False and c["server"]["disconnectedSessionTTL"] == 30


def test_a_part_played_week_is_worded_the_same_everywhere(run_app, monkeypatch):
    # one of the latest week's games is still to come: no page may call that week finished
    real = extras

    def part_played(games):
        d = real(games)
        d["upcoming_games"] = d["upcoming_games"].assign(WEEK=[14, 15, 16])
        return d
    monkeypatch.setattr(sys.modules[__name__], "extras", part_played)
    says = "week 13 and part of week 14"
    for page, params in (("views/home.py", {}), ("views/matchup.py", {"game": "2026_15_KC_BUF"}),
                         ("views/search.py", {"q": "most passing yards 2026"})):
        at = run_app(page, params)
        assert not at.exception
        words = _words(at).split("Words with a dotted")[0]
        assert says in words, page
        assert "through week 14" not in words, page
    assert "week 13, and 4 of 5 games of week 14" in _words(run_app("views/season.py"))


def test_a_column_of_team_codes_reads_like_one_at_a_time(run_app, monkeypatch):
    run_app("views/home.py")
    import warehouse
    monkeypatch.setattr(warehouse, "codes_then", lambda: {("LAC", 2025): "SD"})
    codes, seasons = ["LAC", "KC/LAC", "LAC", "BUF"], [2025, 2025, 2026, 2025]
    assert warehouse.teams_then(codes, seasons) == ["SD", "KC/SD", "LAC", "BUF"]
    assert warehouse.teams_then(codes, seasons) == [warehouse.team_then(c, y) for c, y in zip(codes, seasons)]
