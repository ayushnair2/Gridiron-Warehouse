"""Passing map, situational splits, receiver usage, similar seasons and a team's games."""

import re
import sys
from html import unescape
from pathlib import Path

import pandas as pd
import pytest
from test_app import (ALLEN, EXECUTED, ONE_GAME, TRADED, WILLIAMS_LAC, WILLIAMS_NYJ, _errors, _html, _warehouse,  # noqa: F401
                      published, run_app)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))

import passingmap  # noqa: E402
import situations  # noqa: E402
import theme  # noqa: E402

ALLEN_2026 = {"player": ALLEN, "season": "2026"}


def _text(at):
    """What the page says: its messages and markup without tags or hidden definitions."""
    html = re.sub(r'<span class="gw-tip".*?</span>', "", _html(at))
    return " ".join([unescape(re.sub(r"<[^>]+>", "", html)), *(x.value for x in [*at.info, *at.caption])])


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


def test_zone_leads_with_the_signed_gap_and_empty_zones_claim_nothing():
    cells, _ = passingmap.compare(ZONES, "passer", "P")
    html = passingmap.field_html(cells, "epa")
    assert "<b>+0.10</b><small>vs league</small>" in html and "<b>-0.70</b>" in html and ">+0.20</i>" in html
    assert html.count('>0</i><span class="">throws</span></div></div>') == 10  # no rate printed where nothing was thrown


def test_standout_zones_lead_with_the_gap_and_need_a_sample():
    cells, _ = passingmap.compare(ZONES, "passer", "P")
    assert passingmap.standouts(cells, "epa") == []  # deep left has ten throws: one zone is nothing to compare
    text = passingmap.reading_html(cells, "epa")
    assert "too few to call" in text and "<b>Short left</b>30 throws." in text
    cells.loc[("deep", "left"), "attempts"] = passingmap.CALL_FLOOR
    assert passingmap.standouts(cells, "epa") == [
        ("Strongest zone", "Short left", "0.10 better than the league: +0.20 EPA per throw, on 30 throws"),
        ("Weakest zone", "Deep left", "0.70 worse than the league: -0.50 EPA per throw, on 25 throws")]
    for m in ("epa", "cmp"):
        assert passingmap.reading_html(cells, m).count("picked from zones with at least 25 throws") == 2
    assert "with at least 25 targets" in passingmap.reading_html(cells, "epa", "target")
    share = passingmap.reading_html(cells, "share")  # every zone counts there, so no minimum is claimed
    assert share.count("picked from all 12 zones") == 2 and "at least" not in share
    cells.loc[("deep", "left"), "epa_diff"] = 0.05  # better than the league, so not a weakness
    assert [h for h, _, _ in passingmap.standouts(cells, "epa")] == ["Strongest zone", "Smallest edge"]


def test_share_counts_every_zone_so_the_least_used_is_never_above_the_league():
    cells, _ = passingmap.compare(ZONES, "passer", "P")
    # nothing thrown short right, where the league throws 20%: the ten-throw floor would have hidden it
    assert passingmap.standouts(cells, "share", "target") == [
        ("Used most, against the league", "Short left", "15.0 points more than the league: 75.0% of targets (30 targets)"),
        ("Used least, against the league", "Short right", "20.0 points less than the league: 0.0% of targets (0 targets)")]
    html = passingmap.field_html(cells, "share")
    assert 'gw-zone few"' not in html and "<b>-20.0</b>" in html and "0.0%</i>" in html
    assert "not shaded" not in passingmap.reading_html(cells, "share")
    assert "Share of targets, against" in passingmap.scale_html("share", "target")
    assert "under 10 targets, not shaded" in passingmap.scale_html("epa", "target")


def test_the_best_and_worst_situations_are_only_called_that_when_they_are():
    def ends(*edges):
        big = pd.DataFrame({"situation": ["1st down", "2nd down"], "edge": edges, "plays": ["40", "50"]})
        return [(label, text) for label, _, text in situations.ends(big, "plays")]
    assert ends(0.1, -0.2) == [("Best situation", "0.100 EPA a play better than the league, on 40 plays"),
                               ("Worst situation", "0.200 EPA a play worse than the league, on 50 plays")]
    assert [label for label, _ in ends(0.1, 0.02)] == ["Best situation", "Smallest edge"]
    assert [label for label, _ in ends(-0.1, -0.02)] == ["Closest to the league", "Worst situation"]


def _log_headers(at):
    table = _html(at).split(">Game log<")[1].split("<table")[1].split("</table>")[0]
    head = re.sub(r'<span class="gw-tip".*?</span>', "", table.split("</thead>")[0])
    return [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", head)], table


def test_the_game_log_shows_every_kind_of_play_the_player_had(run_app, monkeypatch):
    plain, table = _log_headers(run_app("views/player.py", {"player": WILLIAMS_LAC, "season": "2026"}))
    assert "RYds" in plain and not {"Car", "RTD", "Cmp", "PYds"} & set(plain)
    assert 'href="games?game=2026_01" target="_self">W1' in table and "@DAL</a>" in table  # the opponent is part of the link

    def both_ways():
        data = _warehouse()
        g = data["player_games"]
        deebo = (g["PLAYER_ID"] == TRADED) & (g["WEEK"] == 3)  # a receiver who ran and threw once
        g.loc[deebo, ["CARRIES", "RUSHING_YARDS", "RUSHING_TDS", "DROPBACKS", "COMPLETIONS", "PASSING_YARDS", "PASSING_TDS"]] = \
            [6, 53, 2, 1, 1, 24, 1]
        hill = (g["PLAYER_ID"] == ALLEN) & (g["WEEK"] == 3)  # a quarterback who caught passes
        g.loc[hill, ["TARGETS", "RECEPTIONS", "RECEIVING_YARDS", "RECEIVING_TDS"]] = [4, 3, 37, 1]
        back = (g["PLAYER_ID"] == ONE_GAME)
        g.loc[back, ["DROPBACKS", "COMPLETIONS", "PASSING_YARDS", "PASSING_TDS"]] = [1, 1, 19, 1]
        return data
    monkeypatch.setattr("test_app._warehouse", both_ways)
    every = {"Rec", "RYds", "RecTD", "Car", "Rush", "RTD", "Cmp", "INT", "Sk"}
    for player, shown in [(TRADED, ["6", "53", "2", "1/1", "24"]), (ALLEN, ["3/4", "37"]), (ONE_GAME, ["1/1", "19"])]:
        at = run_app("views/player.py", {"player": player, "season": "2026"})
        assert not _errors(at), _errors(at)
        heads, table = _log_headers(at)
        assert every <= set(heads), (player, heads)
        row = next(r for r in table.split("<tr") if ("W1\xa0" if player == ONE_GAME else "W3\xa0") in r)
        values = re.findall(r">([^<>]+)</td>", row)
        assert all(v in values for v in shown), (player, values)


@pytest.mark.parametrize("season", ["²", "9" * 5000, "x", "1901"])
def test_a_season_that_is_not_one_falls_back_to_the_latest(run_app, season):
    at = run_app("views/player.py", {"player": ALLEN, "season": season})
    assert not _errors(at) and next(b for b in at.selectbox if b.label == "Season").value == 2026
    at = run_app("views/teams.py", {"team": "KC", "season": season})
    assert not _errors(at) and next(b for b in at.selectbox if b.label == "Season").value == 2026
    assert not _errors(run_app("views/teams.py", {"season": season}))


def test_the_open_view_is_in_the_url(run_app):
    at = run_app("views/player.py", {"player": WILLIAMS_LAC, "season": "2026", "view": "usage"})
    assert not _errors(at) and at.segmented_control(key=f"pl_view_{WILLIAMS_LAC}").value == "Usage"
    _open(at, f"pl_view_{WILLIAMS_LAC}", "Similar")
    assert at.query_params["view"] == ["similar"]
    _open(at, f"pl_view_{WILLIAMS_LAC}", "Target map")
    assert "view" not in at.query_params  # what the page opens on needs no name
    at = run_app("views/teams.py", {"team": "KC", "view": "situations"})
    assert at.segmented_control(key="tm_view_KC").value == "Situations"
    assert run_app("views/player.py", {"player": ALLEN, "view": "<b>"}).segmented_control(key=f"pl_view_{ALLEN}").value == "Passing map"


def test_a_finished_season_is_not_called_so_far(run_app):
    now, then = (_text(run_app("views/player.py", {"player": ALLEN, "season": y})) for y in ("2026", "2025"))
    assert "Season so far" in now and "Season so far" not in then and "Week by week" in then


def test_the_picker_names_a_team_only_to_tell_namesakes_apart(run_app):
    options = run_app("views/player.py", {"player": ALLEN, "season": "2025"}).selectbox(key="player_search").options
    assert "Josh Allen · QB" in options
    assert {"Mike Williams · WR · last with LAC 2026", "Mike Williams · WR · last with NYJ 2026"} <= set(options)


def test_player_and_compare_open_with_places_to_start(run_app):
    at = run_app("views/player.py")
    assert not _errors(at) and _html(at).count('href="player?player=') == 3  # one a position in the fake league
    at = run_app("views/compare.py")
    links = re.findall(r'href="(compare\?[^"]+)"', _html(at))
    assert len(links) == 3 and all("2026" in x for x in links)


@pytest.mark.parametrize("p, says", [
    (f"{ALLEN}:2026,{ALLEN}:2025", "Josh Allen 2025 leads in total EPA (110.0) and per dropback (+0.150)."),
    ("RB0:2026,RB1:2026", None)])
def test_compare_opens_with_a_verdict_that_matches_the_table(run_app, p, says):
    at = run_app("views/compare.py", {"p": p})
    assert not _errors(at), _errors(at)
    verdict = unescape(re.search(r'class="gw-answer">([^<]+)<', _html(at)).group(1))
    assert says is None or verdict == says
    for label in ("Total EPA", "EPA / dropback" if says else "EPA / carry"):
        row = next(r for r in _html(at).split("Side by side")[1].split("<tr") if f">{label}<" in r)
        assert re.search(r"▸([+-]?[\d.]+)", row).group(1) in verdict


def _old_league():
    """2025 as an old season: Kansas City under a former code, with one game the source has no plays for."""
    data = _warehouse()
    g = data["games"]
    first = g[(g["SEASON"] == 2025) & ((g["HOME_TEAM"] == "KC") | (g["AWAY_TEAM"] == "KC"))].iloc[0]
    g.loc[g["GAME_ID"] == first["GAME_ID"], ["HAS_PLAYS", "HOME_SCORE", "AWAY_SCORE"]] = [False, 17, 17]
    t = data["team_games"]
    data["team_games"] = t = t[t["GAME_ID"] != first["GAME_ID"]].reset_index(drop=True)
    t["GAME_ID"] = [i.replace("KC", "KCX") if s == 2025 else i for i, s in zip(t["GAME_ID"], t["SEASON"])]
    return data


def test_a_team_has_its_record_and_says_when_a_game_is_missing(run_app, monkeypatch):
    monkeypatch.setattr("test_app._warehouse", _old_league)
    at = run_app("views/teams.py", {"team": "KC", "season": "2025"})
    assert not _errors(at), _errors(at)
    g = _old_league()["games"]
    g = g[(g["SEASON"] == 2025) & ((g["HOME_TEAM"] == "KC") | (g["AWAY_TEAM"] == "KC"))]
    home = int((g["HOME_TEAM"] == "KC").sum() - (g.iloc[0]["HOME_TEAM"] == "KC"))  # the home side wins 24-20, bar one tie
    assert f"{home}–{16 - home}–1 · 16 games in the data, 1 game missing from the source" in _text(at)
    assert "missing" not in _text(run_app("views/teams.py", {"team": "KC", "season": "2026"}))
    at = run_app("views/teams.py", {"season": "2025"})
    assert "16*" in _html(at) and "1 game missing from the source for the " in _text(at) and "Kansas City Chiefs" in _text(at)
    chart = str((at.get("vega_lite_chart") or at.get("arrow_vega_lite_chart"))[0].proto)
    assert "code" in chart


def test_split_bars_point_right_for_better_and_leave_out_small_samples():
    t = pd.DataFrame({"situation": ["1st down", "2nd down", "Overtime"], "plays": [40, 29, 50],
                      "epa_play": [0.1, 0.2, 0.3], "epa_play_diff": [-0.05, 0.4, 0.02], "success": 50.0, "success_diff": 1.0,
                      "cmp": float("nan"), "cmp_diff": float("nan")},
                     index=pd.MultiIndex.from_tuples([("down", "1"), ("down", "2"), ("quarter", "OT")]))
    rows, bold = situations.grouped(t, better=-1)  # a defence that allowed less than the league did better
    assert rows["situation"].tolist() == ["Down", "1st down", "2nd down", "Quarter", "Overtime"]
    assert bold["situation"].tolist() == [True, False, False, True, False]
    assert rows["edge"].iloc[1] == 0.05 and rows["edge"].iloc[4] == -0.02 and rows["edge"].isna().sum() == 3
    assert rows["plays"].iloc[2] == "29*" and rows["epa_play_diff"].iloc[2] == "+0.400"


def test_compare_marks_the_best_of_each_row_with_more_than_weight(run_app):
    at = run_app("views/compare.py", {"pos": "QB", "p": f"{ALLEN}:2026,{ALLEN}:2025,QB1:2026"})
    assert not _errors(at), _errors(at)
    row = next(r for r in _html(at).split("<tr") if ">Pass yards<" in r)
    assert "<b>▸4,300</b>" in row and row.count("▸") == 1
    assert "lower is better" in _text(at) and _html(at).count('class="gw-peers') == 3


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
    assert html.count('class="gw-zone"') == 12 and "Scrimmage" in html and 'aria-label="Behind the line, left"' in html
    assert "2 more had no recorded zone" in _text(at)
    ran = " ".join(EXECUTED)
    assert "q:passing_zones" in ran
    assert not any(f"q:{name}" in ran for name in ["splits", "receiver_usage", "similar_seasons"])
    _open(at, f"pl_shade_{ALLEN}", "share")
    assert "not better or worse" in _text(at)


def test_receiver_zones_under_the_floor_are_not_shaded(run_app):
    at = run_app("views/player.py", {"player": WILLIAMS_LAC})
    assert _html(at).count('class="gw-zone few"') == 12  # six throws in each fake zone
    assert "not shaded" in _html(at)


def test_player_splits_show_plays_and_the_league_gap(run_app):
    at = _open(run_app("views/player.py", ALLEN_2026), f"pl_view_{ALLEN}", "Situations")
    html = _html(at)
    assert "3rd down" in html and "Behind by 9+" in html and "+0.000" in html
    assert "Small samples are noisy" in _text(at) and "* under 30 dropbacks" not in _text(at) and "League = all dropbacks" in _text(at)


def test_receiving_usage_ranks_only_qualified_players(run_app):
    at = _open(run_app("views/player.py", {"player": WILLIAMS_LAC}), f"pl_view_{WILLIAMS_LAC}", "Usage")
    html = _html(at)
    share = next(t for t in html.split('class="gw-tile"') if ">Target share<" in t)
    assert "18.0%" in share and re.search(r"<b>\d+(st|nd|rd|th)</b> of \d+ WRs", share)
    at = _open(run_app("views/player.py", {"player": ONE_GAME}), f"pl_view_{ONE_GAME}", "Usage")
    assert "No ranks: this season is below the qualifier" in _text(at)


def test_similar_seasons_link_to_each_player_season_and_explain_the_method(run_app):
    at = _open(run_app("views/player.py", ALLEN_2026), f"pl_view_{ALLEN}", "Similar")
    html = _html(at)
    assert 'href="player?player=QB0&amp;season=2026"' in html and "Passer 0 2026" in html
    assert "in progress" in _text(at)
    assert at.expander[0].label == "How seasons are matched"
    at = _open(run_app("views/player.py", {"player": ONE_GAME}), f"pl_view_{ONE_GAME}", "Similar")
    assert "Only qualified seasons are matched" in _text(at)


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
    assert at.segmented_control(key=f"pl_view_{WILLIAMS_NYJ}").options[-1] == "Target map"  # nothing there, so last
    _open(at, f"pl_view_{WILLIAMS_NYJ}", "Target map")
    assert "not recorded before 2006" in _text(at) and 'class="gw-zone' not in _html(at)
    _open(at, f"pl_view_{WILLIAMS_NYJ}", "Usage")
    assert _html(at).count('gw-tile-sub">not recorded before 2006') == 2 and not re.search(r"\b0\.0%", _text(at))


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
    assert "aren't in the data loaded here yet" in _text(at)
    for view in ["Situations", "Usage", "Similar"]:
        _open(at, f"pl_view_{WILLIAMS_LAC}", view)
        assert "in the data loaded here yet" in _text(at)
    at = run_app("views/teams.py", {"team": "KC"}, snapshot_from=older)
    assert not _errors(at) and "isn't in the data loaded here yet" in _text(at)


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
    assert ">Super Bowl</a>" in html and "vs Bills" in html and "23–20 OT" in html
    assert "1–0 in the playoffs" in _text(at) and "no play-by-play" in _text(at)
    assert "q:splits" not in " ".join(EXECUTED)
    _open(at, "tm_view_KC", "Situations")
    _open(at, "sit_side_KC", "defence")
    assert "below the league is better" in _text(at)


def test_a_season_before_the_team_existed_says_so(run_app, monkeypatch):
    def expansion():
        data = _warehouse()
        t = data["team_games"]
        data["team_games"] = t[~((t["TEAM"] == "KC") & (t["SEASON"] == 2025))]
        return data
    monkeypatch.setattr("test_app._warehouse", expansion)
    at = run_app("views/teams.py", {"team": "KC", "season": "2025"})
    assert not _errors(at), _errors(at)
    assert "No Kansas City Chiefs games in 2025" in _text(at)


def test_the_career_row_is_the_stat_finders_career(run_app):
    import finder
    import finderui
    import search
    import warehouse
    at = run_app("views/player.py", {"player": ALLEN, "season": "2026"})
    row = re.findall(r"<tr[^>]*>(?:(?!</tr>).)*?>Career</td>.*?</tr>", _html(at))
    assert len(row) == 1
    total = search.career_totals(warehouse.season_table().query("player_id == @ALLEN"))
    found = finderui.answer(finder.Query(who="QB", level="career", sort="passing_yards", player=ALLEN)).rows.iloc[0]
    assert total["games"] == found["games"] and total["passing_yards"] == pytest.approx(found["passing_yards"])
    assert f"{total['passing_yards']:,.0f}" in row[0]


@pytest.mark.parametrize("as_of, says", [(13, "Through week 13, before this week's games: "), (14, "So far: ")])
def test_the_projection_says_when_the_season_has_moved_past_it(run_app, monkeypatch, as_of, says):
    # the fake season has 14 weeks of games
    monkeypatch.setitem(sys.modules["test_app"].SNAP, "AS_OF_WEEK", as_of)
    words = _text(run_app("views/player.py", {"player": ALLEN, "season": "2026"}))
    assert says in words and ("So far: " in words) == (as_of == 14)
