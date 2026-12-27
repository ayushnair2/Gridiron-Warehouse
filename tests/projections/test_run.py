"""The weekly entry point: which snapshot each model's tables are published under."""

import sys

import pandas as pd

from projections import config, games, run


def test_game_estimates_keep_their_own_week_through_the_playoffs(monkeypatch, tmp_path):
    # the regular season is over and one playoff week is played: the player models are keyed to
    # week 0, and game estimates under that key would sort behind the ones made in week 18
    sched = pd.DataFrame({"season": 2025, "week": [18, 19, 20], "game_type": ["REG", "WC", "DIV"], "home_score": [20.0, 24.0, None]})
    empty = pd.DataFrame({"award": ["MVP"]})
    monkeypatch.setattr(run.load, "load_all", lambda: {"schedules": sched, "team_games": None})
    monkeypatch.setattr(run, "build", lambda data: {"snapshots": None, "completed": [2024, 2025], "season": None, "week": None})
    monkeypatch.setattr(run, "award_races", lambda *a: {"award_summary": empty})
    monkeypatch.setattr(run.load, "_connect", lambda: type("Conn", (), {"close": lambda self: None})())
    monkeypatch.setattr(games, "tables", lambda *a, **k: {"GAME_PREDICTIONS": empty})
    written = []
    monkeypatch.setattr(run.write, "write_all", lambda conn, tables, season, week, version:
                        written.append((sorted(tables), season, week, version)) or {t: 1 for t in tables})
    monkeypatch.setattr(sys, "argv", ["run", "--skip-backtest", "--write", "--out", str(tmp_path)])
    run.main()
    assert written == [(["AWARD_BACKTEST"], 2025, 0, config.SNAPSHOT_VERSION), (["GAME_PREDICTIONS"], 2025, 19, games.MODEL_VERSION)]
