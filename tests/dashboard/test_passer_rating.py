"""Passer rating against published figures, and the rule that totals are rated and ratings never averaged."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import finder as F  # noqa: E402
import metrics  # noqa: E402
from test_finder import ask, off  # noqa: E402
from test_search import ask as search_for  # noqa: E402

# attempts, completions, yards, TDs, interceptions, the published rating
PUBLISHED = {
    "Nick Foles at Oakland, 2013": (28, 22, 406, 7, 0, 158.3), "Jared Goff v Minnesota, 2018": (33, 26, 465, 5, 0, 158.3),
    "Peyton Manning v Kansas City, 2015": (20, 5, 35, 0, 4, 0.0),
    "Aaron Rodgers 2011, the season record": (502, 343, 4643, 45, 6, 122.5), "Peyton Manning 2004": (497, 336, 4557, 49, 10, 121.1),
    "Steve Young 1994": (461, 324, 3969, 35, 10, 112.8), "Dan Marino's career": (8358, 4967, 61361, 420, 252, 86.4),
}


def rate(*totals) -> float:
    return metrics.passer_rating(*(pd.Series([float(x)]) for x in totals)).iloc[0]


@pytest.mark.parametrize("line", PUBLISHED.values(), ids=PUBLISHED)
def test_it_matches_the_published_rating(line):
    assert round(rate(*line[:5]), 1) == line[5]


def test_each_part_is_held_between_0_and_2_375():
    assert rate(10, 10, 900, 10, 0) == pytest.approx(4 * 2.375 / 6 * 100)  # beyond every ceiling is still 158.3
    assert rate(10, 0, -50, 0, 10) == 0
    # one part at its ceiling can't make up for another
    assert rate(20, 20, 100, 0, 0) == pytest.approx((2.375 + 0.5 + 0 + 2.375) / 6 * 100)
    assert pd.isna(rate(0, 0, 0, 0, 0))


@pytest.fixture
def games():
    line = lambda a, c, y, t, i, sacks=0: dict(dropbacks=a + sacks, sacks=sacks, completions=c, passing_yards=y, passing_tds=t, interceptions=i)  # noqa: E731
    return pd.DataFrame([
        off(1, "Ann Arm", 2013, 9, **line(28, 22, 406, 7, 0, sacks=3)), off(1, "Ann Arm", 2013, 10, **line(20, 5, 35, 0, 4)),
        off(1, "Ann Arm", 2014, 1, **line(30, 20, 250, 2, 1)), off(2, "Bo Ball", 2013, 9, **line(14, 14, 400, 5, 0)),
        *(off(1, "Ann Arm", 2014, w, st="POST", **line(25, 15, 200, 1, 1)) for w in (19, 20)),
    ])


def test_games_need_15_attempts_and_sacks_are_not_attempts(games):
    q, r = ask(games, who="QB", level="game", sort="passer_rating")
    assert r.rows["player_name"].unique().tolist() == ["Ann Arm"]  # 14 attempts is too few, however good
    assert r.rows["passer_rating"].round(1).tolist()[0] == 158.3 and r.rows["passer_rating"].iloc[-1] == 0
    assert F.title(q) == "Highest passer rating in a game" and "minimum 15 attempts" in F.scope(q, r)


def test_seasons_and_careers_rate_the_totals_and_never_average_ratings(games, monkeypatch):
    monkeypatch.setattr(F, "floor", lambda stat, q: 1)
    _, r = ask(games, who="QB", level="season", sort="passer_rating", to="2013")
    ann = r.rows.set_index("player_name").loc["Ann Arm", "passer_rating"]
    assert ann == pytest.approx(rate(48, 27, 441, 7, 4)) and abs(ann - (158.33 + 0) / 2) > 5
    _, r = ask(games, who="QB", level="career", sort="passer_rating")
    assert r.rows.set_index("player_name").loc["Ann Arm", "passer_rating"] == pytest.approx(rate(78, 47, 691, 9, 5))


def test_the_playoffs_use_the_smaller_minimum(games):
    q, r = ask(games, who="QB", level="season", type="POST", sort="passer_rating")
    assert len(r.rows) == 1 and "minimum 50 attempts" in F.scope(q, r)
    q, r = ask(games, who="QB", level="career", type="POST", sort="passer_rating")
    assert r.rows.empty and r.minimum == "150 attempts"


def test_the_season_table_has_the_same_figure():
    a = search_for("best passer rating 2024")
    top = a.table.iloc[0]
    assert top["passer_rating"] == pytest.approx(rate(*(top[c] for c in metrics.PASSER_RATING)))
    assert a.headline.startswith("Lamar Jackson led the league in passer rating in 2024")


@pytest.mark.parametrize("question, kind", [
    ("highest passer rating 2024", "leaders"), ("qb rating leaders 2024", "leaders"), ("mahomes passer rating 2024", "player_season"),
    ("Lamar Jackson quarterback rating by season", "player_seasons")])
def test_fans_words_for_it(question, kind):
    a = search_for(question)
    assert a.kind == kind and "passer rating" in a.headline


def test_when_no_level_is_said_the_others_are_offered():
    a = search_for("highest passer rating")
    assert any("no season given" in x for x in a.interpretation)
    assert [q for q, _ in a.readings] == ["highest passer rating in a season", "career highest passer rating", "highest passer rating in a game"]
    assert not search_for("passer rating by season mahomes").readings


def test_qbr_is_another_stat_and_is_never_answered_with_this_one():
    a = search_for("best qbr 2024")
    assert a.kind == "unsupported" and a.final and a.readings[0][0] == "best passer rating 2024"
