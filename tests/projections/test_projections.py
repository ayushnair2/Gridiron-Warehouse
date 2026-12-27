import sqlite3

import numpy as np
import pandas as pd
import pytest

from projections import awards, compare, config, features, load, run, train

# must match conftest.py's synthetic league
IN_PROGRESS, PLAYED_THROUGH = 2022, 4


def _snaps(league, current=None):
    return features.build_snapshots(league["player_games"], league["rosters"],
                                    league["schedules"],
                                    current_week=current or {IN_PROGRESS: PLAYED_THROUGH})


def test_keys_are_unique(league):
    snaps = _snaps(league)
    assert not snaps.duplicated(["player_id", "season", "week"]).any()


def test_features_ignore_games_after_the_snapshot_week(league):
    """Deleting every game after week k must not change the week-k features."""
    full = _snaps(league)
    games = league["player_games"]
    for (season, week), rows in full.groupby(["season", "week"]):
        truncated = games[(games.season < season) | ((games.season == season) & (games.week <= week))]
        again = features.build_snapshots(truncated, league["rosters"], league["schedules"],
                                         current_week={season: week})
        again = again[(again.season == season) & (again.week == week)]
        left = rows.set_index("player_id")[config.FEATURES].sort_index()
        right = again.set_index("player_id")[config.FEATURES].sort_index()
        pd.testing.assert_frame_equal(left, right, check_dtype=False)


def test_targets_come_only_from_later_weeks(league):
    snaps = _snaps(league)
    games = features.add_totals(league["player_games"])
    row = snaps[(snaps.player_id == "QB1") & (snaps.season == 2020) & (snaps.week == 3)].iloc[0]
    later = games[(games.player_id == "QB1") & (games.season == 2020) & (games.week > 3)]
    assert row["ros_games"] == len(later)
    assert np.isclose(row["ros_epa_pg"], later["epa"].mean())


def test_player_without_history_is_kept_with_missing_flag(league):
    snaps = _snaps(league)
    rookie = snaps[(snaps.player_id == "RB1") & (snaps.season == 2021)]
    assert not rookie.empty
    assert (rookie["has_prior"] == 0).all()
    assert (rookie[["prior_games", "prior_epa_pg", "prior_yards_pg", "prior_tds_pg"]] == 0).all().all()
    veteran = snaps[(snaps.player_id == "RB1") & (snaps.season == 2022)]
    assert (veteran["has_prior"] == 1).all()


def test_in_progress_season_snapshots_stop_at_last_played_week(league):
    snaps = _snaps(league)
    assert snaps[snaps.season == IN_PROGRESS]["week"].max() == PLAYED_THROUGH


def test_backtest_trains_only_on_earlier_seasons(league, monkeypatch):
    seen = []
    real = train.fit_predict

    def spy(train_df, test_df, target):
        seen.append((train_df["season"].max(), test_df["season"].min()))
        return real(train_df, test_df, target)

    monkeypatch.setattr(train, "fit_predict", spy)
    snaps = _snaps(league)
    train.backtest(snaps, test_seasons=[2021], completed_seasons=[2019, 2020, 2021])
    assert seen and all(max_train < test for max_train, test in seen)


def test_current_season_is_never_training_data(league):
    snaps = _snaps(league)
    data = train.finished(snaps, completed_seasons=[2019, 2020, 2021])
    assert IN_PROGRESS not in set(data["season"])


def test_season_state_ignores_partly_played_week(league):
    sched = league["schedules"].copy()
    # add a week-5 game that has been played alongside one that hasn't
    extra = sched[(sched.season == IN_PROGRESS) & (sched.week == 5)].copy()
    extra["home_score"], extra["game_id"] = 10.0, "extra"
    completed, season, week = run.season_state(pd.concat([sched, extra]))
    assert completed == [2019, 2020, 2021]
    assert (season, week) == (IN_PROGRESS, PLAYED_THROUGH)


def test_relocated_team_codes_are_mapped(tmp_path, monkeypatch, league):
    sched = league["schedules"].copy()
    sched.loc[sched.index[0], "home_team"] = "OAK"
    sched.to_parquet(tmp_path / "schedules.parquet")
    monkeypatch.setenv("PROJECTIONS_DATA_DIR", str(tmp_path))
    loaded = load.load("schedules")
    assert "OAK" not in set(loaded["home_team"])
    assert loaded.loc[0, "home_team"] == "LV"


def _training_seasons(monkeypatch):
    seen = []
    real = train.fit_predict
    monkeypatch.setattr(train, "fit_predict", lambda tr, te, target: seen.append(
        set(tr["season"])) or real(tr, te, target))
    return seen


def test_window_limits_the_backtest_to_the_most_recent_seasons(league, monkeypatch):
    seen = _training_seasons(monkeypatch)
    # treat the partly played 2022 as a test season so three seasons come before it
    args = (_snaps(league), [2022], [2019, 2020, 2021, 2022])
    train.backtest(*args, window=2)
    assert seen and set().union(*seen) == {2020, 2021}
    seen.clear()
    train.backtest(*args, window=None)
    assert set().union(*seen) == {2019, 2020, 2021}


def test_window_limits_the_live_fit(league, monkeypatch):
    seen = _training_seasons(monkeypatch)
    # RB1 debuted in 2021, so a two-season window leaves that position one season to tune on
    snaps = _snaps(league)
    snaps = snaps[snaps["group"] != "RB"]
    args = (snaps, [2019, 2020, 2021], IN_PROGRESS, PLAYED_THROUGH)
    train.fit_current(*args, window=2)
    assert seen and set().union(*seen) == {2020, 2021}
    seen.clear()
    train.fit_current(*args, window=None)
    assert set().union(*seen) == {2019, 2020, 2021}


def test_run_scores_only_seasons_from_the_first_test_season(league, monkeypatch):
    monkeypatch.setattr(config, "FIRST_TEST_SEASON", 2021)
    out = run.backtest(_snaps(league), [2019, 2020, 2021])
    assert set(out["backtest_preds"]["season"]) == {2021}


def test_window_rule_takes_the_lowest_score_and_gives_ties_to_the_longer_window():
    assert compare.pick_window({5: 0.990, 10: 0.995, None: 1.0}) == 5
    assert compare.pick_window({5: 0.9985, 10: 0.9984, None: 1.0}) is None
    assert compare.pick_window({5: 0.990, 10: 0.9915, None: 1.0}) == 10


def test_rookie_year_falls_back_to_the_players_table():
    """Runs the roster query on SQLite, without the QUALIFY clause it lacks (one position each here)."""
    db = sqlite3.connect(":memory:")
    pd.DataFrame([
        ("P1", 1999, "RB", "Fallback", None, None, None, 1),
        ("P2", 2003, "QB", "Roster wins", 2003, 2003, 0, 1),
        ("P3", 2000, "WR", "Unknown", None, None, None, 1),
    ], columns=["gsis_id", "season", "position", "full_name", "rookie_year", "entry_year", "years_exp", "week"],
    ).to_sql("STG_ROSTERS", db, index=False)
    pd.DataFrame({"gsis_id": ["P1", "P2"], "rookie_season": [1999, 2001]}).to_sql("STG_PLAYERS", db, index=False)
    sql = load.ROSTERS_SQL.replace("NFL_ANALYTICS.ANALYTICS.", "").split("qualify")[0]
    rosters = pd.read_sql(sql, db).set_index("player_id")
    assert rosters.loc[["P1", "P2"], "rookie_year"].tolist() == [1999, 2003]
    assert pd.isna(rosters.loc["P3", "rookie_year"])

    stats = pd.DataFrame({"player_id": ["P1", "P2", "P3"], "season": [1999, 2003, 2000], "team": "A"})
    records = pd.DataFrame({"season": [1999, 2003, 2000], "team": "A", "win_pct": 0.5})
    players = awards.attach_context(stats, rosters.reset_index(), records).set_index("player_id")
    assert players["is_rookie"].to_dict() == {"P1": 1, "P2": 1, "P3": 0}


def test_a_roster_cache_without_the_fallback_is_refused(tmp_path, league):
    rosters = league["rosters"]
    rosters["rookie_year"] = rosters["rookie_year"].astype(float).mask(rosters["season"] == 2019)
    rosters.to_parquet(tmp_path / "rosters.parquet")
    with pytest.raises(ValueError, match="2019"):
        load.load("rosters", str(tmp_path))


def test_versions_name_the_current_models():
    assert config.SNAPSHOT_VERSION == "proj-ridge-v3+award-logit-v4+award-defence-v1"
