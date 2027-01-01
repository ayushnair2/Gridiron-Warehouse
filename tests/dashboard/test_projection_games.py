"""The projections page with expected games, and with a snapshot published before they existed."""

import sys
from pathlib import Path

import pandas as pd
import pytest

import test_app
from test_app import _errors, _pane, _words, run_app  # noqa: F401  (run_app is a fixture)

sys.path.insert(0, str(Path(test_app.APP).parent))


@pytest.fixture
def with_games(monkeypatch):
    real = test_app._warehouse

    def warehouse(games=(2.74, 1.5, 2.5, 0.26)):
        d = real()
        d["PLAYER_PROJECTIONS"] = d["PLAYER_PROJECTIONS"].assign(EXPECTED_GAMES=list(games))
        return d
    monkeypatch.setattr(test_app, "_warehouse", warehouse)
    return warehouse


def test_expected_games_sit_beside_the_projection_and_are_explained(run_app, with_games):  # noqa: F811
    at = run_app("views/projections.py")
    assert not _errors(at), _errors(at)
    lead, every = _pane(at, "Projected Yards"), _pane(at, "Every projection")
    assert "Josh Allen is expected to play 2.7 of the team's 3 remaining games" in lead
    assert "doesn't read injury news" in lead
    assert "Exp. games" in every and "14 3 2.7" in every  # games played, team games left, expected
    words = _words(at)
    assert "The 80% range allows for playing more or fewer" in words
    assert "misses no games" not in words


@pytest.mark.parametrize("nulls", [False, True])
def test_a_snapshot_without_expected_games_keeps_the_old_wording(run_app, with_games, monkeypatch, nulls):  # noqa: F811
    """The column is absent before proj-ridge-v3, and null if an older version is rolled back to."""
    def old():
        d = with_games()
        p = d["PLAYER_PROJECTIONS"]
        d["PLAYER_PROJECTIONS"] = p.assign(EXPECTED_GAMES=None) if nulls else p.drop(columns="EXPECTED_GAMES")
        return d
    monkeypatch.setattr(test_app, "_warehouse", old)
    at = run_app("views/projections.py")
    assert not _errors(at), _errors(at)
    assert "misses no games" in _words(at)
    assert "Exp. games" not in _words(at) and "is expected to play" not in _words(at)


def test_one_game_left_is_singular(run_app, with_games, monkeypatch):  # noqa: F811
    def last_week():
        d = with_games((0.9, 0.5, 0.9, 0.1))
        d["PLAYER_PROJECTIONS"]["TEAM_GAMES_REMAINING"] = 1
        return d
    monkeypatch.setattr(test_app, "_warehouse", last_week)
    words = _words(run_app("views/projections.py"))
    assert "expected to play 0.9 of the team's 1 remaining game, judged" in words


def _player(run_app):  # noqa: F811
    at = run_app("views/player.py", {"player": test_app.ALLEN, "season": "2026"})
    assert not _errors(at), _errors(at)
    return _words(at)


def test_the_player_page_says_missed_games_are_allowed_for(run_app, with_games):  # noqa: F811
    words = _player(run_app)
    assert "The player is expected to play 2.7 of the remaining games" in words
    assert "misses no games" not in words and "late in a season hold more often" not in words
    assert "top of the range" not in words  # 10, in a range of 8 to 12


def test_the_player_page_explains_a_projection_at_the_top_of_its_range(run_app, with_games, monkeypatch):  # noqa: F811
    def out_for_weeks():
        d = with_games()
        d["PLAYER_PROJECTIONS"]["PROJ_YARDS_TOTAL_HI"] = d["PLAYER_PROJECTIONS"]["PROJ_YARDS_TOTAL"]
        return d
    monkeypatch.setattr(test_app, "_warehouse", out_for_weeks)
    assert "also the top of the range for yards: playing little or no more is the likeliest outcome" in _player(run_app)


def _game_tables():
    snap = test_app.SNAP
    right = {"line": (0.664, 0.611, 0.211), "model": (0.625, 0.636, 0.222), "record": (0.603, 0.66, 0.234), "home": (0.55, 0.689, 0.248)}
    bt = pd.DataFrame([{**snap, "GAMES_IN": "all", "METHOD": m, "GAMES": 2751, "SEASONS": 10, "PICKED_RIGHT": r, "LOG_LOSS": ll,
                        "BRIER": b, "DIFF_LO": 0.01, "DIFF_HI": 0.03, "SEASONS_LOWER_LOG_LOSS": {"line": 1, "home": 9}.get(m, 0)}
                       for m, (r, ll, b) in right.items()])
    cal = pd.DataFrame([{**snap, "KIND": "favourite", "LOW": lo, "HIGH": hi, "GAMES": n, "MEAN_ESTIMATE": e, "WON_SHARE": w}
                        for lo, hi, n, e, w in [(0.5, 0.6, 1104, 0.549, 0.539), (0.8, 1.0, 236, 0.844, 0.801)]])
    return {"GAME_BACKTEST": bt, "GAME_CALIBRATION": cal}


def test_methods_shows_totals_and_games_as_tested(run_app, with_games, monkeypatch):  # noqa: F811
    def full():
        d = with_games() | _game_tables()
        d["PROJECTION_BACKTEST_TOTALS"] = d["PROJECTION_BACKTEST_TOTALS"].assign(COVERAGE_80_BEFORE=0.543)
        return d
    monkeypatch.setattr(test_app, "_warehouse", full)
    at = run_app("views/methods.py")
    assert not _errors(at), _errors(at)
    words, totals, games = _words(at), _pane(at, "Projections, season totals"), _pane(at, "Game estimates")
    assert "they allow for missed games" in totals and "54.3%" in totals and "misses no games" not in words
    assert "projection, award and game models" in words
    assert "2,751 past games" in games and "Model on this site 62.5% 0.636 0.222" in games
    assert "lower log loss in 1 of 10 seasons against the line, and in 9 against" in games
    assert "Home teams were given a little too much" in games
    assert "80% or more 236 84.4% 80.1%" in games and "50–60% 1,104 54.9% 53.9%" in games


def test_methods_without_the_new_tables_keeps_the_old_wording(run_app):  # noqa: F811
    at = run_app("views/methods.py")
    assert not _errors(at), _errors(at)
    assert "misses no games" in _words(at) and "If no games missed" not in _words(at) and "past games, ties" not in _words(at)


@pytest.mark.parametrize("new", [True, False])
def test_the_graphic_states_what_the_totals_assume(run_app, with_games, monkeypatch, new):  # noqa: F811
    if not new:
        monkeypatch.setattr(test_app, "_warehouse", lambda: {**(d := with_games()), "PLAYER_PROJECTIONS":
                                                             d["PLAYER_PROJECTIONS"].drop(columns="EXPECTED_GAMES")})
    run_app("views/projections.py")  # binds the modules to this test's warehouse
    from studio import model, sources
    note = sources.make(model.parse({"src": "projections", "pos": "QB"}), sys.modules["warehouse"]).content.notes[0]
    assert ("It allows for missed games." in note) is new and ("It assumes no missed games." in note) is not new
