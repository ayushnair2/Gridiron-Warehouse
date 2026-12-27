"""The projections page with expected games, and with a snapshot published before they existed."""

import pytest

import test_app
from test_app import _errors, _pane, _words, run_app  # noqa: F401  (run_app is a fixture)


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
