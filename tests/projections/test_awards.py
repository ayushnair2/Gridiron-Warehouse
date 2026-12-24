import numpy as np
import pandas as pd
import pytest

from projections import awards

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


def test_mvp_field_is_quarterbacks_without_position_features(field):
    mvp = awards.candidates(field, "MVP")
    assert set(mvp["group"]) == {"QB"}
    assert not {"is_qb", "is_rb"} & set(awards.features_for("MVP"))
    # the other awards keep every position and the position features
    assert set(awards.candidates(field, "OPOY")["group"]) == {"QB", "RB", "WRTE"}
    assert {"is_qb", "is_rb"} <= set(awards.features_for("OPOY"))
