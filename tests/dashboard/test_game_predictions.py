"""The model's estimate on the Matchups page: the wording in seasonhub.py, and the page with and without the tables."""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from test_app import _errors, _html, _pane, _words, published, run_app  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import seasonhub as hub  # noqa: E402

MATCHUP, GAME = "views/matchup.py", "2026_15_KC_BUF"
PUSHES = {"offence": 0.5, "defence": 0.02, "points": 0.3, "home_field": 0.2, "rest": -0.1}


def _estimate(**kw):
    row = {"GAME_ID": GAME, "WEEK": 15, "AWAY_TEAM": "KC", "HOME_TEAM": "BUF", "EARLIER_UNPLAYED": 0,
           "HOME_WIN_PROB": 1 / (1 + np.exp(-sum(PUSHES.values()))), "SEASON": 2026, "AS_OF_WEEK": 14,
           "MODEL_VERSION": "game-logit-v1", "RUN_TS": pd.Timestamp("2026-12-15 12:00")}
    row |= {f"PUSH_{k.upper()}": v for k, v in PUSHES.items()}
    row |= {"DIFF_OFFENCE": 0.1, "DIFF_DEFENCE": 0.01, "DIFF_POINTS": 4.0, "DIFF_HOME_FIELD": 1.0, "DIFF_REST": -3.0}
    return row | kw


def _backtest(lo=0.01, hi=0.03):
    right = {"model": 0.62, "home": 0.55, "line": 0.66, "record": 0.6}
    return pd.DataFrame([{"GAMES_IN": g, "METHOD": m, "GAMES": n, "SEASONS": 10, "PICKED_RIGHT": r if g == "all" else 0.1,
                          "DIFF_LO": lo if m == "line" else np.nan, "DIFF_HI": hi if m == "line" else np.nan}
                         for g, n in (("all", 2700), ("playoffs", 120)) for m, r in right.items()])


CALIBRATION = pd.DataFrame([{"KIND": k, "LOW": lo, "HIGH": hi, "GAMES": n, "MEAN_ESTIMATE": 0.0, "WON_SHARE": w} for k, lo, hi, n, w in [
    ("home", 0.6, 0.8, 9, 0.01), ("favourite", 0.5, 0.6, 1000, 0.54), ("favourite", 0.6, 0.7, 800, 0.63),
    ("favourite", 0.7, 0.8, 500, 0.74), ("favourite", 0.8, 1.0, 100, 0.85)]])


def test_the_two_chances_add_up_and_are_never_certain():
    assert hub.percent(0.625) == (38, 62) and hub.percent(0.9999) == (1, 99) and hub.percent(0) == (99, 1)
    assert hub.estimate_words(0.62, "Chiefs", "Bills") == "Bills 62%" == hub.estimate_words(0.38, "Bills", "Chiefs")
    assert hub.estimate_words(0.502, "Chiefs", "Bills") == "even"
    html = hub.chance_html("<b>", "Bills", 0.3)
    assert "&lt;b&gt; <b>70%</b>" in html and re.findall(r"width:(\d+)%", html) == ["70", "30"]


def test_drivers_name_the_team_each_one_favours():
    d = hub.drivers(pd.Series(_estimate()), "Chiefs", "Bills")
    assert list(d["team"]) == ["Bills", "Bills", "Bills", "Chiefs"]  # the defence, under one point, is left out
    assert d["why"].iloc[-1] == "3 more days of rest" and d["why"].iloc[0].startswith("Better offence")
    whole, without = 1 / (1 + np.exp(-0.92)), 1 / (1 + np.exp(-0.42))
    assert d["worth"].iloc[0] == pytest.approx(100 * (whole - without))
    # a weight below zero would praise the worse offence: not said
    assert "offence" not in " ".join(hub.drivers(pd.Series(_estimate(DIFF_OFFENCE=-0.1)), "Chiefs", "Bills")["why"])
    level = pd.Series(_estimate(**{f"PUSH_{k.upper()}": 0.0 for k in PUSHES}))
    assert hub.drivers(level, "Chiefs", "Bills").empty


@pytest.mark.parametrize("p, says", [(0.55, "50–60% won 54% of the time (1,000 games)"), (0.35, "60–70% won 63%"),
                                     (0.7, "70–80% won 74%"), (0.93, "80% or more won 85%")])
def test_the_track_record_is_the_favoured_teams(p, says):
    assert says in hub.track_record(CALIBRATION, p)
    assert hub.track_record(pd.DataFrame(), p) == ""


@pytest.mark.parametrize("lo, hi, says", [(0.01, 0.03, "The betting line was better"), (-0.01, 0.03, "no clear difference"),
                                          (-0.03, -0.01, "This model was better")])
def test_the_line_is_better_only_when_the_interval_says_so(lo, hi, says):
    text = hub.against_the_line(_backtest(lo, hi))
    assert says in text and "2,700 games over 10 seasons" in text and "66.0% of winners, this model 62.0%" in text
    assert hub.against_the_line(pd.DataFrame()) == ""


@pytest.fixture
def with_estimates(published, tmp_path):  # noqa: F811
    """The fake release plus the three game tables."""
    def make(**kw):
        out = tmp_path / "release"
        shutil.copytree(published, out)
        m = json.loads((out / "manifest.json").read_text())
        for name, d in {"GAME_PREDICTIONS": pd.DataFrame([_estimate(**kw)]), "GAME_BACKTEST": _backtest(),
                        "GAME_CALIBRATION": CALIBRATION}.items():
            d.to_parquet(out / f"{name}.x.parquet", index=False)
            m["files"][name] = {"file": f"{name}.x.parquet", "rows": len(d),
                                "sha256": hashlib.sha256((out / f"{name}.x.parquet").read_bytes()).hexdigest()}
        (out / "manifest.json").write_text(json.dumps(m))
        return out
    return make


def test_a_preview_shows_the_estimate_with_its_limits(run_app, with_estimates):  # noqa: F811
    at = run_app(MATCHUP, params={"game": GAME}, snapshot_from=with_estimates())
    assert not _errors(at), _errors(at)
    pane = _pane(at, "Chance of winning")
    assert "model estimate · made 15 Dec 2026" in pane
    assert re.search(r"Chiefs <b>28%</b>.*Bills <b>72%</b>", _html(at))
    assert "The betting line was better" in pane and "70–80% won 74%" in pane and "not a basis for betting" in pane
    assert "Playing at home Bills" in pane and "still to be played" not in pane
    assert "doesn't predict" not in _words(at)


def test_an_estimate_made_early_says_so(run_app, with_estimates):  # noqa: F811
    at = run_app(MATCHUP, params={"game": GAME}, snapshot_from=with_estimates(EARLIER_UNPLAYED=1))
    assert "made with 1 earlier game still to be played" in _pane(at, "Chance of winning")


def test_the_week_list_shows_only_the_games_with_an_estimate(run_app, with_estimates):  # noqa: F811
    at = run_app(MATCHUP, snapshot_from=with_estimates())
    assert not _errors(at), _errors(at)
    words = _words(at)
    assert words.count("estimate: ") == 1 and "estimate: Bills 72%" in words
    assert "model estimate of that team's chance" in words


def test_without_the_tables_the_page_says_it_does_not_predict(run_app, published):  # noqa: F811
    at = run_app(MATCHUP, params={"game": GAME}, snapshot_from=published)
    assert not _errors(at), _errors(at)
    assert "doesn't predict who wins" in _words(at) and "Chance of winning" not in _html(at)
    at = run_app(MATCHUP, snapshot_from=published)
    assert not _errors(at) and "estimate: " not in _words(at)
