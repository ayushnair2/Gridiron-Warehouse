import numpy as np
import pandas as pd
import pytest

from projections import awards, config, defence_awards as da

SEASONS, WEEKS = [2017, 2018, 2019, 2020], range(1, 11)
TEAMS = ["A", "B", "C", "D"]
POSITIONS = ["DE", "DT", "OLB", "MLB", "CB", "FS"]


@pytest.fixture
def data():
    """Four teams, ten weeks, a rookie and a veteran at six positions on each team."""
    rng = np.random.default_rng(2)
    games, sched, rosters, winners = [], [], [], []
    for season in SEASONS:
        for week in WEEKS:
            for home, away in [("A", "B"), ("C", "D")]:
                sched.append({"season": season, "week": week, "game_type": "REG", "home_team": home, "away_team": away,
                              "home_score": float(rng.integers(0, 40)), "away_score": float(rng.integers(0, 40))})
        for team in TEAMS:
            for pos in POSITIONS:
                for rookie in (0, 1):
                    pid = f"{team}{pos}{rookie}" + (str(season) if rookie else "")
                    rosters.append({"player_id": pid, "season": season, "position": pos, "full_name": pid,
                                    "rookie_year": float(season if rookie else 2010)})
                    strength = rng.uniform(0.5, 2)
                    for week in WEEKS:
                        games.append({"player_id": pid, "season": season, "week": week, "team": team, "has_stat": True,
                                      **{s: float(rng.poisson(strength)) for s in da.STATS}})
        for award, suffix in [("DPOY", "0"), ("DROY", f"1{season}")]:
            winners.append({"season": season, "award": award, "player_id": f"ADE{suffix}"})
    return {"defender_games": pd.DataFrame(games), "schedules": pd.DataFrame(sched),
            "rosters": pd.DataFrame(rosters), "award_winners": pd.DataFrame(winners)}


@pytest.fixture
def players(data):
    return pd.concat([da.season_lines(data, s) for s in SEASONS], ignore_index=True)


def test_a_race_in_progress_uses_nothing_after_its_week(data):
    """Delete every later game and blank every later score: the features don't move."""
    past = {**data, "defender_games": data["defender_games"].query("season < 2020 or season == 2020 and week <= 6"),
            "schedules": data["schedules"].copy()}
    later = (past["schedules"]["season"] == 2020) & (past["schedules"]["week"] > 6)
    past["schedules"].loc[later, ["home_score", "away_score"]] = np.nan
    for award in da.AWARDS:
        seen, cut = (da.candidates(da.season_lines(d, 2020, 6), award) for d in (data, past))
        assert len(seen) and set(da.FEATURES) <= set(seen)
        pd.testing.assert_frame_equal(seen, cut)


def test_a_season_total_is_the_total_so_far_plus_pace_for_the_games_left(data):
    g = data["defender_games"]
    mine = (g["player_id"] == "ADE0") & (g["season"] == 2020)
    data["defender_games"] = g = g[~(mine & (g["week"] == 2))].copy()  # missed week 2
    g.loc[mine, "sacks"] = 0.5
    row = da.season_lines(data, 2020, 6).set_index("player_id").loc["ADE0"]
    # 2.5 sacks in 5 games, 4 games left at half a sack each
    assert (row["sacks_so_far"], row["sacks"], row["games"], row["team_games"]) == (2.5, 4.5, 9, 6)
    done = da.season_lines(data, 2020).set_index("player_id").loc["ADE0"]
    assert (done["sacks_so_far"], done["sacks"], done["games"]) == (4.5, 4.5, 9)


def test_a_traded_player_has_the_main_teams_record_and_the_new_teams_games_left(data):
    g = data["defender_games"]
    data["defender_games"] = g.assign(team=g["team"].mask((g["player_id"] == "ADE0") & (g["season"] == 2020) & (g["week"] > 4), "C"))
    s = data["schedules"]
    data["schedules"] = s[~((s["season"] == 2020) & (s["week"] == 10) & (s["home_team"] == "C"))]
    row = da.season_lines(data, 2020, 6).set_index("player_id").loc["ADE0"]
    assert row["team"] == "A" and row["games"] == 6 + 3  # C has a game fewer left than A


def test_the_field_is_defenders_who_recorded_a_stat_in_most_games(data):
    g = data["defender_games"]
    g.loc[(g["player_id"] == "BCB0") & (g["season"] == 2020) & (g["week"] > 5), "has_stat"] = False
    g.loc[(g["player_id"] == "BFS0") & (g["season"] == 2020) & (g["week"] > 6), "has_stat"] = False
    r = data["rosters"]
    r.loc[(r["player_id"] == "CDE0") & (r["season"] == 2020), "position"] = "TE"
    p = da.season_lines(data, 2020)
    field = da.candidates(p, "DPOY")
    assert "BCB0" not in set(field["player_id"]) and "BFS0" in set(field["player_id"])  # 5 and 6 games of 10
    assert "CDE0" not in set(p["player_id"])
    rookies = da.candidates(p, "DROY")
    assert len(rookies) == 24 and rookies["player_id"].str.endswith("12020").all()


def test_stats_are_standardised_within_season_and_group(players):
    field = da.candidates(players, "DPOY")
    for _, race in field.groupby(["season", "group"]):
        assert np.allclose(race[[f"{s}_z" for s in da.STATS]].mean(), 0)
        assert race["sacks_z"].std() == pytest.approx(1)
    assert set(map(tuple, field[["group", "is_dl", "is_lb"]].drop_duplicates().to_numpy())) == {("DL", 1, 0), ("LB", 0, 1), ("DB", 0, 0)}
    # a stat nobody in the group recorded says nothing, rather than dividing by zero
    assert (da.candidates(players.assign(defensive_tds=0.0), "DPOY")["defensive_tds_z"] == 0).all()


def test_the_scored_season_never_trains_its_model(data, players, monkeypatch):
    trained_on, real_fit = [], awards.AwardModel.fit
    monkeypatch.setattr(awards.AwardModel, "fit", lambda self, df: trained_on.append(set(df["season"])) or real_fit(self, df))
    results, models = da.validate(players, data["award_winners"], [2020])
    assert set(models) == {("DPOY", 2020), ("DROY", 2020)} and len(results) == 2
    assert trained_on and all(2020 not in seasons for seasons in trained_on)
    assert {2017, 2018, 2019} in trained_on


def test_ranks_match_a_hand_count_and_a_missing_winner_is_a_miss(data, players):
    results, models = da.validate(players, data["award_winners"], [2020])
    race = da.candidates(players[players["season"] == 2020], "DPOY").set_index("player_id")
    row = results[results["award"] == "DPOY"].iloc[0]
    assert row["rank_sacks"] == 1 + (race["sacks"] > race.loc["ADE0", "sacks"]).sum()
    assert row["rank_stat_sum"] == 1 + (race["stat_sum"] > race.loc["ADE0", "stat_sum"]).sum()
    assert row["logloss_uniform"] == pytest.approx(np.log(48))
    prob = models[("DPOY", 2020)].predict(race.reset_index())
    assert prob.sum() == pytest.approx(1)
    assert row["logloss_model"] == pytest.approx(-np.log(prob[race.index.get_loc("ADE0")]))

    missed = results.assign(winner_in_field=[False, True], rank_model=[np.nan, 1.0], rank_sacks=[np.nan, 3.0], rank_stat_sum=[np.nan, 4.0])
    s = da.summarize(missed).set_index("award")
    assert s.loc["DPOY", ["seasons", "winner_in_field", "top3_model", "top3_sacks"]].tolist() == [1, 0, 0, 0]
    assert s.loc["DROY", ["top1_model", "top1_sacks", "top3_sacks", "top3_stat_sum"]].tolist() == [1, 0, 1, 0]


def test_the_tables_cover_past_and_current_races(data, monkeypatch):
    monkeypatch.setattr(config, "AWARD_FIRST_TEST_SEASON", 2018)
    monkeypatch.setattr(da, "BACKTEST_WEEKS", (6, 9))
    data["award_winners"] = data["award_winners"][data["award_winners"]["season"] < 2020]
    out = da.races(data, [2017, 2018, 2019], 2020, 6)
    assert out["award_summary"]["seasons"].tolist() == [2, 2]
    assert out["award_in_progress_summary"][["award", "week"]].to_numpy().tolist() == [["DPOY", 6], ["DPOY", 9], ["DROY", 6], ["DROY", 9]]
    now = out["award_current"]
    assert now.groupby("award")["prob"].sum().round(9).to_dict() == {"DPOY": 1.0, "DROY": 1.0}
    assert set(now["season"]) == {2020} and {f"contrib_{f}" for f in da.FEATURES} <= set(now)


def test_the_in_progress_backtest_reads_nothing_after_its_week(data, players, monkeypatch):
    """The whole backtest, on full data and on data that ends at week k, gives the same rows."""
    _, models = da.validate(players, data["award_winners"], [2019, 2020])
    for week in (6, 9):
        monkeypatch.setattr(da, "BACKTEST_WEEKS", (week,))
        sched, games = data["schedules"], data["defender_games"]
        cut = {**data, "defender_games": games[games["week"] <= week],
               "schedules": sched.assign(**{c: sched[c].where(sched["week"] <= week) for c in ("home_score", "away_score")})}
        full = da.in_progress_backtest(data, data["award_winners"], models)
        assert len(full) == 4 and full["logloss_model"].notna().all()
        pd.testing.assert_frame_equal(full, da.in_progress_backtest(cut, data["award_winners"], models))


def test_each_past_race_is_scored_by_its_own_seasons_model(data):
    class Stub:
        def __init__(self, award, season):
            self.key, self.calls = (award, season), 0

        def predict(self, race):
            assert (race["award"].unique().tolist(), race["season"].unique().tolist()) == ([self.key[0]], [self.key[1]])
            self.calls += 1
            return np.full(len(race), 1 / len(race))

    models = {(a, s): Stub(a, s) for a in da.AWARDS for s in SEASONS}
    rows = da.in_progress_backtest(data, data["award_winners"], models)
    assert len(rows) == 2 * len(SEASONS) * len(da.BACKTEST_WEEKS)
    assert all(m.calls == len(da.BACKTEST_WEEKS) for m in models.values())


def test_no_model_scores_a_season_it_trained_on(data, players, monkeypatch):
    fit, predict, scored = awards.AwardModel.fit, awards.AwardModel.predict, []

    def spy_fit(self, df):
        self.trained_on = set(df["season"])
        return fit(self, df)

    def spy_predict(self, df):
        scored.append((self.trained_on, set(df["season"])))
        return predict(self, df)
    monkeypatch.setattr(awards.AwardModel, "fit", spy_fit)
    monkeypatch.setattr(awards.AwardModel, "predict", spy_predict)
    _, models = da.validate(players, data["award_winners"], [2020])
    before = len(scored)
    da.in_progress_backtest(data, data["award_winners"], models)
    assert before and len(scored) == before + 2 * len(da.BACKTEST_WEEKS)
    assert all(not trained & seasons for trained, seasons in scored)
