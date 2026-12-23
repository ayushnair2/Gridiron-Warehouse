import numpy as np
import pandas as pd

from projections import config, features, load, run, train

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
    data = train.labeled(snaps, completed_seasons=[2019, 2020, 2021])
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
