"""Home's risers: percentile change within position, with a volume floor in each span."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))

import teamstats  # noqa: E402


def _weeks(players: dict) -> pd.DataFrame:
    """players: id -> (group, plays per week, epa per week before, epa per week recent)."""
    rows = []
    for pid, (_, plays, before, recent) in players.items():
        for w in range(1, 13):
            rows.append({"player_id": pid, "week": w, "team": "A", "plays": plays,
                         "epa": recent if w > 8 else before})
    return pd.DataFrame(rows)


PLAYERS = {
    # five QBs: QB1 goes from worst to best
    "QB1": ("QB", 35, -5.0, 15.0), "QB2": ("QB", 35, 4.0, 4.0), "QB3": ("QB", 35, 6.0, 6.0),
    "QB4": ("QB", 35, 8.0, 8.0), "QB5": ("QB", 35, 10.0, 10.0),
    # receivers have bigger EPA per play; WR1 rises only within receivers
    "WR1": ("WR", 8, 0.0, 6.0), "WR2": ("WR", 8, 3.0, 3.0), "WR3": ("WR", 8, 4.0, 4.0),
    # a part-timer below the floor in both spans can't rise
    "WR9": ("WR", 2, -3.0, 9.0),
}


def _risers():
    groups = pd.Series({pid: g for pid, (g, *_) in PLAYERS.items()})
    return teamstats.risers(_weeks(PLAYERS), groups, last_week=12, window=4)


def test_risers_rank_by_percentile_change_within_position():
    r = _risers()
    assert r.index[0] == "QB1"
    assert r.loc["QB1", "pct_before"] == 10 and r.loc["QB1", "pct_recent"] == 90
    # WR1 is compared only with receivers: last of 3 before, first of 3 recent
    assert round(r.loc["WR1", "pct_before"]) == 17 and round(r.loc["WR1", "pct_recent"]) == 83


def test_risers_report_sample_sizes_and_group_sizes():
    r = _risers()
    assert r.loc["QB1", "plays_recent"] == 4 * 35 and r.loc["QB1", "plays_before"] == 8 * 35
    assert r.loc["QB1", "group_n_recent"] == 5 and r.loc["WR1", "group_n_recent"] == 3


def test_volume_floor_applies_to_both_spans():
    assert "WR9" not in _risers().index


def test_no_risers_before_there_are_two_spans():
    groups = pd.Series({"QB1": "QB"})
    weeks = pd.DataFrame({"player_id": ["QB1"] * 3, "week": [1, 2, 3], "team": "A", "plays": 35, "epa": 1.0})
    assert teamstats.risers(weeks, groups, last_week=3, window=4).empty


@pytest.mark.parametrize("ahead, words", [([], "week 3"), ([4], "week 3"), ([3, 4], "week 2 and part of week 3")])
def test_a_week_still_being_played_is_not_called_finished(ahead, words):
    games = pd.DataFrame({"season": 2026, "season_type": "REG", "week": [1, 2, 3]})
    upcoming = pd.DataFrame({"season": 2026, "week": pd.Series(ahead, dtype=int)})
    assert teamstats.week_words(games, upcoming) == words
    assert teamstats.week_words(games.head(1), upcoming.assign(week=1)) == ("part of week 1" if ahead else "week 1")
