"""Season, Matchups and Draft: the logic in seasonhub.py, and the pages against the fake warehouse."""

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fake_extras import CORNER, KICKER, RUSHER
from test_app import (ALLEN, _errors, _fake_db, _html, _pane, _words, published, run_app)  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import seasonhub as hub  # noqa: E402

SEASON, MATCHUP, DRAFT = "views/season.py", "views/matchup.py", "views/draft.py"
GAME = "2026_15_KC_BUF"


def _box(at, label):
    return next(b for b in at.selectbox if b.label == label)


# --- standings ---------------------------------------------------------------------------

def _team_season(team, won, lost, diff=0, division="AFC East", div=(3, 3), conf=(6, 6)):
    return {"season": 2020, "team": team, "conference": division[:3], "division": division, "wins": won, "losses": lost, "ties": 0,
            "win_pct": won / (won + lost), "points_for": 300 + diff, "points_against": 300, "home_wins": 4, "home_losses": 4,
            "home_ties": 0, "division_wins": div[0], "division_losses": div[1], "division_ties": 0, "conference_wins": conf[0],
            "conference_losses": conf[1], "conference_ties": 0, "is_complete": True, "playoff_result": "Missed playoffs"}


def _game(home, away, hs, as_, kind="REG", season=2020, week=1, ot=False):
    return {"game_id": f"{season}_{week:02d}_{away}_{home}", "season": season, "week": week, "season_type": "REG" if kind == "REG" else "POST",
            "game_type": kind, "gameday": pd.Timestamp(f"{season}-09-01") + pd.Timedelta(weeks=int(week)), "home_team": home,
            "away_team": away, "home_score": hs, "away_score": as_, "overtime": ot, "has_plays": True}


def test_standings_break_ties_by_the_games_between_the_teams_before_anything_else():
    rows = pd.DataFrame([_team_season("A", 9, 7, diff=150, div=(5, 1)), _team_season("B", 9, 7), _team_season("C", 12, 4)])
    games = pd.DataFrame([_game("A", "B", 10, 20), _game("B", "A", 17, 14, week=9), _game("C", "B", 40, 0, week=3)])
    s = hub.standings(rows, games, 2020)
    assert list(s["team"]) == ["C", "B", "A"]  # B swept A; losing to C doesn't count between the two
    split = pd.DataFrame([_game("A", "B", 10, 20), _game("B", "A", 14, 17, week=9)])
    assert list(hub.standings(rows, split, 2020)["team"]) == ["C", "A", "B"]  # then division record


def test_a_tie_is_half_a_win_and_shows_in_the_record():
    assert hub.record(8, 5, 1) == "8–5–1" and hub.record(8, 6, 0) == "8–6"
    assert hub._share(8, 5, 1) == pytest.approx(8.5 / 14) and hub._share(0, 0, 0) == 0


@pytest.mark.parametrize("season, name", [(2024, "Super Bowl LIX"), (2015, "Super Bowl 50"), (1999, "Super Bowl XXXIV"),
                                          (2008, "Super Bowl XLIII"), (2025, "Super Bowl LX")])
def test_super_bowls_carry_their_own_number(season, name):
    assert hub.super_bowl_name(season) == name


def test_the_bracket_lines_each_game_up_with_the_one_it_led_to():
    conf = dict.fromkeys("ABCDEF", "AFC") | dict.fromkeys("UVWXYZ", "NFC")
    p = hub.playoffs(2020, pd.DataFrame([
        _game("E", "F", 3, 7, "WC", week=18), _game("C", "D", 21, 0, "WC", week=18),
        _game("A", "C", 10, 30, "DIV", week=19), _game("B", "F", 20, 10, "DIV", week=19),
        _game("B", "C", 14, 21, "CON", week=20), _game("U", "V", 9, 6, "CON", week=20),
        _game("C", "U", 20, 26, "SB", week=21, ot=True)]), pd.DataFrame())
    rounds = hub.bracket(p, conf)
    # the final is C, U; the conference game is C at B, so C's divisional game is on top, and its wild card game above that
    assert [g["home_team"] for g in rounds["DIV"]["AFC"]] == ["A", "B"]
    assert [g["home_team"] for g in rounds["WC"]["AFC"]] == ["C", "E"]
    c = hub.champion(p)
    assert (c["team"], c["loser"], c["score"], c["overtime"]) == ("U", "C", "26–20", True)
    assert hub.champion(p[p["game_type"] != "SB"]) is None


def test_a_running_season_says_how_far_it_has_got():
    games = pd.DataFrame([_game("A", "B", 1, 0, week=w) for w in (1, 2)])
    ahead = pd.DataFrame([{"season": 2020, "week": 2}, {"season": 2020, "week": 3}])
    assert hub.progress(2020, games, ahead) == "week 1, and 1 of 2 games of week 2"
    assert hub.progress(2020, games, pd.DataFrame()) == "week 2"


def test_leaders_say_how_many_more_are_level_with_the_last_shown():
    rows = [{"player_id": f"00-000000{i}", "player_name": f"P{i}", "position": "DE", "season": 2024, "week": 1, "season_type": "REG",
             "game_id": "g", "team": "KC", "opponent": "BUF", "sacks": s} for i, s in enumerate([3.0, 2.0, 1.0, 1.0, 1.0, 0.5])]
    games = pd.DataFrame(rows).assign(tackles=0, interceptions=0, passes_defended=0, forced_fumbles=0)
    d, stat, level = hub.leaders("DEF", "sacks", 2024, games, n=3)
    assert list(d["player_name"]) == ["P0", "P1", "P2"] and level == 2 and stat.key == "sacks"
    assert hub.leaders("DEF", "sacks", 2024, games, n=5)[2] == 0


def test_season_defaults_to_the_running_one_and_does_not_name_a_champion(run_app):
    at = run_app(SEASON)
    assert not _errors(at), _errors(at)
    words = _words(at)
    assert "still being played: through week 14" in words
    assert "Best record so far Buffalo Bills 12–2 so far" in words
    assert "Champion" not in words and "Playoffs Make graphic" not in words
    assert "The 2026 awards aren't decided yet" in words and 'href="awards"' in _html(at)
    assert "not a list of division winners or playoff seeds" in words


def test_season_lists_every_season_loaded_and_only_those(run_app):
    at = run_app(SEASON, params={"season": "2025"})
    assert _box(at, "Season").options == ["2026", "2025"] and _box(at, "Season").value == 2025
    _box(at, "Season").set_value(2026).run()
    assert at.query_params["season"] == ["2026"] and not _errors(at)


def test_finished_season_shows_standings_leaders_and_awards_with_links(run_app):
    at = run_app(SEASON, params={"season": "2025"})
    assert not _errors(at), _errors(at)
    words, html = _words(at), _html(at)
    assert "finished season" in words and "San Diego Chargers" in words  # the name of that year
    afc = _pane(at, "AFC standings")
    assert re.search(r"AFC East Buffalo Bills 15–2 0\.882 400 300 \+100 7–1 4–2 7–5 Champion New York Jets 14–3", afc)
    assert re.search(r"Pass yards Josh Allen BUF 17 4,\d{3}|Pass yards Josh Allen BUF 17 4300", _pane(at, "Passing yards"))
    assert "Max Rusher BUF 17 8.5" in _pane(at, "Sacks")
    for link in (f"player?player={ALLEN}&amp;season=2025", f"defenders?player={RUSHER}&amp;season=2025", f"kickers?player={KICKER}&amp;season=2025",
                 "teams?team=BUF&amp;season=2025", "studio?src=season&amp;season=2025",
                 "studio?src=finder&amp;who=DEF&amp;level=season&amp;from=2025&amp;to=2025&amp;sort=sacks"):
        assert link in html, link
    awards = _pane(at, "Award winners")
    assert "Josh Allen Most Valuable Player QB Buffalo Bills" in awards
    assert "Max Rusher Defensive Player of the Year" in awards


def test_a_game_without_player_stats_is_named_under_the_leaders(run_app, monkeypatch):
    import test_app
    real = test_app._warehouse

    def gap():
        data = real()
        g = data["games"].copy()
        g.loc[g["GAME_ID"] == g.loc[g["SEASON"] == 2025, "GAME_ID"].iloc[0], "HAS_PLAYS"] = False
        return data | {"games": g}
    assert "Missing:" not in _words(run_app(SEASON, params={"season": "2025"}))
    monkeypatch.setattr(test_app, "_warehouse", gap)
    at = run_app(SEASON, params={"season": "2025"})
    assert not _errors(at) and re.search(r"Missing: the source has no player stats for week 1, \w+ at \w+\.", _words(at))


@pytest.mark.parametrize("value", ["1998", "abc", "²⁰²⁵", "", "<script>"])
def test_an_unknown_season_falls_back_to_the_latest(run_app, value):
    at = run_app(SEASON, params={"season": value})
    assert not _errors(at) and _box(at, "Season").value == 2026
    assert "<script>" not in _html(at)


# --- matchups ----------------------------------------------------------------------------

def _profile(**ranks):
    """32 teams, all in the middle but for the ranks given as team__side_key=rank."""
    teams = ["A", "B", *(f"T{i}" for i in range(30))]
    cols = {f"{s}_{m.key}{r}": 16.0 for m in hub.MEASURES for s in ("off", "def") for r in ("", "_rank")}
    p = pd.DataFrame(cols, index=teams)
    for k, v in ranks.items():
        team, col = k.split("__")
        p.at[team, f"{col}_rank"] = v
    return p


def test_an_edge_needs_a_strength_a_weakness_and_a_wide_gap():
    found = hub.edges(_profile(A__off_pass_epa=3, B__def_pass_epa=28), "A", "B")
    assert len(found) == 1 and found[0]["gap"] == 25
    assert found[0]["best"] == {"team": "A", "what": "passing", "rank": 3}
    assert found[0]["worst"] == {"team": "B", "what": "pass defence", "rank": 28}
    stop = hub.edges(_profile(A__off_rush_epa=30, B__def_rush_epa=1), "A", "B")
    assert stop[0]["best"] == {"team": "B", "what": "run defence", "rank": 1}  # a defence can hold the edge
    assert hub.edges(_profile(A__off_pass_epa=8, B__def_pass_epa=17), "A", "B") == []   # nine places
    assert hub.edges(_profile(A__off_pass_epa=1, B__def_pass_epa=14), "A", "B") == []   # both good
    assert hub.edges(_profile(A__off_points=1, B__def_points=32), "A", "B") == []       # not an edge measure


def test_team_profile_adds_up_and_ranks_the_right_way_round():
    def row(team, opp, pass_epa, turnovers, gid):
        return {"team": team, "opponent": opp, "game_id": gid, "season": 2026, "season_type": "REG", "plays": 50, "success_rate": 0.5,
                "pass_epa": pass_epa, "rush_epa": 1.0, "pass_attempts": 30.0, "rush_attempts": 20.0, "total_yards": 300.0,
                "turnovers": turnovers, "total_epa": pass_epa + 1}
    tg = pd.DataFrame([row("A", "B", 9.0, 0, "g1"), row("B", "A", -3.0, 3, "g1"), row("A", "C", 3.0, 2, "g2"), row("C", "A", 6.0, 1, "g2")])
    pg = pd.DataFrame([{"game_id": g, "team": t, "season_type": "REG", "sacks": s, "dropbacks": 30.0}
                       for g, t, s in (("g1", "A", 1), ("g1", "B", 6), ("g2", "A", 2), ("g2", "C", 0))])
    games = pd.DataFrame([_game("A", "B", 30, 10, season=2026), _game("C", "A", 20, 14, season=2026)])
    p = hub.team_profile(tg, pg, games, 2026)
    assert p.at["A", "off_pass_epa"] == pytest.approx(12 / 60) and p.at["A", "def_pass_epa"] == pytest.approx(3 / 60)
    assert p.at["A", "off_points"] == 22 and p.at["A", "def_points"] == 15
    assert p.at["A", "off_sack"] == pytest.approx(3 / 60) and p.at["A", "def_sack"] == pytest.approx(6 / 60)
    assert p.at["A", "def_turnovers"] == 2  # forced, a game
    assert p.at["B", "off_sack_rank"] == 3 and p.at["B", "off_turnovers_rank"] == 3  # most sacked and most careless is last
    assert p.at["A", "def_sack_rank"] == 1 and p.at["A", "def_turnovers_rank"] == 1  # and forcing them is first
    assert p.at["B", "def_pass_epa_rank"] == 3  # allowed the most


def test_kickoffs_read_as_times_or_say_they_are_not_set():
    assert hub.kickoff("13:00:00") == "1:00 pm ET" and hub.kickoff("09:30:00") == "9:30 am ET"
    assert hub.kickoff("00:15") == "12:15 am ET" and hub.kickoff("12:00") == "12:00 pm ET"
    assert hub.kickoff(None) == hub.kickoff(np.nan) == hub.kickoff("TBD") == "time to be set"


def _report(**kw):
    base = {"season": 2026, "week": 15, "team": "KC", "player_id": "x", "player_name": "P", "position": "QB", "injury": "Knee",
            "status": None, "practice_status": "Did Not Participate In Practice"}
    return base | kw


def test_injury_list_tells_a_missing_report_from_a_clean_one():
    r = pd.DataFrame([_report(), _report(player_name="Rested", injury="Not injury related - resting player"),
                      _report(team="BUF", player_name="Q", status="Questionable"), _report(team="BUF", player_name="O", status="Out")])
    assert hub.injury_list(r, 2026, 16, "KC")[0] == "none"      # the report is for another week
    assert hub.injury_list(r, 2026, 15, "DAL")[0] == "none"
    assert hub.injury_list(r.iloc[0:0], 2026, 15, "KC")[0] == "none"
    state, d = hub.injury_list(r, 2026, 15, "KC")
    assert state == "practice" and list(d["player_name"]) == ["P"]
    state, d = hub.injury_list(r, 2026, 15, "BUF")
    assert state == "statuses" and list(d["player_name"]) == ["O", "Q"]


def test_matchups_opens_on_the_next_week_and_links_every_game(run_app):
    at = run_app(MATCHUP)
    assert not _errors(at), _errors(at)
    assert _box(at, "Week or round").options == ["Week 15", "Week 16"]
    html, words = _html(at), _words(at)
    assert "matchups?game=2026_15_KC_BUF" in html and "matchups?game=2026_15_DAL_NYG" in html and "2026_16_BUF_NYJ" not in html
    assert "Sunday 20 December" in words and "1:00 pm ET · Test Field" in words
    _box(at, "Week or round").set_value(16).run()
    assert "matchups?game=2026_16_BUF_NYJ" in _html(at) and at.query_params["week"] == ["16"]


def test_preview_compares_and_never_predicts(run_app):
    at = run_app(MATCHUP, params={"game": GAME.lower()})
    assert not _errors(at), _errors(at)
    words, html = _words(at), _html(at)
    assert at.title[0].value == "Chiefs at Bills"
    assert "doesn't predict who wins" in words and "not as a chance of winning" in words
    assert not re.search(r"\b(favou?rites?|spread|odds|will win|win probability)\b", words, re.I)
    assert f"studio?src=matchup&amp;game={GAME}" in html
    two = _pane(at, "The two teams")
    assert "Kansas City Chiefs 10–4" in two and "Buffalo Bills 12–2" in two and "7 days" in two and "10 days" in two
    assert "Chiefs with the ball" in words and "Bills with the ball" in words
    # the report: a status with its injury, the full-practice player left out
    assert "Lee Corner CB Out Ankle" in _pane(at, "Chiefs injuries")
    bills = _pane(at, "Bills injuries")
    assert "Josh Allen QB Questionable Shoulder" in bills and "Max Rusher" not in bills
    assert f"defenders?player={CORNER}" in html and f"player?player={ALLEN}" in html


def test_preview_links_the_past_meetings(run_app):
    at = run_app(MATCHUP, params={"game": GAME})
    past = _pane(at, "Previous meetings")
    assert re.search(r"(have won \d+ of \d+|wins each in \d+ meetings)", past)
    ids = re.findall(r'games\?game=([^"&]+)', "".join(m.value for m in at.markdown))
    both = [i for i in ids if set(i.split("_")[2:]) == {"KC", "BUF"}]
    assert len(both) >= 2
    assert "last 5 games" in _pane(at, "Bills lately")


def test_injuries_for_a_later_week_say_the_report_is_not_out(run_app):
    at = run_app(MATCHUP, params={"game": "2026_16_BUF_NYJ"})
    assert not _errors(at)
    pane = _pane(at, "Bills injuries")
    assert "isn't out yet" in pane and "Josh Allen" not in pane


def test_a_played_game_points_to_its_page_and_an_unknown_one_to_the_list(run_app):
    probe = run_app("views/games.py")
    played = re.search(r"games\?game=(2026_14_[A-Z]+_[A-Z]+)", _html(probe))[1]
    at = run_app(MATCHUP, params={"game": played})
    assert not _errors(at) and "has been played" in _words(at) and f"games?game={played}" in _html(at)
    at = run_app(MATCHUP, params={"game": "<b>²"})
    assert not _errors(at) and [w.value for w in at.warning] == ["No game to come with that id. Pick one from the list below."]
    assert "matchups?game=2026_15_KC_BUF" in _html(at)


# --- draft -------------------------------------------------------------------------------

def _picks(rows):
    base = {"round": 1, "team": "KC", "player_id": None, "position": "QB", "college": "", "hall_of_fame": False, "all_pros": 0,
            "pro_bowls": 0, "seasons_started": 0, "games": 10.0, "career_value": 10.0, "slot_value": 5.0}
    return pd.DataFrame([base | r for r in rows])


def test_draft_values_count_a_player_who_never_played_as_zero_and_leave_a_new_class_blank():
    d = hub.draft_table(_picks([
        {"season": 2020, "pick": 1, "player_name": "Good", "career_value": 40.0, "slot_value": 30.0},
        {"season": 2020, "pick": 2, "player_name": "Never", "career_value": None, "games": None, "slot_value": 25.0},
        {"season": 2026, "pick": 1, "player_name": "Rookie", "career_value": 0.0, "slot_value": None},
        {"season": 2026, "pick": 2, "player_name": "Waiting", "career_value": None, "games": None, "slot_value": None}]))
    assert list(d["over"].iloc[:2]) == [10, -25] and d["over"].iloc[2:].isna().all()
    assert list(d["value_text"]) == ["40", "never played", "–", "no games yet"]  # a zero before any value exists isn't one


def test_franchises_judge_only_classes_with_an_expectation():
    d = hub.draft_table(_picks([
        {"season": 2020, "pick": 1, "team": "KC", "player_name": "A", "career_value": 40.0, "slot_value": 30.0},
        {"season": 2021, "pick": 9, "team": "KC", "player_name": "B", "career_value": 8.0, "slot_value": 10.0},
        {"season": 2021, "pick": 2, "team": "BUF", "player_name": "C", "career_value": 9.0, "slot_value": 20.0},
        {"season": 2026, "pick": 3, "team": "KC", "player_name": "D", "career_value": 0.0, "slot_value": None}]))
    f = hub.franchises(d, 2020, 2026)
    assert list(f.index) == ["KC", "BUF"] and f.at["KC", "picks"] == 3 and f.at["KC", "judged"] == 2
    assert f.at["KC", "over_pick"] == pytest.approx(4) and f.at["KC", "best"] == "A 2020"
    assert hub.franchises(d, 2021, 2021).at["KC", "over_pick"] == pytest.approx(-2)
    k = hub.classes(d, "KC", 2020, 2026)
    assert list(k["season"]) == [2026, 2021, 2020] and k.iloc[0]["best"] == "too early" and np.isnan(k.iloc[0]["value"])


def test_player_page_follows_the_position_and_only_links_what_is_there():
    known = {"player": {"a", "b"}, "defenders": {"b", "c"}, "kickers": {"k"}}
    assert hub.player_page("b", "DE", known) == "defenders" and hub.player_page("b", "TE", known) == "player"
    assert hub.player_page("c", "WR", known) == "defenders" and hub.player_page("k", "K", known) == "kickers"
    known |= {"punters": {"p", "k"}, "returners": {"r", "a"}}
    assert hub.player_page("p", "P", known) == "punters" and hub.player_page("k", "K", known) == "kickers"
    assert hub.player_page("r", "KR", known) == "returners" and hub.player_page("a", "WR", known) == "player" and hub.player_page("r", "WR", known) == "returners"
    assert hub.player_page("zz", "QB", known) is None and hub.player_page(None, "QB", known) is None


def test_draft_lists_every_class_since_the_first_and_reaches_every_round(run_app):
    at = run_app(DRAFT, params={"season": "2018"})
    assert not _errors(at), _errors(at)
    assert _box(at, "Class").options == ["2026", "2025", "2018", "1985"] and _box(at, "Round").options == ["1", "2"]
    assert "Rookie 2018 1 1 DE New York Jets State 59 49 +10" in _pane(at, "Round 1")
    first = _pane(at, "Round 1")
    assert "never played 43 -43" in first.replace("−", "-") and "Rookie 2018 40" not in first
    assert "studio?src=draft&amp;season=2018" in _html(at)
    _box(at, "Round").set_value(2).run()
    assert "Rookie 2018 40" in _pane(at, "Round 2") and at.query_params["round"] == ["2"]
    _box(at, "Class").set_value(1985).run()
    assert at.query_params["season"] == ["1985"] and "Longest Name-Hyphenated O'Example III" in _words(at)
    assert not _errors(at)


def test_a_new_class_says_too_early_in_words(run_app):
    at = run_app(DRAFT, params={"season": "2026"})
    words = _words(at)
    assert not _errors(at) and "Too early" in words and "Hits" not in words
    pane = _pane(at, "Round 1")
    assert "no games yet" in pane and "Vs expected" not in pane and "never played" not in pane
    at = run_app(DRAFT, params={"season": "2025"})
    assert "Vs expected" not in _pane(at, "Round 1") and "Career value" in _pane(at, "Round 1")


def test_draft_by_team_ranks_franchises_and_keeps_the_span_in_the_address(run_app):
    at = run_app(DRAFT, params={"view": "teams", "from": "1985", "to": "2026"})
    assert not _errors(at), _errors(at)
    assert _box(at, "From class").value == 1985 and _box(at, "To class").value == 2026
    assert "The classes of 2025 and 2026 count as picks but not in any value" in _words(at)
    assert "draft?team=KC&amp;from=1985&amp;to=2026" in _html(at)
    _box(at, "Team").set_value("KC").run()
    assert not _errors(at) and at.query_params["team"] == ["KC"] and at.query_params["from"] == ["1985"]
    assert "Class by class" in _words(at) and "draft?season=2018" in _html(at)
    assert re.search(r"2026 5 – –", _pane(at, "Class by class"))


@pytest.mark.parametrize("params", [{"season": "1979"}, {"season": "²⁰¹⁸", "round": "99"}, {"team": "XXX"}, {"team": "<script>"},
                                    {"view": "teams", "from": "abc", "to": "1900"}, {"team": "KC", "from": "2026", "to": "1985"},
                                    {"team": "HOU"}, {"view": "teams", "from": "2025", "to": "2026"}])
def test_draft_survives_any_address(run_app, params):
    at = run_app(DRAFT, params=params)
    assert not _errors(at), _errors(at)
    assert "<script>" not in _html(at)
    assert at.selectbox  # still a page to use


# --- every page --------------------------------------------------------------------------

@pytest.mark.parametrize("page, says", [(SEASON, "Season records aren't in the data"), (MATCHUP, "The schedule isn't in the data"),
                                        (DRAFT, "Draft picks aren't in the data")])
def test_empty_data_is_a_sentence(run_app, page, says):
    at = run_app(page, empty=True)
    assert not _errors(at), _errors(at)
    assert any(says in i.value for i in at.info)


def test_the_off_season_points_back(run_app, monkeypatch):
    import test_app
    real = test_app._warehouse

    def no_schedule():
        data = real()
        return data | {"upcoming_games": data["upcoming_games"].iloc[0:0]}
    monkeypatch.setattr(test_app, "_warehouse", no_schedule)
    at = run_app(MATCHUP, params={"game": GAME})
    assert not _errors(at) and any("No games to preview" in i.value for i in at.info)
    assert "season?season=2026" in _html(at)


@pytest.mark.parametrize("page, params", [(SEASON, {"season": "2025"}), (MATCHUP, {"game": GAME}), (DRAFT, {"season": "2018"}),
                                          (DRAFT, {"team": "KC"})])
def test_pages_read_the_same_from_the_snapshot(run_app, published, page, params):  # noqa: F811
    live = _words(run_app(page, params=params))
    at = run_app(page, params=params, snapshot_from=published)
    assert not _errors(at), _errors(at)

    def body(words):
        return words[:words.find("Words with a dotted underline")], words[words.find("Source on GitHub"):]
    assert body(_words(at)) == body(live)


def test_win_percentages_round_as_the_nfl_prints_them(run_app, monkeypatch):
    run_app("views/season.py")
    import warehouse
    monkeypatch.setattr(warehouse, "_optional", lambda name: pd.DataFrame({"win_pct": [9 / 16, 5 / 16, 7 / 16, 8 / 17, 1.0]}))
    assert [f"{v:.3f}" for v in warehouse.team_seasons()["win_pct"]] == ["0.563", "0.313", "0.438", "0.471", "1.000"]
