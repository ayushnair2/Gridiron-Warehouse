"""Playoff seeds: three finished seasons against the seeds the NFL gave, and the tiebreakers one by one."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import seasonhub as hub  # noqa: E402
import seeding  # noqa: E402

DIVISIONS = {"AFC East": "BUF MIA NE NYJ", "AFC North": "BAL CIN CLE PIT", "AFC South": "HOU IND JAX TEN", "AFC West": "DEN KC LAC LV",
             "NFC East": "DAL NYG PHI WAS", "NFC North": "CHI DET GB MIN", "NFC South": "ATL CAR NO TB", "NFC West": "ARI LA SEA SF"}
# 2002: three teams level at the top of the AFC East. 2011: three level in the AFC West. 2022: a game was called off.
GIVEN = {2002: ("LV TEN PIT NYJ IND CLE", "PHI TB GB SF NYG ATL"), 2011: ("NE BAL HOU DEN PIT CIN", "GB SF NO NYG ATL DET"),
         2022: ("KC BUF CIN JAX LAC BAL MIA", "PHI SF MIN TB DAL NYG SEA")}


@pytest.fixture(scope="module")
def games():
    return pd.read_csv(Path(__file__).parent / "results_2002_2011_2022.csv").assign(season_type="REG")


def _teams(season):
    return pd.DataFrame([{"season": season, "team": t, "division": d, "conference": d[:3]} for d, ts in DIVISIONS.items() for t in ts.split()])


@pytest.mark.parametrize("season", GIVEN)
def test_seeds_are_the_ones_the_nfl_gave(games, season):
    got = seeding.seeds(_teams(season), games, season)
    n = seeding.places(season)
    assert tuple(" ".join((w + o)[:n]) for w, o in (got["AFC"], got["NFC"])) == GIVEN[season]
    assert all(len(w) == 4 and len(o) == 12 for w, o in got.values())


def _league(*results, divisions=None):
    """Results as (winner, loser) pairs; divisions as {team: division}."""
    rows = pd.DataFrame([(w, l, 20, 10) for w, l in results], columns=["home_team", "away_team", "home_score", "away_score"])
    teams = divisions or dict.fromkeys(sorted({t for r in results for t in r}), "AFC East")
    return seeding.League(seeding.results(rows), teams, {t: d[:3] for t, d in teams.items()})


def test_a_win_over_the_team_level_with_you_comes_first():
    league = _league(("B", "A"), ("A", "C"), ("A", "D"), ("B", "D"), ("C", "B"))
    assert league.win_share(["A", "B"]) == {"A": pytest.approx(2 / 3), "B": pytest.approx(2 / 3)}
    assert seeding.best(league, ["A", "B"], seeding.IN_DIVISION) == "B"


def test_once_a_team_drops_out_the_rest_start_again_from_their_own_games():
    # A, B and C are level among themselves; division record drops C, and then A's win over B decides
    league = _league(("A", "B"), ("B", "C"), ("C", "A"), ("A", "D"), ("B", "D"), ("D", "C"), ("C", "X"), ("X", "A"), ("X", "B"), ("X", "C"),
                     ("C", "Y"), divisions={**dict.fromkeys("ABCD", "AFC East"), "X": "NFC East", "Y": "NFC East"})
    assert len(set(league.head_to_head(["A", "B", "C"]).values())) == 1
    assert seeding.best(league, ["A", "B", "C"], seeding.IN_DIVISION[1:]) == "A"


def test_between_divisions_games_count_only_for_a_clean_sweep():
    league = _league(("A", "B"), ("A", "C"), ("B", "C"))
    assert league.sweep(["A", "B", "C"]) == {"A": 1, "B": 0, "C": -1}
    assert set(_league(("A", "B"), ("C", "D")).sweep(["A", "B", "C"]).values()) == {0}  # A never met C


def test_fewer_than_four_common_games_are_not_compared():
    league = _league(("A", "X"), ("X", "B"))
    assert league.common_games(["A", "B"]) == {"A": 1, "B": 0} and league.common_games_if_four(["A", "B"]) == {"A": 0, "B": 0}


@pytest.mark.parametrize("season, byes", [(2011, {"1", "2"}), (2022, {"1"})])
def test_the_picture_pairs_the_seeds(games, season, byes):
    table = _teams(season).assign(record="1–0")
    afc = hub.playoff_picture(table, games, season, {}).query("conference == 'AFC'")
    assert set(afc.loc[afc["first"] == "bye", "seed"]) == byes
    first = afc.set_index("team")["first"]
    for team, text in first.items():
        if " " in text:  # every pairing reads the same from both sides, and the better seed is at home
            side, other = text.split()
            assert first[other] == f"{'at' if side == 'v' else 'v'} {team}"
    assert list(afc["spot"]).count("Next in line") == 3 and set(afc.loc[afc["spot"] == "Next in line", "first"]) == {"–"}


def test_standings_follow_the_tiebreakers(games):
    zero = {f"{k}_{r}": 0 for k in ("home", "division", "conference") for r in ("wins", "losses", "ties")}
    rows = _teams(2011).assign(wins=8, losses=8, ties=0, points_for=300, points_against=300, playoff_result=None, **zero)
    table = hub.standings(rows, games, 2011)
    assert table.loc[table["division"] == "AFC West", "team"].tolist() == ["DEN", "LAC", "LV", "KC"]
