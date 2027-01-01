"""Games played and the season totals built on them (docs/model-spec-games-played-v1.md)."""

import numpy as np
import pandas as pd
import pytest

from projections import availability, awards, compare_games, config, features, run, train

WEEKS = 10
IN_PROGRESS, THROUGH = 2022, 6


@pytest.fixture(scope="module")
def league():
    """Two teams, ten weeks. Receivers W0-W11: a multiple of 4 is hurt after week 3 + season % 3 and
    never returns, W1 misses weeks 4 and 5, the rest play every game."""
    rng = np.random.default_rng(1)
    schedules = pd.DataFrame([{
        "game_id": f"{s}_{w}", "season": s, "week": w, "game_type": "REG", "home_team": "A", "away_team": "B",
        "home_score": 20.0 if s != IN_PROGRESS or w <= THROUGH else np.nan,
        "away_score": 17.0 if s != IN_PROGRESS or w <= THROUGH else np.nan}
        for s in range(2016, 2023) for w in range(1, WEEKS + 1)])
    zero = dict.fromkeys(["dropbacks", "sacks", "passing_yards", "passing_tds", "passing_epa", "carries",
                          "rushing_yards", "rushing_tds", "rushing_epa"], 0.0)
    games = []
    for s in range(2016, 2023):
        for i in range(12):
            for w in range(1, (THROUGH if s == IN_PROGRESS else WEEKS) + 1):
                if (i % 4 == 0 and w > 3 + s % 3) or (i == 1 and w in (4, 5)):
                    continue
                games.append({**zero, "player_id": f"W{i}", "player_name": f"W{i}", "season": s, "week": w,
                              "season_type": "REG", "team": "AB"[i % 2], "game_id": f"{s}_{w}", "targets": 8, "receptions": 5,
                              "receiving_yards": 50 + 3 * i + rng.normal(0, 15), "receiving_tds": float(rng.random() < 0.4),
                              "receiving_epa": rng.normal(2, 3)})
    rosters = pd.DataFrame([{"player_id": f"W{i}", "season": s, "position": "WR", "full_name": f"W{i}",
                             "rookie_year": 2015, "entry_year": None, "years_exp": None}
                            for s in range(2016, 2023) for i in range(12)])
    return {"player_games": pd.DataFrame(games), "rosters": rosters, "schedules": schedules}


@pytest.fixture(scope="module")
def built(league):
    return run.build(league)


@pytest.fixture(scope="module")
def preds(built):
    return train.backtest(built["snapshots"], [2020, 2021], built["completed"], never_played_again=True)


def _row(snaps, player, season, week):
    return snaps[(snaps.player_id == player) & (snaps.season == season) & (snaps.week == week)].iloc[0]


def test_missed_games_are_counted_from_the_team_s_schedule(built):
    snaps = built["snapshots"]
    missed = ["missed_1", "missed_2", "missed_3plus"]
    # 2018 % 3 = 2, so W0's last game is week 5
    assert _row(snaps, "W0", 2018, 5)[missed].tolist() == [0, 0, 0]
    assert _row(snaps, "W0", 2018, 6)[missed].tolist() == [1, 0, 0]
    assert _row(snaps, "W0", 2018, 7)[missed].tolist() == [0, 1, 0]
    assert _row(snaps, "W0", 2018, 9)[missed].tolist() == [0, 0, 1]
    assert _row(snaps, "W0", 2018, 8)["share_to_date"] == pytest.approx(5 / 8)
    assert _row(snaps, "W0", 2018, 8)["prior_share"] == pytest.approx(4 / 10)  # 2017: hurt after week 4
    assert _row(snaps, "W1", 2018, 4)[missed].tolist() == [1, 0, 0]
    assert _row(snaps, "W1", 2018, 5)[missed].tolist() == [0, 1, 0]
    assert _row(snaps, "W1", 2018, 6)[missed].tolist() == [0, 0, 0]
    assert _row(snaps, "W0", 2016, 5)[["prior_share", "has_prior"]].tolist() == [0, 0]


def test_a_bye_is_not_a_missed_game():
    snaps = pd.DataFrame({"season": [2020, 2020], "team": ["A", "A"], "week": [5, 6], "last_week": [4, 4],
                          "games_to_date": [4, 4], "team_games_remaining": [2, 1], "prior_games": [0, 0]})
    # the team plays weeks 1-4, is off in 5, and plays 6 and 7
    left = pd.DataFrame({"season": 2020, "team": "A", "week": range(8), "team_games_remaining": [6, 5, 4, 3, 2, 2, 1, 0]})
    out = features.availability(snaps, left)
    assert out["missed_1"].tolist() == [0, 1]
    assert out["share_to_date"].tolist() == [1.0, 0.8]


def test_games_and_totals_ignore_everything_after_the_snapshot(league, built):
    """Deleting every later game, and every later score, changes no feature and no projection."""
    week = 5
    games, sched = league["player_games"], league["schedules"].copy()
    later = (sched["season"] == IN_PROGRESS) & (sched["week"] > week)
    sched.loc[later, ["home_score", "away_score"]] = np.nan
    cut = run.build({**league, "schedules": sched,
                     "player_games": games[(games["season"] < IN_PROGRESS) | (games["week"] <= week)]})
    assert cut["week"] == week
    # the full league has week 6 too, when W1 returns
    now = train.fit_current(built["snapshots"], built["completed"], IN_PROGRESS, week)
    cols = list(dict.fromkeys([*config.FEATURES, *config.GAMES_FEATURES, *run.PROJECTION_COLS]))
    left, right = (d.sort_values("player_id")[cols].reset_index(drop=True) for d in (now, cut["current"]))
    pd.testing.assert_frame_equal(left, right, check_dtype=False)


def test_a_player_out_for_weeks_is_expected_to_play_less(built):
    now = built["current"].set_index("player_id")
    # 2022 % 3 = 0: W0, W4 and W8 were last seen in week 3, three games before the snapshot
    assert now.loc["W0", "missed_3plus"] == 1 and now.loc["W2", "missed_3plus"] == 0
    assert now.loc["W0", "expected_games"] < 1 < 3 < now.loc["W2", "expected_games"] <= 4
    assert now["expected_games"].between(0, now["team_games_remaining"]).all()


def test_a_projected_total_is_stats_so_far_plus_rate_times_expected_games(built):
    now = built["current"]
    for t in config.TARGETS:
        want = now[f"total_{t}"] + now[f"proj_{t}_pg"] * now["expected_games"]
        np.testing.assert_allclose(now[f"proj_{t}_total"], want)
        assert (now[f"proj_{t}_total_lo"] <= want + 1e-9).all() and (want <= now[f"proj_{t}_total_hi"] + 1e-9).all()


def test_the_backtest_scores_players_who_never_played_again_only_when_asked(built, preds):
    default = train.backtest(built["snapshots"], [2020, 2021], built["completed"])
    assert (default["ros_games"] >= 1).all() and (preds["ros_games"] == 0).any()
    # the extra rows change nothing about the rows that were always there
    pd.testing.assert_frame_equal(default, preds[preds["ros_games"] >= 1])
    totals = train.summarize_totals(preds, built["snapshots"])
    assert (totals["n"] == len(preds) / 3).all() and (totals["n_played_again"] == len(default) / 3).all()


def test_total_errors_match_a_count_by_hand():
    m = pd.DataFrame({"done": [100.0, 100.0], "team_games_remaining": [4, 4], "ros_games": [4, 0], "actual": [10.0, np.nan],
                      "pred": [10.0, 10.0], "lo": [5.0, 5.0], "hi": [15.0, 15.0], "pace": [20.0, 20.0], "shrunk": [10.0, 10.0],
                      "expected_games": [3.0, 1.0], "constant_share": [0.5, 0.5],
                      "total": [130.0, 110.0], "total_lo": [120.0, 100.0], "total_hi": [139.0, 130.0]})
    e = train._total_errors(m)  # the real totals are 140 and 100
    assert (e["mae_before"], e["bias_before"], e["coverage_80_before"], e["width_80_before"]) == (20, 20, 0.5, 40)
    assert (e["mae_pred"], e["bias"], e["coverage_80"], e["width_80"]) == (10, 0, 0.5, 24.5)
    assert (e["mae_constant_share"], e["mae_pace"], e["missed_games_share"]) == (20, 20, 0.5)


def test_the_range_replays_past_players_games_and_misses(monkeypatch):
    """Ten past players: five never played again, five played every game and missed the rate by -2 to 2."""
    monkeypatch.setattr(config, "MIN_DONORS", 1)
    past = pd.DataFrame({"team_games_remaining": 2, "ros_games": [0] * 5 + [2] * 5, "expected_share": 0.6})
    miss = pd.Series([-2.0, -1.0, 0.0, 1.0, 2.0], index=range(5, 10))
    now = pd.DataFrame({"team_games_remaining": [3], "expected_share": [0.6]})
    # possible additions: 0 five times, then 3 games x (10 + miss) = 24, 27, 30, 33, 36
    lo, hi = availability.replay(past, miss, now, np.array([10.0]))
    assert (lo[0], hi[0]) == (0, 30)  # eight of the ten sorted finishes; the next eight, 0 to 33, are wider
    lo, hi = availability.replay(past, miss, now, np.array([10.0]), compare_games.middle)
    values = [0] * 5 + [24, 27, 30, 33, 36]
    assert lo[0] == pytest.approx(np.quantile(values, 0.1)) and hi[0] == pytest.approx(np.quantile(values, 0.9))


def test_expected_share_of_training_rows_comes_from_other_seasons(built):
    data = train.finished(built["snapshots"], built["completed"])
    fitted = []

    def spy(rows, cols):
        fitted.append(set(rows["season"]))
        seasons = set(rows["season"])

        def predict(d):
            assert len(fitted) > 5 or not seasons & set(d["season"])
            return np.full(len(d), 0.5)
        return predict

    past, now = data[data["season"] < 2021], data[data["season"] == 2021]
    availability.expect_share(past, now, fit=spy)
    assert len(fitted) == 6 and fitted[-1] == set(past["season"])


def test_award_models_still_see_every_game_played(league, built, monkeypatch):
    """Their published backtests assume it, so games played must not reach them."""
    seen = {}
    monkeypatch.setattr(awards, "score", lambda models, players: seen.setdefault("players", players))
    monkeypatch.setattr(awards, "fit_full", lambda *_: {})
    monkeypatch.setattr(awards, "validate", lambda *_: (pd.DataFrame(), {}))
    monkeypatch.setattr(awards, "summarize", lambda *_: pd.DataFrame())
    monkeypatch.setattr(run.defence_awards, "races", lambda *_: {})  # uses no projections
    data = {**league, "award_winners": pd.DataFrame({"season": [2021], "award": ["OPOY"], "player_id": ["W2"]})}
    run.award_races(data, built, None)
    now, got = built["current"].set_index("player_id"), seen["players"].set_index("player_id")
    assert (now["expected_games"] < now["team_games_remaining"]).all()
    for t in config.TARGETS:
        want = now[f"total_{t}"] + now[f"proj_{t}_pg"] * now["team_games_remaining"]
        np.testing.assert_allclose(got[t].reindex(now.index), want)
    assert (got["games"].reindex(now.index) == now["games_to_date"] + now["team_games_remaining"]).all()


def test_award_backtest_gets_only_players_who_played_again(built, monkeypatch):
    monkeypatch.setattr(config, "FIRST_TEST_SEASON", 2020)
    out = run.backtest(built["snapshots"], built["completed"])
    assert (out["backtest_preds"]["ros_games"] >= 1).all()
    assert out["backtest_totals"]["n"].iloc[0] > out["backtest_summary"]["n"].iloc[0]


def test_published_projections_carry_expected_games(built):
    table = run.publishable(built, {})["PLAYER_PROJECTIONS"]
    assert table["expected_games"].notna().all()


def test_the_choice_rules_give_ties_to_the_simpler_model_and_the_narrower_range():
    def errors(**rmse):
        return pd.DataFrame([{"group": "QB", "model": m.replace("_", " "), "rmse": v} for m, v in rmse.items()])

    assert compare_games.pick_games(errors(every_game=2.0, table=1.603, logistic_small=1.6, logistic_role=1.599))[0] == "table"
    assert compare_games.pick_games(errors(every_game=2.0, table=1.7, logistic_small=1.6, logistic_role=1.5))[0] == "logistic role"

    def ranges(**cells):
        return pd.DataFrame([{"design": d, "coverage": c, "width_ratio": w} for d, (c, w) in cells.items()])

    assert compare_games.pick_range(ranges(a=(0.80, 1.2), b=(0.797, 1.1), c=(0.78, 0.9)))[0] == "b"


def test_the_choice_runs_end_to_end_on_the_synthetic_league(built, monkeypatch):
    monkeypatch.setattr(compare_games, "VALIDATION_SEASONS", [2021])
    monkeypatch.setattr(config, "POSITION_GROUPS", {"WRTE": {"WR"}})
    errors, pick, _ = compare_games.choose_games(built["snapshots"], built["completed"])
    rmse = errors.set_index("model")["rmse"]
    assert rmse[pick] < rmse["every game"]  # a third of the league is hurt every season
    table, design, _ = compare_games.choose_range(built["snapshots"], built["completed"], pick)
    assert design in compare_games.RANGES and table["coverage"].between(0, 1).all()
    assert set(table["design"]) == set(compare_games.RANGES)


def test_a_touchdown_range_starts_no_lower_than_the_touchdowns_scored(built, monkeypatch):
    monkeypatch.setattr(availability, "replay", lambda past, miss, now, rate: (np.full(len(now), -5.0), np.full(len(now), 50.0)))
    data = train.finished(built["snapshots"], built["completed"])
    past, now = availability.expect_share(data[data["season"] < 2021], data[data["season"] == 2021])
    tds, yards = (train.fit_predict(past, now, t) for t in ("tds", "yards"))
    assert (tds["pred"] > 0).all()
    np.testing.assert_allclose(tds["total_lo"], now["total_tds"])
    np.testing.assert_allclose(yards["total_lo"], now["total_yards"] - 5)  # yards can be lost
