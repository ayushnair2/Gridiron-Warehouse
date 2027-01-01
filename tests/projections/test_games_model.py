"""The game model on a small synthetic league: no Snowflake, no cache."""

import numpy as np
import pandas as pd
import pytest

from projections import games

TEAMS = ["A", "B", "C", "D", "E", "F"]
SKILL = dict(zip(TEAMS, [7, 4, 1, -1, -4, -7]))
LIVE, WEEKS = 2005, 10
SMALL = [(4, 0.5), (16, 0.5)]


def _pairs(week):
    """Round robin: everyone meets everyone once in five weeks, sides swapped in the next five."""
    ring = TEAMS[1:]
    turn = (week - 1) % 5
    ring = [TEAMS[0], *ring[turn:], *ring[:turn]]
    pairs = [(ring[i], ring[5 - i]) for i in range(3)]
    return pairs if week <= 5 else [(b, a) for a, b in pairs]


@pytest.fixture(scope="module")
def raw():
    rng = np.random.default_rng(1)
    sched, plays = [], []
    for season in range(2000, LIVE + 1):
        for week in range(1, WEEKS + 2):
            final = week == WEEKS + 1
            for home, away in ([("A", "B")] if final else _pairs(week)):
                gid = f"{season}_{week:02d}_{away}_{home}"
                gone = season < LIVE or week <= 4 or (week == 5 and home == _pairs(5)[0][0])
                hs = 21 + (SKILL[home] - SKILL[away]) / 2 + (0 if final else 1.5) + rng.normal(0, 6)
                as_ = 21 - (SKILL[home] - SKILL[away]) / 2 + rng.normal(0, 6)
                sched.append({"game_id": gid, "season": season, "week": week, "game_type": "SB" if final else "REG",
                              "home_team": home, "away_team": away, "home_score": round(hs) if gone else np.nan,
                              "away_score": round(as_) if gone else np.nan, "location": "Neutral" if final else "Home",
                              "home_rest": 7, "away_rest": 7, "home_moneyline": np.nan if season < 2003 else -150.0,
                              "away_moneyline": np.nan if season < 2003 else 130.0, "spread_line": SKILL[home] - SKILL[away] + 1.5})
                if gone:
                    plays += [{"game_id": gid, "team": t, "plays": 60, "total_epa": s - 21} for t, s in ((home, hs), (away, as_))]
    return pd.DataFrame(sched), pd.DataFrame(plays)


@pytest.fixture(scope="module")
def built(raw):
    g = games.prepare(*raw)
    return g, {s: games.features(g, *s) for s in SMALL}


def test_ratings_match_a_hand_solved_case_and_allow_for_the_opponent():
    # one game, values 3 and 1, k = 1: each side's offence and the other's defence share the miss of 1 as 1/3
    r = games.solve(np.array([0, 1]), np.array([1, 0]), np.array([3.0, 1.0]), np.zeros(4), 1)
    assert r == pytest.approx([1 / 3, -1 / 3, 1 / 3, -1 / 3])
    # A and C both score 24, A against a defence that stops D and C against one that doesn't
    team, opp = np.array([0, 2, 3, 3]), np.array([1, 4, 1, 4])
    r = games.solve(team, opp, np.array([24.0, 24.0, 10.0, 38.0]), np.zeros(10), 1)
    assert r[0] > r[2] and r[5 + 1] > r[5 + 4]


def test_week_one_is_exactly_the_carried_share_of_last_seasons_final_ratings(raw):
    g = games.prepare(*raw)
    full, half = games.features(g, 4, 1.0), games.features(g, 4, 0.5)
    first = g.index[(g["season"] == 2001) & (g["week"] == 1)]
    # 2000 starts from zero either way, so its final ratings are the same
    cols = ["offence", "defence", "points"]
    assert np.allclose(half.loc[first, cols], full.loc[first, cols] / 2) and full.loc[first, "points"].abs().min() > 0
    assert (full.loc[g.index[(g["season"] == 2000) & (g["week"] == 1)], cols] == 0).all().all()


def test_deleting_a_week_and_everything_after_it_leaves_its_probabilities_alone(raw):
    sched, plays = raw
    season, week = 2004, 6
    later = (sched["season"] > season) | ((sched["season"] == season) & (sched["week"] >= week))
    cut = sched.copy()
    cut.loc[later, ["home_score", "away_score"]] = np.nan
    left = plays[~plays["game_id"].isin(sched.loc[later, "game_id"])]
    probs = []
    for s, p in ((sched, plays), (cut, left)):
        g = games.prepare(s, p)
        sets = {x: games.features(g, *x) for x in SMALL}
        model, _ = games.fit(g, sets, [2000, 2001, 2002, 2003])
        at = g.index[(g["season"] == season) & (g["week"] == week)]
        probs.append(model.predict(sets[SMALL[0]].loc[at]))
        assert len(probs[-1]) == 3
    assert (probs[0] == probs[1]).all()


def test_the_betting_line_cannot_reach_the_model(raw, built):
    sched, plays = raw
    g = games.prepare(sched.drop(columns=["spread_line", "home_moneyline", "away_moneyline"]), plays)
    pd.testing.assert_frame_equal(games.predict(g, {s: games.features(g, *s) for s in SMALL}), games.predict(*built))


def test_equal_teams_at_a_neutral_site_are_even_and_the_pushes_add_up(built):
    g, sets = built
    model, _ = games.fit(g, sets, [2000, 2001, 2002])
    x = sets[SMALL[0]]
    assert model.predict(x.iloc[:1] * 0)[0] == 0.5
    p = model.predict(x)
    assert model.pushes(x).sum(axis=1).to_numpy() == pytest.approx(np.log(p / (1 - p)))
    assert (x.loc[g["game_type"] == "SB", "home_field"] == 0).all()


def test_a_started_week_is_predicted_with_the_one_after_it(raw, built):
    p = games.predict(*built)
    assert sorted(p["week"]) == [5, 5, 6, 6, 6]  # one game of week 5 is over
    assert p.set_index("week")["earlier_unplayed"].to_dict() == {5: 0, 6: 2}
    assert p["home_win_prob"].between(0, 1, inclusive="neither").all()
    a = p[(p["home_team"] == "A") | (p["away_team"] == "A")].iloc[0]
    assert (a["home_win_prob"] > 0.5) == (a["home_team"] == "A")  # A is the best team by far
    assert games.snapshot_key(raw[0]) == (LIVE, 4)


def test_a_week_nobody_has_started_is_predicted_alone(raw):
    sched, plays = raw
    cut = sched.copy()
    cut.loc[(cut["season"] == LIVE) & (cut["week"] == 5), ["home_score", "away_score"]] = np.nan
    g = games.prepare(cut, plays)
    assert set(games.predict(g, {SMALL[0]: games.features(g, *SMALL[0])})["week"]) == {5}
    done = sched[sched["season"] < LIVE]
    g = games.prepare(done, plays)
    assert games.predict(g, {}).empty and games.snapshot_key(done) == (LIVE - 1, WEEKS + 1)


def test_moved_teams_keep_their_ratings():
    row = {"season": 2016, "week": 1, "game_type": "REG", "home_team": "OAK", "away_team": "SD", "home_score": 20.0,
           "away_score": 20.0, "location": "Home", "home_rest": 14, "away_rest": 4, "game_id": "2016_01_SD_OAK"}
    plays = pd.DataFrame([{"game_id": row["game_id"], "team": t, "plays": 50, "total_epa": e} for t, e in (("LV", 5.0), ("LAC", -5.0))])
    g = games.prepare(pd.DataFrame([row]), plays).iloc[0]
    assert (g["home_team"], g["away_team"], g["home_epa"], g["away_epa"]) == ("LV", "LAC", 0.1, -0.1)
    assert g["home_won"] == 0.5 and g["rest"] == games.MAX_REST


def test_the_line_drops_the_margin_and_falls_back_to_the_spread():
    g = pd.DataFrame({"home_moneyline": [-150.0, 130.0, np.nan, np.nan] + [np.nan] * 8,
                      "away_moneyline": [130.0, -150.0, np.nan, np.nan] + [np.nan] * 8,
                      "spread_line": [3.0, -3.0, 0.0, 7.0] + [6.0] * 4 + [-6.0] * 4,
                      "home_won": [1.0, 0.0, 1.0, 1.0] + [1, 1, 1, 0] + [0, 0, 0, 1]})
    p = games.line_probability(g, pd.Series([False] * 4 + [True] * 8))
    fair = 0.6 / (0.6 + 100 / 230)
    assert p[0] == pytest.approx(fair) and p[1] == pytest.approx(1 - fair)
    assert p[2] == 0.5 and p[4] == pytest.approx(0.75, abs=1e-3) and p[3] > p[4]  # favoured at home is above one half


def test_better_record_uses_earlier_weeks_only():
    rows = [("A", "B", 1, 1.0), ("C", "A", 2, 0.5), ("B", "A", 3, 1.0), ("A", "D", 3, 1.0)]
    g = pd.DataFrame(rows, columns=["home_team", "away_team", "week", "home_won"]).assign(season=2020, played=True)
    assert games.record_edge(g).tolist() == [0, 0, -0.75, 0]  # C and D had not played


def test_summary_by_hand():
    g = pd.DataFrame({"season": [2016, 2016, 2016, 2017], "week": 1, "game_type": ["REG", "REG", "REG", "SB"],
                      "home_won": [1.0, 0.0, 0.5, 1.0], "model": [0.8, 0.4, 0.9, 0.4], "home": 0.6, "line": [0.7, 0.3, 0.5, 0.6],
                      "record": [1.0, 1.0, 1.0, 0.0]})
    s = games.summarize(g).set_index(["games_in", "method"])
    m, line = s.loc[("all", "model")], s.loc[("all", "line")]
    assert m["games"] == 3 and m["picked_right"] == pytest.approx(2 / 3)  # the tie is left out
    assert m["brier"] == pytest.approx((0.04 + 0.16 + 0.36) / 3)
    assert m["log_loss"] == pytest.approx(-np.log([0.8, 0.6, 0.4]).mean())
    assert line["diff"] == pytest.approx(m["log_loss"] - line["log_loss"]) and line["diff_lo"] <= line["diff"] <= line["diff_hi"]
    assert s.loc[("all", "home"), ["seasons", "seasons_lower_log_loss", "seasons_more_right"]].tolist() == [2, 1, 1]
    assert s.loc[("playoffs", "model"), "games"] == 1 and s.loc[("2016", "record"), "picked_right"] == 0.5
    assert pd.isna(s.loc[("all", "record"), "log_loss"])


def test_calibration_counts_the_favoured_side():
    g = pd.DataFrame({"model": [0.35, 0.65, 0.55, 0.9] * 5, "home_won": [0.0, 0.0, 1.0, 1.0] * 5}).assign(model=lambda d: d["model"] + np.arange(20) / 1e4)
    c = games.calibration(g)
    fav = c[c["kind"] == "favourite"].set_index("low")
    assert fav.loc[0.6, ["games", "won_share"]].tolist() == [10, 0.5] and fav.loc[0.5, "won_share"] == 1
    home = c[c["kind"] == "home"]
    assert len(home) == 10 and home["games"].sum() == 20


def test_the_backtest_trains_on_earlier_seasons_only(raw, built):
    g, sets = built
    before = games.backtest_games(g, sets, first_test=2003)
    assert set(before["season"]) == {2003, 2004} and len(before) == 2 * (3 * WEEKS + 1)
    flipped = g.assign(home_won=np.where(g["season"] == 2004, 1 - g["home_won"], g["home_won"]))
    after = games.backtest_games(flipped, sets, first_test=2003)
    for col in ("model", "home", "line"):
        assert (before[col] == after[col]).all(), col
    assert (before.loc[before["season"] == 2003, "home"] != before["home"].iloc[-1]).all()
