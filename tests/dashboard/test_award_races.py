"""The defensive awards on Award Races, and the older snapshots that lack them."""

import sys

import pandas as pd
import pytest

import test_app
from test_app import SNAP, _errors, _html, _pane, _words, published, run_app  # noqa: F401

PAGE = "views/awards.py"
STATS = {"SACKS": 14.0, "INTERCEPTIONS": 1.2, "FORCED_FUMBLES": 3.6, "TACKLES": 61.0, "PASSES_DEFENDED": 6.1, "DEFENSIVE_TDS": 0.0}


@pytest.fixture
def with_defence(monkeypatch):
    """The fake warehouse after a run that publishes defenders: rows appended, the other side's columns null."""
    real = test_app._warehouse

    def build():
        d = real()
        races = pd.DataFrame([{
            **SNAP, **STATS, "SACKS": 14.0 - 6 * i, "AWARD": aw, "PLAYER_ID": f"D{i}", "PLAYER_NAME": ["Max <b>Rusher", "Cover Corner", "Mid Backer"][i],
            "POSITION": ["DE", "CB", "MLB"][i], "POSITION_GROUP": ["DL", "DB", "LB"][i], "TEAM": "BUF", "GAMES": 17, "WIN_PCT": 0.7,
            "IS_ROOKIE": 0, "PROB": [0.5, 0.3, 0.2][i], "RACE_RANK": i + 1, "CONTRIB_SACKS_Z": [2.0, 0.2, 0.1][i],
            "CONTRIB_WIN_PCT": 0.3, "CONTRIB_IS_DL": [0.2, -0.4, -0.4][i], "CONTRIB_IS_LB": [-0.1, -0.4, 0.9][i],
        } for aw in ("DPOY", "DROY") for i in range(3)])
        full = {**SNAP, "SEASONS": 12, "TOP1_MODEL": 2, "TOP3_MODEL": 4, "LOGLOSS_UNIFORM": 6.2}
        live = {**SNAP, "SEASONS": 10, "TOP1_MODEL": 2, "TOP3_MODEL": 6, "TOP1_SACKS": 2, "TOP3_SACKS": 5, "TOP1_STAT_SUM": 1, "TOP3_STAT_SUM": 1}
        beaten = {"TOP1_SACKS": 5, "TOP3_SACKS": 7, "TOP1_STAT_SUM": 3, "TOP3_STAT_SUM": 2, "LOGLOSS_MODEL": 3.0, "LOGLOSS_STAT_SUM": 2.7}
        ahead = {"TOP1_SACKS": 1, "TOP3_SACKS": 4, "TOP1_STAT_SUM": 2, "TOP3_STAT_SUM": 2, "LOGLOSS_MODEL": 3.5, "LOGLOSS_STAT_SUM": 4.1}
        add = {"AWARD_PROBABILITIES": races,
               "AWARD_BACKTEST": pd.DataFrame([{**full, **beaten, "AWARD": "DPOY"}, {**full, **ahead, "AWARD": "DROY"}]),
               "AWARD_IN_PROGRESS_BACKTEST": pd.DataFrame([{**live, "AWARD": aw, "WEEK": w} for aw in ("DPOY", "DROY") for w in (12, 15)])}
        return d | {name: pd.concat([d[name], rows], ignore_index=True) for name, rows in add.items()}
    monkeypatch.setattr(sys.modules["test_app"], "_warehouse", build)


def test_the_race_the_reasons_and_the_paced_stats(run_app, with_defence):
    at = run_app(PAGE, {"award": "DPOY"})
    assert not _errors(at) and at.segmented_control(key="award").value == "DPOY"
    race = _pane(at, "Defensive Player of the Year")
    assert "Rusher DE BUF 50.0%" in race and "none of those five winners was in its top 10" in race
    page = _words(at)  # the warning comes before the bars it is about
    assert page.index("Ranking by sacks picked more past winners than this model: 5 of 12 against 2.") < page.index("Rusher")
    intro = next(m.value for m in at.markdown if "Who is likely to win" in m.value)
    assert "keep up their pace so far" in intro and "as projected" not in intro
    why = _pane(at, "Why")
    assert "+ high sacks" in why and "+ plays linebacker" in why
    assert "− plays defensive back" in why  # its two switches add up to -0.8, one factor
    assert "Pace sacks" in why and "14.0" in why and "Proj. EPA" not in why
    html = _html(at)
    assert 'href="defenders?player=D0&amp;season=2026"' in html
    assert "<b>Rusher" not in html and "&lt;b&gt;Rusher" in html


def test_the_page_says_first_where_a_simple_ranking_does_better(run_app, with_defence):
    trust = _pane(run_app(PAGE, {"award": "DPOY"}), "How far to trust it")
    assert "2 of 12 most sacks: 5 of 12" in trust and "2 of 10 most sacks: 2 of 10" in trust
    assert ("A simple ranking does better here: ranking by sacks had the winner more often first on full seasons (5 of 12 against 2), "
            "in the top 3 on full seasons (7 of 12 against 4); adding up the six stats had the winner more often first on full "
            "seasons (3 of 12 against 2); adding up the six stats also gave the better percentages") in trust
    assert "(2.70 against 3.00, lower is better)" in trust and "beats guessing (3.00 against 6.20)" in trust
    # a count the model wins or ties is never listed as a loss
    assert "from week 15 (" not in trust
    ahead = _pane(run_app(PAGE, {"award": "DROY"}), "How far to trust it")
    assert "picked more past winners" not in _words(run_app(PAGE, {"award": "DROY"}))  # not beaten, so not said
    assert "does better here" not in ahead and "at least as well on every count" in ahead and "(3.50 against 4.10" in ahead


@pytest.mark.parametrize("award, winner", [("DPOY", "Patrick Surtain II, 2024"), ("DROY", "Sauce Gardner, 2022")])
def test_a_known_miss_is_shown(run_app, with_defence, award, winner):
    at = run_app(PAGE, {"award": award})
    assert winner in _pane(at, "Known miss") and "Pace is crude" in _pane(at, "Assumptions")


def test_offensive_awards_are_unchanged_beside_defenders(run_app, with_defence):
    at = run_app(PAGE)
    assert not _errors(at) and at.segmented_control(key="award").value == "MVP"
    assert "Proj. EPA" in _pane(at, "Why") and "EPA ranking: 6 of 12" in _pane(at, "How far to trust it")
    assert "as projected" in _words(at) and "picked more past winners" not in _words(at)
    at.segmented_control(key="award").set_value("DROY").run()  # the intro follows the control, not only the address
    assert "keep up their pace so far" in _words(at) and "as projected" not in _words(at)
    at.segmented_control(key="award").set_value("MVP").run()
    assert "Lamar Jackson" in _pane(at, "Known miss") and "cornerbacks" not in _words(at)
    assert "href=\"player?player=P0" in _html(at)


def test_a_snapshot_from_before_the_defensive_awards_says_so(run_app):
    at = run_app(PAGE, {"award": "DROY"})
    assert not _errors(at)
    assert any("published before the defensive awards were added" in i.value for i in at.info)


def test_an_unknown_award_in_the_address_shows_mvp(run_app, with_defence):
    at = run_app(PAGE, {"award": "<script>"})
    assert not _errors(at) and at.segmented_control(key="award").value == "MVP"


def test_methods_lists_the_defensive_awards_with_the_ranking_they_lose_to(run_app, with_defence):
    at = run_app("views/methods.py")
    assert not _errors(at)
    score = _pane(at, "How good are the models?")
    assert "Defensive player: top pick won 2 of 12 ranking by sacks alone: 5. Defensive rookie: 2 of 12, by sacks 1" in score
    full, live = _pane(at, "Awards, full season"), _pane(at, "Awards, during the season")
    assert "Defensive player 2 5 4 7 3.000 2.700 12" in full and "Defensive rookie 15 2 2 6 5 10" in live
    for pane in (full, live):  # every row is named and every count is filled in
        assert "– " not in pane.split("Each")[0] and "nan" not in pane


def test_methods_without_the_defensive_awards_is_as_before(run_app):
    at = run_app("views/methods.py")
    assert not _errors(at) and "Defensive player" not in _words(at) and "Sacks 1st" not in _words(at)
