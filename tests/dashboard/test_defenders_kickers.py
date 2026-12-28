"""The Defenders and Kickers pages, and the metrics in defence.py they share with the Studio."""

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import defence as D  # noqa: E402
from fake_extras import CORNER, KICKER, OLD_LB, RUSHER  # noqa: E402
from test_app import APP, _errors, _html, _pane, _words, published, run_app  # noqa: E402, F401

DEFENDERS, KICKERS = "views/defenders.py", "views/kickers.py"


# --- metrics --------------------------------------------------------------------------

def _defenders(**columns) -> pd.DataFrame:
    n = len(next(iter(columns.values())))
    base = {"player_id": [f"p{i}" for i in range(n)], "player_name": [f"P {i}" for i in range(n)], "season": 2024,
            "position_group": "DB", "is_qualified": True, "tackles": 50, "missed_tackles": 5.0, "targets": 50.0,
            "yards_allowed": 300.0, "completions_allowed": 30.0, "interceptions": 1}
    return D.prepare(pd.DataFrame({**base, **columns}))


def _kickers(made, tried, qualified=True) -> pd.DataFrame:
    """Counts as the snapshot stores them: 8-bit integers."""
    n = len(made)
    d = {"player_id": [f"k{i}" for i in range(n)], "player_name": [f"K {i}" for i in range(n)], "season": 2024, "is_qualified": qualified}
    for band in ("", "_under_40", "_40_49", "_50"):
        d |= {f"fg_made{band}": np.array(made, "int8"), f"fg_att{band}": np.array(tried, "int8")}
    d |= {"pat_made": np.array([40] * n, "int8"), "pat_att": np.array([41] * n, "int8")}
    return D.prepare(pd.DataFrame(d))


def test_a_percentage_survives_the_8_bit_counts_it_comes_from():
    d = _kickers([38, 3], [39, 4])
    assert d["fg_pct"].tolist() == [97.4, 75.0] and d["pat_pct"].tolist() == [97.6, 97.6]


def test_ties_share_a_rank_and_count_half_in_the_percentile():
    d = _defenders(interceptions=[9, 5, 5, 0])
    s, ref = D.STATS["interceptions"], D.pool(_defenders(interceptions=[9, 5, 5, 0]), 2024, "DB")
    assert D.ranked(d, s)["rank"].tolist() == [1, 2, 2, 4]
    assert [D.rank_text(r, s, ref, "DB") for _, r in d.iterrows()] == ["1st of 4 DBs", "2nd of 4 DBs", "2nd of 4 DBs", "4th of 4 DBs"]
    assert [D.percentile(r, s, ref) for _, r in d.iterrows()] == [87.5, 50.0, 50.0, 12.5]


def test_lower_is_better_for_yards_allowed_and_a_thin_sample_is_not_ranked():
    d = _defenders(yards_allowed=[200.0, 400.0, 10.0], targets=[50.0, 50.0, 39.0])  # 4.0, 8.0, and 0.3 on too few
    s = D.STATS["yards_per_target"]
    ref = D.pool(d, 2024, "DB")
    assert D.ranked(d, s)["yards_per_target"].tolist() == [4.0, 8.0]
    assert D.rank_text(d.iloc[0], s, ref, "DB") == "1st of 2 DBs" and D.rank_text(d.iloc[2], s, ref, "DB") == ""
    pct = D.percentiles(d, d, 2024, [s])["yards_per_target"]
    assert pct[0] > 50 > pct[1] and math.isnan(pct[2])
    assert D.minimum_text(s) == "40 targets"


def test_a_perfect_field_goal_percentage_on_one_kick_does_not_lead():
    d = _kickers([1, 27], [1, 30])
    d["is_qualified"] = [False, True]
    assert D.ranked(d, D.STATS["fg_pct"])["player_id"].tolist() == ["k1"]


def test_percentiles_are_within_the_players_own_group():
    d = _defenders(position_group=["DL", "DL", "DB"], interceptions=[0, 2, 5])
    pct = D.percentiles(d, d, 2024, [D.STATS["interceptions"]])["interceptions"]
    assert pct.tolist() == [25.0, 75.0, 50.0]  # the back's five aren't held against the linemen
    assert len(D.pool(d, 2024, "ALL")) == 3 and len(D.pool(d, 2024, "DL")) == 2


@pytest.mark.parametrize("group, season, gone", [
    ("DL", 2004, {"pressures", "qb_hits", "tackles_for_loss"}), ("DL", 2011, {"pressures", "tackles_for_loss"}),
    ("DB", 2017, {"yards_per_target", "completion_pct_allowed", "missed_tackle_pct"}), ("LB", 2024, set())])
def test_stats_are_dropped_in_the_seasons_they_were_not_recorded(group, season, gone):
    every, kept = {s.key for s in D.group_metrics(group)}, {s.key for s in D.group_metrics(group, season)}
    assert every - kept == gone


def test_backs_are_not_judged_on_sacks_and_every_stat_has_a_definition():
    assert "sacks" not in D.GROUP_METRICS["DB"]
    assert all(k in D.STATS for keys in D.GROUP_METRICS.values() for k in keys)
    assert D.missing_text(D.STATS["pressures"]) == "recorded since 2018"
    assert D.missing_text(D.STATS["tackles_for_loss"]) == "not recorded 2003–2011"


def test_a_pass_rushing_linebacker_is_followed_by_sacks():
    d = _defenders(position_group=["LB"] * 3, tackles=[50, 90, 140], sacks=[15.0, 1.0, 0.0])
    ref = D.pool(d, 2024, "LB")
    assert D.main_stat(d.iloc[0], ref, "LB").key == "sacks" and D.main_stat(d.iloc[2], ref, "LB").key == "tackles"


def test_running_totals_keep_missed_weeks_flat_and_leave_out_the_playoffs():
    g = pd.DataFrame({"player_id": ["a", "a", "b", "a"], "season": 2024, "week": [1, 3, 2, 4],
                      "season_type": ["REG", "REG", "REG", "POST"], "sacks": [1.5, 1.0, 2.0, 9.0]})
    d = D.running(g, 2024, ["a"], "sacks", {"a": "Ann"})
    assert d["cum"].tolist() == [1.5, 1.5, 2.5] and set(d["name"]) == {"Ann"}


def test_every_season_a_player_has_or_none_at_all():
    assert D.awards_text(pd.DataFrame(), "x") == "" and D.prepare(pd.DataFrame()).empty
    assert D.pool(pd.DataFrame(), 2024, "DL").empty
    w = pd.DataFrame({"season": [2025, 2023], "award": "DPOY", "player_id": "x"})
    assert D.awards_text(w, "x") == "Defensive Player of the Year 2023, 2025"


# --- pages ------------------------------------------------------------------------------

def _select(at, label):
    return next(s for s in at.selectbox if s.label == label)


@pytest.mark.parametrize("page", [DEFENDERS, KICKERS])
def test_empty_data_says_so(run_app, page):
    at = run_app(page, empty=True)
    assert not _errors(at)
    assert "aren't in the data loaded here yet" in " ".join(i.value for i in at.info)


def test_defenders_leaderboard_ranks_states_the_rule_and_links(run_app):
    at = run_app(DEFENDERS, {"season": "2026", "group": "DL"})
    assert not _errors(at)
    board = _pane(at, "Leaderboard")
    assert board.index("DT Player 4") < board.index("Max Rusher") < board.index("DT Player 2")  # 17.5, 14, 10.5
    words = _words(at)
    assert "a recorded stat in at least 60% of the team's games" in words
    assert "Tackles are counted by each stadium's own crew" in words and "Pro Football Reference" in words
    assert f"defenders?player={RUSHER}&amp;season=2026" in _html(at)
    assert "studio?src=defenders&amp;season=2026&amp;group=DL&amp;by=sacks" in _html(at)
    assert next(c for c in at.button_group if c.label == "Position").value == "DL" and _select(at, "Sort by").value == "sacks"
    assert "by" not in at.query_params, "opening a page doesn't rewrite its address: Back would come straight back"


def test_defenders_season_list_is_every_season_loaded(run_app):
    at = run_app(DEFENDERS)
    assert _select(at, "Season").options == ["2026", "2025", "2004"]


def test_an_old_season_shows_a_dash_and_says_why(run_app):
    at = run_app(DEFENDERS, {"season": "2004", "group": "LB", "by": "tackles_for_loss"})
    assert not _errors(at)
    words = _words(at)
    assert "Tackles for loss: not recorded 2003–2011, so 2004 is sorted by tackles." in words
    assert "Tackles for loss (not recorded 2003–2011)" in words and "recorded since 2018" in words
    assert "Tackles for loss" not in _select(at, "Sort by").options
    assert "144 50" in _pane(at, "Leaderboard") and "–" in _pane(at, "Leaderboard")
    assert "games means games with a recorded stat" in words


def test_defenders_filters_change_the_list(run_app):
    at = run_app(DEFENDERS, {"season": "2026", "group": "LB"})
    assert "Max Rusher" not in _pane(at, "Leaderboard")
    next(c for c in at.button_group if c.label == "Position").set_value("DB").run()
    assert not _errors(at)
    assert "Lee Corner" in _pane(at, "Leaderboard") and at.query_params["group"] == ["DB"]
    _select(at, "Team").set_value("KC").run()
    assert "S Player 1" not in _pane(at, "Leaderboard") and at.query_params["team"] == ["KC"]


@pytest.mark.parametrize("page", [DEFENDERS, KICKERS])
@pytest.mark.parametrize("params", [
    {"season": "²026", "group": "<b>", "by": "nope", "team": "XX", "who": "?"}, {"season": "1850"}, {"season": "99999"},
    {"player": "<script>alert(1)</script>"}, {"player": "00-0000000", "season": "2026"}])
def test_bad_urls_fall_back_to_the_leaderboard(run_app, page, params):
    at = run_app(page, params)
    assert not _errors(at)
    assert _pane(at, "Leaderboard") and _select(at, "Season").value == 2026
    assert "<script>alert" not in _html(at) + " ".join(w.value for w in at.warning)
    assert bool(at.warning) == ("player" in params)


def test_defender_page_has_ranks_awards_log_and_career(run_app):
    at = run_app(DEFENDERS, {"player": RUSHER, "season": "2026"})
    assert not _errors(at)
    words, html = _words(at), _html(at)
    assert "Buffalo Bills · DE · 2026 · 14 games" in words
    assert "Sacks 14.0 2nd of 6 linemen" in words
    assert "Awards since 1999: Defensive Player of the Year 2025" in words
    log = _pane(at, "Game log")
    assert log.count("DAL") == 14 and "W1" in log
    career = _pane(at, "Career")
    assert career.index("2026") < career.index("2025") and "OLB" in career
    assert "Since 1999: 22.5 sacks" in career
    assert "Listed in more than one group over the years; 2026 counts as defensive linemen." in words
    for target in ("games?game=2026_01_DAL_BUF", f"defenders?player={RUSHER}&amp;season=2025", "defenders?season=2026&amp;group=DL",
                   f"studio?src=defender&amp;player={RUSHER}&amp;season=2026", f"stat-finder?who=DL&amp;level=game&amp;player={RUSHER}"):
        assert target in html, target


def test_a_corner_is_shown_coverage_not_sacks(run_app):
    at = run_app(DEFENDERS, {"player": CORNER, "season": "2026"})
    assert not _errors(at)
    peers = _pane(at, "Against 6 qualified DBs")
    assert "Yds/tgt allowed 6.0" in peers and "Cmp % allowed 60.0" in peers and "Sacks" not in peers


def test_an_old_defender_page_explains_what_was_not_recorded(run_app):
    at = run_app(DEFENDERS, {"player": OLD_LB})
    assert not _errors(at)
    words = _words(at)
    assert "2004 · 16 games with a recorded stat" in words
    assert "Tackles for loss – not recorded 2003–2011" in words and "Snaps – recorded since 2012" in words
    assert "QB hits" not in _pane(at, "Against 1 qualified LBs").split("Block")[0]


@pytest.mark.parametrize("page, pid, year, seasons", [(DEFENDERS, OLD_LB, "2020", ["2004"]), (KICKERS, KICKER, "2010", ["2025", "2026"])])
def test_a_season_without_stats_offers_the_ones_there_are(run_app, page, pid, year, seasons):
    at = run_app(page, {"player": pid, "season": year})
    assert not _errors(at)
    assert f"in {year}." in _words(at)
    for y in seasons:
        assert f"player={pid}&amp;season={y}" in _html(at) or f"player={pid}&season={y}" in _html(at)


@pytest.mark.parametrize("page", [DEFENDERS, KICKERS])
def test_an_offensive_player_is_pointed_to_the_player_page(run_app, page):
    at = run_app(page, {"player": "QB-ALLEN"})
    assert not _errors(at) and not at.warning
    assert "player?player=QB-ALLEN" in _html(at) and _pane(at, "Leaderboard")


def test_choosing_a_name_opens_the_page(run_app):
    at = run_app(DEFENDERS, {"season": "2026"})
    picker = _select(at, "Find a defender")
    assert "Lee Corner · CB · KC" in picker.options and not any("Old Backer" in o for o in picker.options)
    picker.set_value(CORNER).run()
    assert not _errors(at) and at.query_params["player"] == [CORNER]
    assert _pane(at, "Career")


def test_kickers_leaderboard_puts_the_kicks_beside_every_percentage(run_app):
    at = run_app(KICKERS)
    assert not _errors(at)
    board = _pane(at, "Leaderboard").replace(" ", " ")
    # 14 games: 26 of 28, 14 of 14 under 40, none from 40-49, 12 of 14 from 50+
    for shown in ("92.9 50 26/28", "100.0 50 14/14", "– 0/0", "85.7 50 12/14", "58 50"):
        assert shown in board, shown
    words = _words(at)
    assert "one field goal attempt per team game" in words and "Small samples: a distance band is ranked from 5 kicks (4 from 50 yards and up)" in words
    assert "studio?src=kickers&amp;season=2026&amp;by=fg_pct" in _html(at)
    assert _select(at, "Season").options == ["2026", "2025"]


def test_kicker_page_by_distance_log_and_career(run_app):
    at = run_app(KICKERS, {"player": KICKER, "season": "2026"})
    assert not _errors(at)
    words = _words(at).replace(" ", " ")
    assert "Field goal % 92.9% 1st of 1 kickers" in words and "Kicking points 120" in words
    band = _pane(at, "By distance").replace(" ", " ")
    assert "Under 40 yards 14/14 100.0" in band and "40–49 yards 0/0 –" in band and "50 yards and up 12/14 85.7" in band
    assert _pane(at, "Game log").count("DAL") == 14
    assert "Since 1999: 57 of 62 field goals (91.9%)" in words
    for target in (f"studio?src=kicker&amp;player={KICKER}&amp;season=2026", "kickers?season=2026", "games?game=2026_01_DAL_BUF",
                   f"stat-finder?who=K&amp;level=game&amp;player={KICKER}"):
        assert target in _html(at), target


@pytest.mark.parametrize("page, params", [(DEFENDERS, {}), (DEFENDERS, {"player": RUSHER, "season": "2026"}),
                                          (KICKERS, {}), (KICKERS, {"player": KICKER, "season": "2026"})])
def test_the_published_snapshot_gives_the_same_page(run_app, published, page, params):
    live, served = run_app(page, params), run_app(page, params, snapshot_from=published)
    assert not _errors(served)
    # the footer, which names each source's own data date, is written before the page
    page_of = lambda at: _words(at).split("Source on GitHub")[1]  # noqa: E731
    assert page_of(live) == page_of(served) and len(page_of(live)) > 500
