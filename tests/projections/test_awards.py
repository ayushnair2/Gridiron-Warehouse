import numpy as np
import pandas as pd
import pytest

from projections import awards, compare, config

SEASONS = [2019, 2020, 2021, 2022]


@pytest.fixture
def field():
    """Ten QBs, eight RBs and eight WRs a season, two of each a rookie."""
    rng = np.random.default_rng(1)
    rows = []
    for s in SEASONS:
        for grp, n, vol_col, vol in [("QB", 10, "dropbacks", 500), ("RB", 8, "touches", 300),
                                     ("WRTE", 8, "targets", 130)]:
            for i in range(n):
                rows.append({
                    "player_id": f"{grp}{i}", "season": s, "group": grp,
                    "player_name": f"{grp} {i}",
                    "position": {"QB": "QB", "RB": "RB", "WRTE": "WR"}[grp],
                    "epa": rng.normal(60, 40), "yards": rng.normal(2000, 600),
                    "tds": rng.normal(15, 6), "win_pct": rng.uniform(0.2, 0.9),
                    "dropbacks": vol if grp == "QB" else 0.0,
                    "touches": vol if grp == "RB" else 0.0,
                    "targets": vol if grp == "WRTE" else 0.0,
                    # rookies get a season-specific id so they're rookies only once
                    "is_rookie": int(i < 2),
                })
    df = pd.DataFrame(rows)
    df.loc[df.is_rookie == 1, "player_id"] = df["player_id"] + "_" + df["season"].astype(str)
    return df


@pytest.fixture
def winners(field):
    rows = []
    for s in SEASONS:
        f = field[field.season == s]
        rows.append({"season": s, "award": "MVP", "player_id": f[f.group == "QB"].sort_values("epa").iloc[-1].player_id})
        rows.append({"season": s, "award": "OPOY", "player_id": f.sort_values("yards").iloc[-1].player_id})
        rook = f[f.is_rookie == 1]
        rows.append({"season": s, "award": "OROY", "player_id": rook.sort_values("yards").iloc[-1].player_id})
    return pd.DataFrame(rows)


def test_probabilities_sum_to_one_within_each_race(field, winners):
    models = awards.fit_full(field, winners)
    scored = awards.score(models, field)
    totals = scored.groupby(["award", "season"])["prob"].sum()
    assert np.allclose(totals, 1.0)


def test_rookie_award_field_is_only_rookies(field):
    oroy = awards.candidates(field, "OROY")
    assert not oroy.empty
    assert (oroy["is_rookie"] == 1).all()


def test_leave_one_season_out_never_sees_the_scored_season(field, winners, monkeypatch):
    trained_on = []
    real_fit = awards.AwardModel.fit

    def spy(self, df):
        trained_on.append(set(df["season"]))
        return real_fit(self, df)

    monkeypatch.setattr(awards.AwardModel, "fit", spy)
    results, _ = awards.validate(field, winners)
    # the outer model for each (award, season) is the last fit before its row was scored
    assert len(results) == len(SEASONS) * len(awards.AWARDS)
    for seasons in trained_on:
        assert len(seasons) < len(SEASONS)  # every fit holds at least one season out


def test_candidate_order_is_deterministic(field):
    shuffled = field.sample(frac=1.0, random_state=3)
    a = awards.candidates(field, "MVP")
    b = awards.candidates(shuffled, "MVP")
    pd.testing.assert_frame_equal(a, b)


def test_team_records_count_ties_as_half():
    sched = pd.DataFrame([
        {"season": 2020, "week": 1, "game_type": "REG", "home_team": "A", "away_team": "B", "home_score": 10, "away_score": 7},
        {"season": 2020, "week": 2, "game_type": "REG", "home_team": "B", "away_team": "A", "home_score": 3, "away_score": 3},
        {"season": 2020, "week": 3, "game_type": "REG", "home_team": "A", "away_team": "B", "home_score": None, "away_score": None},
    ])
    rec = awards.team_records(sched).set_index("team")["win_pct"]
    assert rec["A"] == pytest.approx(0.75)
    assert rec["B"] == pytest.approx(0.25)


def test_main_team_tie_goes_to_the_team_finished_with_regardless_of_row_order():
    """A traded player with equal games for two teams belongs to his last team."""
    rows = [{"player_id": "P1", "player_name": "P", "season": 2020, "week": w, "season_type": "REG",
             "team": team, "game_id": f"g{w}", **{c: 0.0 for c in [
                 "dropbacks", "sacks", "passing_yards", "passing_tds", "passing_epa", "carries",
                 "rushing_yards", "rushing_tds", "rushing_epa", "targets", "receptions",
                 "receiving_yards", "receiving_tds", "receiving_epa"]}}
            for w, team in [(1, "A"), (2, "A"), (3, "B"), (4, "B")]]
    games = pd.DataFrame(rows)
    for seed in range(5):
        shuffled = games.sample(frac=1.0, random_state=seed)
        assert awards.season_stats(shuffled).loc[0, "team"] == "B"


def test_mvp_field_is_quarterbacks_and_backs_with_a_quarterback_indicator(field):
    mvp = awards.candidates(field, "MVP")
    assert set(mvp["group"]) == {"QB", "RB"}
    for award in ("OPOY", "OROY"):
        assert set(awards.candidates(field, award)["group"]) == {"QB", "RB", "WRTE"}
    # leaving receivers out changes nobody else's features
    everyone = awards.candidates(field, "MVP", compare.ALL).set_index(["season", "player_id"])
    pd.testing.assert_frame_equal(mvp.set_index(["season", "player_id"]), everyone.loc[pd.MultiIndex.from_frame(mvp[["season", "player_id"]])])
    assert awards.features_for("MVP") == ["epa_z", "yards_z", "tds_z", "win_pct", "is_qb", "is_rookie"]
    # the other awards are unchanged from v2
    assert set(awards.features_for("OPOY")) == set(compare.V2_FEATURES["OPOY"])
    assert awards.features_for("OROY") == compare.V2_FEATURES["OROY"]


def test_the_penalty_range_is_wider_than_the_one_earlier_models_searched():
    assert set(compare.OLD_GRID) < set(awards.C_GRID)
    assert min(awards.C_GRID) < min(compare.OLD_GRID) and max(awards.C_GRID) > max(compare.OLD_GRID)


def test_summary_counts_folds_at_the_edge_of_each_models_own_range(field, winners):
    r = awards.validate(field, winners, [2021, 2022])[0].assign(C=10.0)
    old, new = compare.summarize_awards("v3", r), compare.summarize_awards("v4", r)
    assert len(old) == 3 and (old["folds_at_edge"] == 2).all() and (new["folds_at_edge"] == 0).all()


def test_one_race_reports_the_season_behind_a_gain():
    d = pd.DataFrame({"award": "MVP", "season": [2014, 2015, 2016], "logloss_model_v2": [1.0, 1.0, 5.0],
                      "logloss_model_v3": [1.0, 1.0, 1.0], "logloss_model_v4": [1.1, 1.1, 2.0]})
    r = compare.one_race(d).set_index("against").loc["v2"]
    assert r["best_season"] == 2016 and r["its_gain"] == 3.0 and r["seasons_v4_better"] == 1
    assert np.isclose(r["total_gain"], 2.8) and r["mean_v4_without"] > r["mean_other_without"]


def test_shared_award_averages_the_log_loss_and_takes_the_better_rank():
    df = pd.DataFrame({"season": [2003] * 4 + [2004] * 2, "won": [0, 1, 1, 0, 1, 0]})
    prob = np.array([0.4, 0.3, 0.1, 0.2, 0.75, 0.25])
    loss = awards.winner_logloss(df, prob)
    assert loss[2003] == pytest.approx(-(np.log(0.3) + np.log(0.1)) / 2)
    assert loss[2004] == pytest.approx(-np.log(0.75))
    assert awards._rank_of_winner(df, prob).to_dict() == {2003: 2, 2004: 1}


def test_shared_award_labels_both_winners_and_sums_their_probability(field, winners):
    qbs = field[(field.season == 2020) & (field.group == "QB")]
    first = winners[(winners.season == 2020) & (winners.award == "MVP")]["player_id"].iloc[0]
    second = qbs[qbs.player_id != first]["player_id"].iloc[0]
    shared = pd.concat([winners, pd.DataFrame([{"season": 2020, "award": "MVP", "player_id": second}])])
    labeled = awards.label(awards.candidates(field, "MVP"), shared, "MVP")
    assert labeled.groupby("season")["won"].sum().to_dict() == {2019: 1, 2020: 2, 2021: 1, 2022: 1}

    results, models = awards.validate_field(labeled, "MVP", [2020])
    race = labeled[labeled.season == 2020]
    prob = pd.Series(models[("MVP", 2020)].predict(race), index=race["player_id"])
    row = results.iloc[0]  # still one row for the season
    assert len(results) == 1
    assert row["p_winner"] == pytest.approx(prob[[first, second]].sum())
    assert row["logloss_model"] == pytest.approx(-np.log(prob[[first, second]]).mean())
    assert row["rank_model"] == prob.rank(ascending=False)[[first, second]].min()


def test_scored_seasons_are_separate_from_training_seasons(field, winners, monkeypatch):
    """Seasons that aren't scored still train; a held-out season never does."""
    trained_on = []
    real_fit = awards.AwardModel.fit
    monkeypatch.setattr(awards.AwardModel, "fit",
                        lambda self, df: trained_on.append(set(df["season"])) or real_fit(self, df))
    results, models = awards.validate(field, winners, test_seasons=[2022])
    assert set(results["season"]) == {2022} and set(models) == {(a, 2022) for a in awards.AWARDS}
    assert all(2022 not in seasons for seasons in trained_on)
    assert {2019, 2020, 2021} in trained_on


def test_default_scored_seasons_start_at_the_configured_one(field, winners, monkeypatch):
    monkeypatch.setattr(config, "AWARD_FIRST_TEST_SEASON", 2021)
    results, _ = awards.validate(field, winners)
    assert set(results["season"]) == {2021, 2022}


def test_v2_comparison_keeps_the_published_field_and_seasons(field, winners, monkeypatch):
    monkeypatch.setattr(compare, "AWARD_TEST_SEASONS", [2020, 2021, 2022])
    trained_on = []
    real_fit = awards.AwardModel.fit

    def spy(self, df):
        trained_on.append((self.award, tuple(self.cols), set(df["season"]), set(df["group"])))
        return real_fit(self, df)

    monkeypatch.setattr(awards.AwardModel, "fit", spy)
    old = field[field["season"].isin(compare.AWARD_TEST_SEASONS)]
    results = compare.validate_frozen(old, winners, compare.V2_FIELDS, compare.V2_FEATURES)
    assert set(results["C"]) <= set(compare.OLD_GRID)
    assert set(results["season"]) == {2020, 2021, 2022}
    for award, cols, seasons, groups in trained_on:
        assert 2019 not in seasons  # v2 never saw anything before its test seasons
        assert list(cols) == compare.V2_FEATURES[award]
        assert groups == ({"QB"} if award == "MVP" else {"QB", "RB", "WRTE"})
