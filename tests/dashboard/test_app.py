"""Render every dashboard tab with Streamlit's AppTest, against canned data.

The app imports `connect` from ingest/db.py. A fake `db` module is put in
sys.modules first, so these tests need no Snowflake and no secrets.
"""

import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[2] / "dashboard" / "app.py")
SNAP = {"SEASON": 2026, "AS_OF_WEEK": 15, "MODEL_VERSION": "test-v1",
        "RUN_TS": pd.Timestamp("2026-12-23 08:00")}


def _warehouse() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(0)
    seasons = pd.DataFrame({"SEASON": [2026, 2025, 2024]})
    teams = pd.DataFrame({"TEAM": ["A", "B"], "EPA_PER_PLAY": [0.1, -0.05],
                          "SUCCESS_RATE": [0.48, 0.42], "GAMES": [15, 15]})
    qbs = pd.DataFrame({"PLAYER_NAME": ["Q.One"], "TEAM": ["A"], "EPA_PER_DROPBACK": [0.2],
                        "CPOE": [3.0], "COMPLETION_PCT": [68.0], "ATTEMPTS": [450],
                        "DROPBACKS": [480], "GAMES": [15], "TEAM_GAMES": [15]})
    splits = pd.DataFrame({
        "TEAM": [f"T{i}" for i in range(40)], "SEASON": [2014 + i % 12 for i in range(40)],
        "EARLY_EPA": rng.normal(0, 0.1, 40), "LATE_EPA": rng.normal(0, 0.1, 40),
        "EARLY_GAMES": 9, "LATE_GAMES": 8,
    })
    proj = pd.DataFrame([{
        **SNAP, "PLAYER_ID": f"P{i}", "PLAYER_NAME": f"Player {i}", "POSITION_GROUP": grp,
        "POSITION": grp[:2], "TEAM": "A", "GAMES_TO_DATE": 14, "TOTAL_EPA": 50.0,
        "TOTAL_YARDS": 1200.0 + i, "TOTAL_TDS": 8.0, "EPA_PG": 3.5, "YARDS_PG": 85.0,
        "TDS_PG": 0.6, "TEAM_GAMES_REMAINING": 3,
        **{f"PROJ_{t}_{k}{s}": v for t in ["EPA", "YARDS", "TDS"] for k in ["PG", "TOTAL"]
           for s, v in [("", 10.0), ("_LO", 8.0), ("_HI", 12.0)]},
    } for i, grp in enumerate(["QB", "RB", "WRTE", "WRTE"])])
    awards = pd.DataFrame([{
        **SNAP, "AWARD": aw, "PLAYER_ID": f"P{i}", "PLAYER_NAME": f"Player {i}", "POSITION": "QB",
        "POSITION_GROUP": "QB", "TEAM": "A", "GAMES": 17, "EPA": 100.0 - i, "YARDS": 4000.0,
        "TDS": 30.0, "WIN_PCT": 0.7, "IS_ROOKIE": 0, "PROB": [0.6, 0.3, 0.1][i],
        "RACE_RANK": i + 1, "CONTRIB_EPA_Z": 1.2 - i, "CONTRIB_WIN_PCT": 0.4, "CONTRIB_IS_QB": 0.8,
    } for aw in ["MVP", "OPOY", "OROY"] for i in range(3)])
    bt = pd.DataFrame([{**SNAP, "POSITION_GROUP": g, "TARGET": t, "N": 100, "SEASONS": "2016-2025",
                        "MAE_PRED": 1.0, "MAE_PACE": 1.2, "MAE_SHRUNK": 1.05, "R2_PRED": 0.2,
                        "COVERAGE_80": 0.8} for g in ["QB", "RB", "WRTE"] for t in ["epa", "yards", "tds"]])
    totals_bt = pd.DataFrame([{**SNAP, "POSITION_GROUP": g, "TARGET": t, "COVERAGE_80": c}
                              for g, t, c in [("QB", "yards", 0.647), ("QB", "epa", 0.884), ("RB", "tds", 0.774)]])
    award_bt = pd.DataFrame([{**SNAP, "AWARD": aw, "SEASONS": 12, "TOP1_MODEL": 6, "TOP3_MODEL": 11,
                              "TOP1_EPA": 6, "TOP3_EPA": 9, "LOGLOSS_MODEL": 1.4,
                              "LOGLOSS_EPA": 1.5} for aw in ["MVP", "OPOY", "OROY"]])
    award_ip = pd.DataFrame([{**SNAP, "AWARD": aw, "WEEK": w, "SEASONS": 10, "TOP1_MODEL": 5,
                              "TOP3_MODEL": 8, "TOP1_EPA": 4, "TOP3_EPA": 7}
                             for aw in ["MVP", "OPOY", "OROY"] for w in [6, 9, 12, 15]])
    return {"seasons": seasons, "teams": teams, "qbs": qbs, "splits": splits,
            "PLAYER_PROJECTIONS": proj, "AWARD_PROBABILITIES": awards,
            "PROJECTION_BACKTEST": bt, "PROJECTION_BACKTEST_TOTALS": totals_bt,
            "AWARD_BACKTEST": award_bt,
            "AWARD_IN_PROGRESS_BACKTEST": award_ip}


def _route(sql: str, data: dict, predictions_exist: bool, predictions_error: str | None = None) -> pd.DataFrame:
    if "PREDICTIONS." in sql and predictions_error:
        raise RuntimeError(predictions_error)
    if "PREDICTIONS." in sql:
        # check the longer names first: PROJECTION_BACKTEST is a prefix of _TOTALS
        for table in ["AWARD_IN_PROGRESS_BACKTEST", "AWARD_BACKTEST", "AWARD_PROBABILITIES",
                      "PROJECTION_BACKTEST_TOTALS", "PROJECTION_BACKTEST", "PLAYER_PROJECTIONS"]:
            if f"PREDICTIONS.{table}" in sql:
                if not predictions_exist:
                    raise RuntimeError(f"Object 'NFL_ANALYTICS.PREDICTIONS.{table}' does not exist")
                return data[table]
    if "distinct season" in sql:
        return data["seasons"]
    if "early_epa" in sql:
        return data["splits"]
    if "primary_team" in sql:
        return data["qbs"]
    return data["teams"]


def _fake_db(predictions_exist: bool, predictions_error: str | None = None) -> types.ModuleType:
    data = _warehouse()

    class Cursor:
        def execute(self, sql, *args):
            self.result = _route(sql, data, predictions_exist, predictions_error)
            return self

        def fetch_pandas_all(self):
            return self.result.copy()

    class Conn:
        def cursor(self):
            return Cursor()

        def close(self):
            pass

    mod = types.ModuleType("db")
    mod.connect = lambda: Conn()
    return mod


@pytest.fixture
def run_app(monkeypatch):
    def _run(predictions_exist: bool = True, predictions_error: str | None = None) -> AppTest:
        monkeypatch.setitem(sys.modules, "db", _fake_db(predictions_exist, predictions_error))
        st.cache_data.clear()  # query() results would otherwise leak between tests
        at = AppTest.from_file(APP, default_timeout=60)
        at.run()
        return at
    return _run


def test_every_tab_renders(run_app):
    at = run_app()
    assert not at.exception, [e.value for e in at.exception]
    assert [t.label for t in at.tabs] == ["Team EPA Rankings", "QB Efficiency", "Early vs Late EPA",
                                          "Player Projections", "Award Races"]
    # team, QB, projections, projection backtest, award race
    assert len(at.dataframe) >= 5
    assert any("Small sample" in w.value for w in at.warning)


def test_projection_and_award_filters_rerender(run_app):
    at = run_app()
    at.selectbox(key="proj_group").set_value("RB").run()
    at.selectbox(key="award").set_value("OROY").run()
    assert not at.exception, [e.value for e in at.exception]


def test_missing_prediction_tables_show_a_message_not_an_error(run_app):
    at = run_app(predictions_exist=False)
    assert not at.exception, [e.value for e in at.exception]
    infos = [i.value for i in at.info]
    assert any("No projections published yet" in i for i in infos)
    assert any("No award probabilities published yet" in i for i in infos)
    # the warehouse tabs still work without predictions
    assert [t.label for t in at.tabs][:3] == ["Team EPA Rankings", "QB Efficiency", "Early vs Late EPA"]


def test_other_prediction_errors_are_not_disguised_as_missing_data(run_app):
    at = run_app(predictions_error="Insufficient privileges to operate on schema 'PREDICTIONS'")
    assert at.exception, "a permissions error must surface, not read as 'no projections yet'"
    assert not any("No projections published yet" in i.value for i in at.info)


def test_projected_totals_state_the_no_missed_games_assumption_and_coverage(run_app):
    at = run_app()
    captions = " ".join(c.value for c in at.caption)
    assert "misses no games" in captions
    assert "only 65%–88% of the time" in captions


def test_mvp_race_states_the_quarterback_only_assumption(run_app):
    at = run_app()
    at.selectbox(key="award").set_value("MVP").run()
    assert any("quarterbacks only" in i.value for i in at.info)
    assert any("Lamar Jackson, 2023" in c.value for c in at.caption)
