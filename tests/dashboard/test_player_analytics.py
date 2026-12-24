"""Passing map, situational splits, receiver usage, similar seasons and a team's games."""

import re
import sys
from pathlib import Path

import pandas as pd
import pytest
from test_app import (ALLEN, EXECUTED, ONE_GAME, WILLIAMS_LAC, WILLIAMS_NYJ, _errors, _html, _warehouse,  # noqa: F401
                      published, run_app)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))

import passingmap  # noqa: E402
import situations  # noqa: E402
import theme  # noqa: E402

ALLEN_2026 = {"player": ALLEN, "season": "2026"}


def _infos(at):
    return " ".join(i.value for i in at.info)


def _captions(at):
    return " ".join(c.value for c in at.caption)


def _open(at, key, value):
    at.segmented_control(key=key).set_value(value).run()
    assert not _errors(at), _errors(at)
    return at


def _zone(pid, depth, direction, att, comp, epa, role="passer"):
    return {"role": role, "player_id": pid, "depth": depth, "direction": direction, "attempts": att,
            "completions": comp, "epa": epa}


ZONES = pd.DataFrame([
    _zone("P", "short", "left", 30, 24, 6.0), _zone("P", "deep", "left", 10, 2, -5.0),
    _zone("P", "unknown", "unknown", 7, 0, -1.0),
    _zone("LEAGUE", "short", "left", 600, 420, 60.0), _zone("LEAGUE", "deep", "left", 200, 80, 40.0),
    _zone("LEAGUE", "short", "right", 200, 100, 0.0), _zone("LEAGUE", "unknown", "unknown", 50, 0, 0.0),
    # another role's rows must not leak into a passer's map
    _zone("P", "short", "left", 99, 99, 99.0, "receiver"), _zone("LEAGUE", "short", "left", 9999, 0, 0.0, "receiver")])


def test_zone_rates_are_totals_over_totals_and_shares_leave_out_unknown_throws():
    cells, unknown = passingmap.compare(ZONES, "passer", "P")
    z = cells.loc[("short", "left")]
    assert (z["epa"], z["cmp"], z["share"]) == pytest.approx((0.2, 80.0, 75.0))
    assert (z["epa_diff"], z["cmp_diff"], z["share_diff"]) == pytest.approx((0.1, 10.0, 15.0))
    assert unknown == 7
    empty = cells.loc[("short", "right")]
    assert empty["attempts"] == 0 and pd.isna(empty["epa"]) and empty["share_diff"] == pytest.approx(-20.0)


def test_zone_shading_follows_the_difference_and_skips_small_zones():
    fills = [f for _, f in theme.PCT_SCALE]
    assert [passingmap.fill("epa", d) for d in (-0.4, -0.2, 0.0, 0.2, 0.4)] == fills
    cells, _ = passingmap.compare(ZONES, "passer", "P")
    html = passingmap.field_html(cells, "cmp")
    # deep left has exactly the floor's ten throws and is shaded; the ten empty zones are not
    assert html.count('class="gw-zone few"') == 10
    assert html.count('style="background:') == 2


def test_split_league_rate_is_the_marts_league_row_of_the_same_role():
    rows = [("player", "passing", "A", 10, 5.0, 6, 8, 4), ("player", "passing", "LEAGUE", 100, 5.0, 36, 80, 58),
            ("player", "rushing", "A", 500, 99.0, 1, 0, 0), ("team", "offence", "A", 500, 99.0, 1, 1, 1)]
    s = pd.DataFrame([{"entity": e, "role": r, "entity_id": i, "split": "down", "value": "3", "plays": p, "epa": x,
                       "successes": k, "pass_attempts": a, "completions": c} for e, r, i, p, x, k, a, c in rows])
    t = situations.compare(s, "player", "passing", "A").iloc[0]
    assert t["epa_play"] == 0.5 and t["epa_play_diff"] == pytest.approx(0.5 - 5 / 100)
    assert t["success_diff"] == pytest.approx(60 - 36)
    assert t["cmp_diff"] == pytest.approx(50 - 100 * 58 / 80)


def test_quarterback_opens_on_the_passing_map_and_loads_nothing_else(run_app):
    at = run_app("views/player.py", ALLEN_2026)
    html = _html(at)
    assert not _errors(at), _errors(at)
    assert html.count('class="gw-zone"') == 12 and "Behind the line of scrimmage" in html
    assert "2 more had no recorded zone" in _captions(at)
    ran = " ".join(EXECUTED)
    assert "q:passing_zones" in ran
    assert not any(f"q:{name}" in ran for name in ["splits", "receiver_usage", "similar_seasons"])
    _open(at, f"pl_shade_{ALLEN}", "share")
    assert "not better or worse" in _captions(at)


def test_receiver_zones_under_the_floor_are_not_shaded(run_app):
    at = run_app("views/player.py", {"player": WILLIAMS_LAC})
    assert _html(at).count('class="gw-zone few"') == 12  # six throws in each fake zone
    assert "not shaded" in _html(at)


def test_player_splits_show_plays_and_the_league_gap(run_app):
    at = _open(run_app("views/player.py", ALLEN_2026), f"pl_view_{ALLEN}", "Situations")
    html = _html(at)
    assert "3rd down" in html and "Behind by 9+" in html and "+0.000" in html
    assert "Small samples are noisy" in _captions(at) and "\\* under 30 dropbacks" not in _captions(at) and "League = all dropbacks" in _captions(at)


def test_receiving_usage_ranks_only_qualified_players(run_app):
    at = _open(run_app("views/player.py", {"player": WILLIAMS_LAC}), f"pl_view_{WILLIAMS_LAC}", "Receiving usage")
    html = _html(at)
    assert "18.0%" in html and re.search(r"Target share</div>.*?<b>\d+(st|nd|rd|th)</b> of \d+ WRs", html)
    at = _open(run_app("views/player.py", {"player": ONE_GAME}), f"pl_view_{ONE_GAME}", "Receiving usage")
    assert "No ranks: this season is below the qualifier" in _captions(at)


def test_similar_seasons_link_to_each_player_season_and_explain_the_method(run_app):
    at = _open(run_app("views/player.py", ALLEN_2026), f"pl_view_{ALLEN}", "Similar seasons")
    html = _html(at)
    assert 'href="player?player=QB0&amp;season=2026"' in html and "Passer 0 2026" in html
    assert "in progress" in _captions(at)
    assert at.expander[0].label == "How seasons are matched"
    at = _open(run_app("views/player.py", {"player": ONE_GAME}), f"pl_view_{ONE_GAME}", "Similar seasons")
    assert "Only qualified seasons are matched" in _infos(at)


def test_seasons_before_2006_say_not_recorded_instead_of_zero(run_app, monkeypatch):
    def old():
        data = _warehouse()
        for name in ["season_totals", "player_games", "receiver_usage", "splits", "passing_zones"]:
            data[name]["SEASON"] = data[name]["SEASON"].replace(2026, 2004)
        data["passing_zones"] = data["passing_zones"].iloc[0:0]
        u = data["receiver_usage"]
        u[["AIR_YARDS", "TEAM_AIR_YARDS", "AIR_YARDS_SHARE", "DEPTH_OF_TARGET"]] = float("nan")
        return data
    monkeypatch.setattr("test_app._warehouse", old)
    at = run_app("views/player.py", {"player": WILLIAMS_NYJ, "season": "2004"})
    assert not _errors(at), _errors(at)
    assert at.segmented_control(key=f"pl_view_{WILLIAMS_NYJ}").value == "Situations"
    _open(at, f"pl_view_{WILLIAMS_NYJ}", "Passing map")
    assert "not recorded before 2006" in _infos(at) and 'class="gw-zone' not in _html(at)
    _open(at, f"pl_view_{WILLIAMS_NYJ}", "Receiving usage")
    assert _html(at).count("not recorded before 2006") == 2 and "0.0%" not in _html(at)


def test_a_snapshot_from_before_these_datasets_shows_messages(run_app, published, tmp_path):
    import json
    import shutil
    older = tmp_path / "older"
    shutil.copytree(published, older)
    m = json.loads((older / "manifest.json").read_text())
    gone = ("passing_zones", "splits", "receiver_usage", "similar_seasons", "games")
    m["files"] = {k: v for k, v in m["files"].items() if k.split("/")[0] not in gone}
    (older / "manifest.json").write_text(json.dumps(m))
    at = run_app("views/player.py", {"player": WILLIAMS_LAC}, snapshot_from=older)
    assert "aren't in the data loaded here yet" in _infos(at)
    for view in ["Situations", "Receiving usage", "Similar seasons"]:
        _open(at, f"pl_view_{WILLIAMS_LAC}", view)
        assert "in the data loaded here yet" in _infos(at)
    at = run_app("views/teams.py", {"team": "KC"}, snapshot_from=older)
    assert not _errors(at) and "isn't in the data loaded here yet" in _infos(at)


def test_team_games_link_to_the_game_page_with_the_team_score_first(run_app, monkeypatch):
    def with_playoff():
        data = _warehouse()
        final = {**data["games"].iloc[-1].to_dict(), "GAME_ID": "2026_22_KC_BUF", "WEEK": 22, "SEASON_TYPE": "POST",
                 "GAME_TYPE": "SB", "GAMEDAY": pd.Timestamp("2027-02-14"), "HOME_TEAM": "BUF", "AWAY_TEAM": "KC",
                 "HOME_SCORE": 20, "AWAY_SCORE": 23, "OVERTIME": True, "SEASON": 2026, "HAS_PLAYS": False}
        data["games"] = pd.concat([data["games"], pd.DataFrame([final])], ignore_index=True)
        return data
    monkeypatch.setattr("test_app._warehouse", with_playoff)
    at = run_app("views/teams.py", {"team": "KC", "season": "2026"})
    assert not _errors(at), _errors(at)
    html = _html(at)
    assert html.count('href="games?game=2026_') == 15
    assert ">Super Bowl</a>" in html and "vs Buffalo Bills" in html and "23–20 OT" in html
    assert "1–0 in the playoffs" in _captions(at) and "no play-by-play" in _captions(at)
    assert "q:splits" not in " ".join(EXECUTED)
    _open(at, "tm_view_KC", "Situations")
    _open(at, "sit_side_KC", "defence")
    assert "below the league is better" in _captions(at)


def test_a_season_before_the_team_existed_says_so(run_app, monkeypatch):
    def expansion():
        data = _warehouse()
        t = data["team_games"]
        data["team_games"] = t[~((t["TEAM"] == "KC") & (t["SEASON"] == 2025))]
        return data
    monkeypatch.setattr("test_app._warehouse", expansion)
    at = run_app("views/teams.py", {"team": "KC", "season": "2025"})
    assert not _errors(at), _errors(at)
    assert "No Kansas City Chiefs games in 2025" in _infos(at)
