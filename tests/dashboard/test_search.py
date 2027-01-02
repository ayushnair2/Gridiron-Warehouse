"""Plain-question search: parsing, name resolution and refusals, on a small synthetic league."""

import re
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import metrics  # noqa: E402
import search  # noqa: E402
import teamstats  # noqa: E402

ZERO = {c: 0.0 for c in metrics.COUNT_COLS}


def _p(pid, name, pos, season, team, games=16, team_games=17, **stats):
    return {**ZERO, "player_id": pid, "player_name": name, "position": pos, "season": season,
            "team": team, "teams": team, "last_team": team, "games": games, "team_games": team_games,
            "jersey_number": 1, **stats}


def _qb(pid, name, season, team, yards, att=520, **kw):
    return _p(pid, name, "QB", season, team, dropbacks=att + 30, sacks=kw.pop("sacks", 30),
              completions=int(att * 0.65), passing_yards=yards, passing_tds=kw.pop("tds", 25),
              interceptions=kw.pop("ints", 10), passing_epa=kw.pop("epa", 60.0), **kw)


def _wr(pid, name, pos, season, team, yards, rec=80, **kw):
    return _p(pid, name, pos, season, team, targets=rec + 40, receptions=rec, receiving_yards=yards,
              receiving_tds=kw.pop("tds", 6), receiving_epa=kw.pop("epa", 20.0), **kw)


def _rb(pid, name, season, team, yards, **kw):
    return _p(pid, name, "RB", season, team, carries=kw.pop("carries", 250), rushing_yards=yards,
              rushing_tds=kw.pop("tds", 8), rushing_epa=kw.pop("epa", 5.0), **kw)


ROWS = [
    _qb("JA", "Josh Allen", 2024, "BUF", 3731, epa=150.0, tds=28, receiving_yards=7, receiving_tds=1), _qb("JA", "Josh Allen", 2025, "BUF", 3900, epa=88.7),
    _qb("KA", "Kyle Allen", 2025, "BUF", 120, att=20),  # backup: not qualified
    _wr("DA", "Davis Allen", "TE", 2023, "LA", 300, rec=30), _wr("DA", "Davis Allen", "TE", 2025, "LA", 280, rec=32),
    _wr("KEA", "Keenan Allen", "WR", 2024, "CHI", 744),
    # as in the real 2023 and 2025: several Allens played, more than one qualified
    _qb("JA", "Josh Allen", 2023, "BUF", 4306), _wr("KEA", "Keenan Allen", "WR", 2023, "LAC", 1243),
    _wr("KEA", "Keenan Allen", "WR", 2025, "LAC", 777),
    _qb("PM", "Patrick Mahomes", 2024, "KC", 3928, epa=90.0), _qb("PM", "Patrick Mahomes", 2025, "KC", 3587, epa=75.2),
    _qb("LJ", "Lamar Jackson", 2023, "BAL", 3678, epa=45.4, tds=24, ints=7),
    _qb("LJ", "Lamar Jackson", 2024, "BAL", 4172, epa=155.7, tds=41, ints=4),
    _wr("DJ", "DeSean Jackson", "WR", 2023, "BAL", 500, rec=40),
    _wr("MW1", "Mike Williams", "WR", 2022, "LAC", 895), _wr("MW2", "Mike Williams", "WR", 2022, "NYJ", 300, rec=40),
    _wr("TK", "Travis Kelce", "TE", 2023, "KC", 984, epa=39.6), _wr("TK", "Travis Kelce", "TE", 2024, "KC", 823, epa=30.0),
    _wr("JC", "Ja'Marr Chase", "WR", 2022, "CIN", 1046, epa=20.0, tds=9),
    _wr("JJ", "Justin Jefferson", "WR", 2022, "MIN", 1809, epa=67.9),
    _qb("CJS", "C.J. Stroud", 2023, "HOU", 4108), _wr("ARSB", "Amon-Ra St. Brown", "WR", 2024, "DET", 1263),
    _wr("OBJ", "Odell Beckham Jr.", "WR", 2022, "BAL", 565),
    _rb("SB", "Saquon Barkley", 2023, "NYG", 962), _rb("SB", "Saquon Barkley", 2024, "PHI", 2005, tds=13),
    _rb("DH", "Derrick Henry", 2024, "BAL", 1921, tds=16),
    _qb("JB", "Joe Burrow", 2024, "CIN", 4918, epa=97.2, ints=9),
    _qb("JH", "Justin Herbert", 2024, "LAC", 3870, ints=3, sacks=40),
    _qb("CW", "Caleb Williams", 2024, "CHI", 3541, ints=6, sacks=68),
    _qb("DM", "Drake Maye", 2025, "NE", 4200, epa=120.0),
    _rb("SOLO", "Solo Back", 2025, "NYG", 41, carries=9, tds=1, games=1),
    _wr("GK", "George Kittle", "TE", 2023, "SF", 1020), _wr("CL", "CeeDee Lamb", "WR", 2024, "DAL", 1194, rec=101),
]
SEASONS = metrics.prepare(pd.DataFrame(ROWS))
TEAMS = pd.read_csv(ROOT / "dbt/gridiron/seeds/teams.csv").set_index("team")


def _team_games():
    rows = []
    codes = list(TEAMS.index)
    for season in (2023, 2024, 2025):
        for w in range(1, 18):
            for i in range(0, 32, 2):
                home, away = codes[i], codes[i + 1]
                gid = f"{season}_{w}_{away}_{home}"
                # the alphabet decides strength: earlier codes are better on offence
                for team, opp, sign in [(home, away, 1), (away, home, -1)]:
                    rows.append({"team": team, "game_id": gid, "season": season, "week": w,
                                 "season_type": "REG", "opponent": opp, "plays": 60,
                                 "total_epa": (32 - codes.index(team)) / 4 + sign, "success_rate": 0.45})
    g = pd.DataFrame(rows)
    opp = g[["game_id", "team", "plays", "total_epa", "success_rate"]].rename(columns={
        "team": "opponent", "plays": "def_plays", "total_epa": "def_epa", "success_rate": "def_success_rate"})
    return g.merge(opp, on=["game_id", "opponent"])


GAMES = _team_games()
CTX = search.Context(SEASONS, TEAMS, teamstats.team_seasons(GAMES), (2025, 17))


def ask(q):
    return search.parse(q, CTX)


def interp(a):
    return " | ".join(a.interpretation)


# --- leaders -------------------------------------------------------------------------

def test_most_passing_yards():
    a = ask("most passing yards 2024")
    assert a.kind == "leaders" and a.table.iloc[0]["player_name"] == "Joe Burrow"
    assert a.headline.startswith("Joe Burrow led the league in passing yards in 2024 with 4,918")
    assert "passing yards · 2024 regular season · top 10" in interp(a)


def test_leaders_phrase_without_direction_word():
    assert ask("passing yards leaders 2024").kind == "leaders"


def test_top_n_is_honoured_and_capped():
    assert len(ask("top 3 passing yards 2024").table) == 3
    assert "top 25" in interp(ask("top 30 passing yards 2024"))


def test_position_word_filters_the_leaderboard():
    a = ask("most receiving yards te 2023")
    assert set(a.table["group"]) == {"TE"} and a.table.iloc[0]["player_name"] == "George Kittle"
    assert "led TEs in receiving yards" in a.headline


def test_fewest_uses_qualified_players_only():
    a = ask("fewest interceptions 2024")
    assert a.table["qualified"].all() and a.table.iloc[0]["player_name"] == "Justin Herbert"
    assert "(qualified)" in interp(a)


def test_rate_leaders_are_qualified_only():
    a = ask("epa per dropback 2025")
    assert a.table["qualified"].all() and "Kyle Allen" not in a.table["player_name"].tolist()


@pytest.mark.parametrize("q, fixed", [("pasing yards 2024", "'pasing' read as passing"),
                                      ("most recieving yards 2024", "'recieving' read as receiving"),
                                      ("rushing yrds 2024", None)])
def test_stat_typos_are_corrected_and_shown_or_refused(q, fixed):
    a = ask(q)
    if fixed:
        assert a.kind == "leaders" and fixed in interp(a)
    else:
        assert a.kind != "leaders" or "read" in interp(a)


def test_this_season_and_missing_season_say_which_season():
    a = ask("who led the league in rushing yards this season")
    assert "'this season' read as 2025" in interp(a)
    assert "no season given: using 2025" in interp(ask("most passing yards"))


def test_synonyms_map_to_one_stat():
    assert ask("most catches 2024").table.iloc[0]["player_name"] == "CeeDee Lamb"


def test_sacks_taken_is_a_qb_stat():
    a = ask("most sacks taken 2024")
    assert a.kind == "leaders" and a.table.iloc[0]["player_name"] == "Caleb Williams"


# --- one player ---------------------------------------------------------------------------

def test_player_by_season():
    a = ask("Lamar Jackson EPA by season")
    assert a.kind == "player_seasons" and a.table["season"].tolist() == [2023, 2024]
    assert "best was 2024" in a.headline


def test_player_stat_by_season():
    a = ask("Saquon Barkley rushing yards by season")
    assert a.kind == "player_seasons" and "rushing yards" in a.headline and "2,005" in a.headline


def test_a_career_is_added_up_with_rates_as_totals_over_totals():
    a = ask("Travis Kelce career")
    values = a.table.set_index("stat")["value"]
    assert a.kind == "career" and a.links == {"player": "TK"} and "1,807 receiving yards and 12 receiving TDs in 32 games, 2023–2024" in a.headline
    assert values["Yards / target"] == format(1807 / 240, ".2f") and values["Catch %"] == format(100 * 160 / 240, ".1f")
    a = ask("lamar jackson career passing yards")  # a stat keeps its seasons, after the total
    assert a.kind == "player_seasons" and a.headline.startswith("Lamar Jackson's career: 7,850 passing yards in 32 games") and len(a.table) == 2


def test_careers_are_compared_as_totals():
    a = ask("lamar jackson vs patrick mahomes career")
    assert a.kind == "compare" and a.links == {"players": ["LJ", "PM"], "career": True, "pos": "QB"} and not a.graphic
    assert a.headline.startswith("Lamar Jackson: 7,850 passing yards and 65 passing TDs") and "Patrick Mahomes: 7,515 passing yards" in a.headline
    assert a.table.set_index("stat").loc["Games"].tolist() == ["32", "32"]
    assert "different positions" in ask("lamar jackson vs travis kelce career").headline


def test_a_career_that_began_before_the_data_says_so():
    rows, picks = SEASONS[SEASONS["player_id"] == "LJ"], pd.DataFrame({"player_id": ["LJ"], "season": [1998]})
    assert search.career_gap(rows, picks) == "Lamar Jackson was drafted in 1998, so seasons before 1999 are missing."
    assert search.career_gap(rows, picks.assign(season=2018)) == search.career_gap(rows, None) == ""
    assert "any earlier seasons are missing" in search.career_gap(rows.assign(season=1999), picks.head(0))  # undrafted
    assert search.career_gap(rows.assign(season=1999), picks.assign(season=1999)) == ""


def test_plain_yards_are_the_players_main_ones():
    a = ask("saquon barkley yards by season")
    assert "rushing yards by season: best was 2024 with 2,005" in a.headline and "'yards' read as rushing yards" in interp(a)
    assert "4,172 passing yards" in ask("lamar jackson yards 2024").headline
    assert ask("barkley vs derrick henry yards 2024").headline.startswith("Saquon Barkley leads in rushing yards")
    a = ask("most yards 2024")
    assert a.kind == "ambiguous" and all(ask(q).kind == "leaders" for q, _ in a.readings)
    assert ask("most rb yards 2024").table.iloc[0]["player_name"] == "Saquon Barkley"


@pytest.mark.parametrize("q, used", [("best defense last 2 years", "over 2024–2025 together"), ("worst offense from 2023 to 2024", "over 2023–2024 together"),
                                     ("best team since 2023", "over 2023–2025 together")])
def test_teams_are_ranked_over_several_seasons_together(q, used):
    a = ask(q)
    assert a.kind == "team_rank" and used in a.headline and len(a.table) == 10 and not a.graphic
    t = teamstats.team_seasons(GAMES)
    code, years = a.table.index[0], [int(y) for y in re.findall(r"\d{4}", used)]
    mine = t[(t["team"] == code) & t["season"].between(*years)]
    assert a.table["off_epa_play"].iloc[0] == pytest.approx(mine["epa"].sum() / mine["plays"].sum())


@pytest.mark.parametrize("q, said", [("lamar jackson epa by season since 2024", "I couldn't use 'since 2024'"), ("bills last 3 years", "I couldn't use 'last 3 years'"),
                                     ("josh allen vs patrick mahomes by season", "I couldn't use 'by season'")])
def test_a_span_that_cannot_be_used_opens_the_headline(q, said):
    assert ask(q).headline.startswith(said)


def test_leading_rusher_is_the_most_rushing_yards():
    a = ask("leeding rusher 2024")
    assert a.kind == "leaders" and a.table.iloc[0]["player_name"] == "Saquon Barkley" and "'leeding' read as leading" in interp(a)


@pytest.mark.parametrize("typed, right", [("tackels", "tackles"), ("quater", "quarter"), ("recrod", "record"), ("chifes", "chiefs"), ("touchdwons", "touchdowns")])
def test_a_misspelled_word_is_put_right_and_said(typed, right):
    assert search._respelt(typed, CTX) == (right, [f"'{typed}' read as {right}"])


@pytest.mark.parametrize("word", ["mahomse", "jefferso", "tackles", "burrow", "flurbs", "tds", "yard", "herbret"])
def test_names_known_words_and_far_ones_are_left_alone(word):
    assert search._respelt(word, CTX) == (word, [])


@pytest.mark.parametrize("q", ["most rushes flurbs 2024", "who leads in snorfing", "best wizardry"])
def test_a_ranking_offers_no_players_for_a_word_unlike_a_name(q):
    a = ask(q)
    assert a.kind == "unsupported" and not a.options and "couldn't" in a.headline


def test_a_ranking_still_offers_players_for_a_misspelled_name():
    assert ask("who is patrick mahomse").kind == "unknown_name"


def test_player_season_summary():
    a = ask("Lamar Jackson 2024")
    assert a.kind == "player_season" and "4,172 pass yards" in a.headline and "41 pass TD" in a.headline


def test_a_count_of_one_reads_singular():
    a = ask("josh allen receiving tds 2024")
    assert "1 receiving TD in 16 games" in a.headline and "TDs" not in a.headline
    assert "7 receiving yards" in ask("josh allen receiving yards 2024").headline
    a = ask("solo back 2025")
    assert "1 rush TD" in a.headline and "in 1 game." in a.headline
    assert "1 rushing TD in 1 game." in ask("solo back rushing tds 2025").headline


def test_player_without_season_uses_latest_and_says_so():
    assert "Lamar Jackson's latest, 2024" in interp(ask("lamar jackson"))


@pytest.mark.parametrize("q, name", [("C.J. Stroud 2023", "C.J. Stroud"), ("amon ra st brown 2024", "Amon-Ra St. Brown"),
                                     ("odell beckham 2022", "Odell Beckham Jr."), ("LAMAR JACKSON 2024", "Lamar Jackson")])
def test_names_survive_punctuation_case_and_suffixes(q, name):
    a = ask(q)
    assert a.kind == "player_season" and a.headline.startswith(name)


def test_apostrophe_name_with_a_stat():
    a = ask("ja'marr chase receiving tds 2022")
    assert a.kind == "player_season" and "9 receiving TDs" in a.headline


def test_player_with_no_games_that_season():
    a = ask("Lamar Jackson 2025")
    assert "no regular-season games in 2025" in a.headline


# --- compare ------------------------------------------------------------------------------

def test_allen_vs_mahomes_answers_when_one_allen_qualified_at_qb():
    # 2025: Josh (QB, qualified), Keenan (WR, qualified), Kyle (QB, not), Davis (TE, not)
    a = ask("Allen vs Mahomes 2025")
    assert a.kind == "compare" and a.links["players"] == ["JA", "PM"]
    assert "'allen' → Josh Allen (the only qualified QB of that name in 2025" in interp(a)
    assert a.headline.startswith("Josh Allen leads in total EPA, 2025")


def test_full_names_compare():
    a = ask("josh allen vs lamar jackson 2024")
    assert a.kind == "compare" and a.table.columns.tolist() == ["stat", "JA", "LJ"]


def test_versus_spelled_out():
    assert ask("jefferson versus chase 2022").links["players"] == ["JJ", "JC"]


def test_compare_never_picks_by_position_alone():
    # 2023: Josh and Keenan qualified, Davis (the only TE) didn't: no qualified TE Allen
    a = ask("Allen vs Kelce 2023")
    assert a.kind == "ambiguous" and {pid for pid, _ in a.options} == {"JA", "DA", "KEA"}


def test_compare_across_positions_is_refused():
    a = ask("Josh Allen vs Saquon Barkley 2024")
    assert "different positions" in a.headline and a.table is None


def test_compare_same_player_is_refused():
    assert ask("Josh Allen vs Josh Allen 2024").kind == "unsupported"


def test_compare_too_many():
    assert "at most four" in ask("allen vs kelce vs chase vs jefferson vs stroud 2024").headline


def test_compare_without_season_uses_latest_shared_one():
    assert "latest season all played, 2025" in interp(ask("josh allen vs patrick mahomes"))


# --- ambiguous and unknown names -----------------------------------------------------------

def test_a_stat_does_not_choose_between_players_with_one_name():
    # passing yards is a QB stat, but that isn't a stated position: list the Allens
    assert ask("allen passing yards 2025").kind == "ambiguous"


def test_a_stated_position_word_does_narrow():
    a = ask("allen qb 2024")
    assert a.kind == "player_season" and a.headline.startswith("Josh Allen")
    assert "at QB, as asked" in interp(a)


def test_last_name_with_several_qualified_players_lists_options():
    a = ask("allen 2025")
    assert a.kind == "ambiguous" and {pid for pid, _ in a.options} >= {"JA", "DA"}


def test_same_full_name_same_season_lists_both():
    a = ask("Mike Williams 2022")
    assert a.kind == "ambiguous" and {pid for pid, _ in a.options} == {"MW1", "MW2"}
    assert all("Mike Williams" in label for _, label in a.options)


def test_two_qualified_jacksons_are_not_guessed():
    assert ask("jackson 2023").kind == "ambiguous"


@pytest.mark.parametrize("q, expect", [("lamar jakson 2024", "LJ"), ("patrik mahomes", "PM"),
                                       ("kyle mahomes 2024", "PM")])
def test_misspelled_names_suggest_but_do_not_answer(q, expect):
    a = ask(q)
    assert a.kind == "unknown_name" and a.table is None
    assert expect in [pid for pid, _ in a.options]


def test_unknown_name_with_nothing_close():
    assert ask("Zebulon Quixote 2024").kind == "unsupported"


# --- teams --------------------------------------------------------------------------------

def test_best_offense():
    a = ask("best offense 2023")
    assert a.kind == "team_rank" and a.table.iloc[0]["team"] == "ARI"
    assert a.table["off_epa_play"].is_monotonic_decreasing


def test_worst_defense_means_most_allowed():
    a = ask("worst defense 2024")
    assert a.table["def_epa_play"].is_monotonic_decreasing
    assert "EPA per play allowed (lower is better)" in interp(a)


def test_best_defence_means_least_allowed():
    assert ask("best defence 2025").table["def_epa_play"].is_monotonic_increasing


def test_best_team_is_net():
    assert "net EPA per play" in interp(ask("best team 2025"))


@pytest.mark.parametrize("q", ["chiefs 2024", "kansas city chiefs 2024", "kc offense 2024"])
def test_team_season(q):
    a = ask(q)
    assert a.kind == "team_season" and a.links["team"] == "KC" and "Kansas City Chiefs" in a.headline


def test_team_without_season_uses_current():
    a = ask("Bills offense")
    assert a.kind == "team_season" and "no season given: using 2025" in interp(a)


# --- refusals --------------------------------------------------------------------------------

@pytest.mark.parametrize("q, why", [
    ("most passing yards 1999", "Seasons 2022–2025 are loaded"),
    ("what is the weather", "'weather' is outside"),
    ("", "Ask a question"),
    ("   ", "Ask a question"),
    ("x" * 300, "longer than 160"),
    ("??!!", "couldn't find any words"),
])
def test_unsupported_questions_say_why(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline


@pytest.mark.parametrize("q", [
    "'; drop table fct_player_game; --",
    "<script>alert(1)</script>",
    "1 OR 1=1",
    "union select * from raw.pbp",
    "Robert'); DROP TABLE Students;--",
    "lamar jackson 2024'; delete from teams",
])
def test_injection_attempts_are_just_text(q):
    a = ask(q)
    # the parser never produces SQL; at most it finds a real name in the noise
    assert a.kind in {"unsupported", "unknown_name", "player_season"}
    if a.kind == "player_season":
        assert "Lamar Jackson in 2024" in a.headline and "couldn't use 'delete'" in a.headline


# --- per game ---------------------------------------------------------------------------

def test_per_game_leaders_divide_by_games_played():
    a = ask("passing yards per game 2024")
    top = a.table.iloc[0]
    assert top["player_name"] == "Joe Burrow"
    assert top["passing_yards_pg"] == pytest.approx(4918 / 16)
    assert "per game = season total ÷ games played" in interp(a)
    assert "passing yards per game" in a.headline and "(qualified)" in interp(a)


def test_per_game_for_one_player():
    a = ask("Saquon Barkley rushing yards per game 2024")
    assert a.kind == "player_season" and f"{2005 / 16:.1f} rushing yards per game" in a.headline


def test_per_game_in_a_compare():
    a = ask("josh allen vs patrick mahomes passing tds per game 2024")
    assert a.kind == "compare" and "passing TDs per game" in a.headline


def test_a_rate_cannot_be_per_game():
    a = ask("yards per attempt per game 2024")
    assert a.kind == "unsupported" and "already a rate" in a.headline
    a = ask("completion percentage per game 2024")
    assert "already a rate" in a.headline


def test_per_game_needs_a_stat():
    assert "Say which stat" in ask("most per game 2024").headline


# --- a position without a stat, and awards ---------------------------------------------

@pytest.mark.parametrize("q", ["best quarterback 2024", "who was the best quarterback in 2024", "best qb 2024"])
def test_best_at_a_position_reads_as_total_epa_and_says_so(q):
    a = ask(q)
    assert a.kind == "leaders" and a.table.iloc[0]["player_name"] == "Lamar Jackson"
    assert a.table["total_epa"].is_monotonic_decreasing and set(a.table["group"]) == {"QB"}
    assert "total EPA · 2024" in interp(a) and "read as most total EPA" in interp(a)


def test_best_running_back_and_the_current_season():
    a = ask("best running back 2024")
    assert set(a.table["group"]) == {"RB"} and "led RBs in total EPA" in a.headline and "'best running back'" in interp(a)
    a = ask("who is the best quarterback")
    assert a.links["season"] == 2025 and "no season given" in interp(a)
    assert ask("best quarterback ever").kind == "finder"  # answered over every game: test_search_new_views.py
    assert "completion %" in interp(ask("best completion percentage qb 2024"))  # a named stat still wins


@pytest.mark.parametrize("q, award", [
    ("mvp 2025", "MVP"), ("who will win mvp", "MVP"), ("mvp odds", "MVP"), ("most valuable player", "MVP"), ("opoy", "OPOY"),
    ("who will win offensive player of the year", "OPOY"), ("oroy 2025", "OROY"), ("offensive rookie of the year 2025", "OROY")])
def test_award_questions_point_to_award_races_without_a_number(q, award):
    a = ask(q)
    assert a.kind == "award" and a.links == {"award": award} and "Award Races" in a.headline
    assert "%" not in a.headline and a.table is None and "not used" not in interp(a)


def test_awards_the_site_does_not_cover():
    # this context holds no award races, as before the defensive ones were published
    assert "past winners aren't held" in ask("mvp 2023").headline
    assert ask("defensive rookie of the year").kind == ask("defensive player of the year").kind == "unsupported"
    assert ask("super bowl mvp 2023").kind == "unsupported"


# --- a stat word that is also a surname ---------------------------------------------------

RUSHING = search.Context(metrics.prepare(pd.DataFrame([*ROWS, _p("TJ", "T.J. Rushing", "WR", 2024, "IND", receiving_yards=5, targets=2, receptions=1),
                                                       _wr("CL2", "Chris Long", "WR", 2024, "LA", 50)])), TEAMS, teamstats.team_seasons(GAMES), (2025, 17))


@pytest.mark.parametrize("question, said", [
    ("who led the league in rushing in 2024", "Saquon Barkley led the league in rushing yards in 2024 with 2,005"),
    ("who led the league in passing in 2024", "Joe Burrow led the league in passing yards in 2024 with 4,918"),
    ("who led the league in receiving in 2024", "Amon-Ra St. Brown led the league in receiving yards in 2024 with 1,263"),
    ("rushing leaders 2024", "Saquon Barkley led the league in rushing yards"), ("most rushing 2024", "Saquon Barkley led the league in rushing yards"),
    ("top 5 rushing 2024", "Saquon Barkley led the league in rushing yards"), ("best rushing quarterback 2024", "led QBs in rushing yards"),
    ("most touchdowns rushing 2024", "Derrick Henry led the league in rushing TDs in 2024 with 16"),
    ("most yards rushing 2024", "Saquon Barkley led the league in rushing yards")])
def test_a_stat_word_in_a_ranking_question_is_the_stat_and_not_a_surname(question, said):
    a = search.parse(question, RUSHING)
    assert said in a.headline and "Rushing" not in a.headline


@pytest.mark.parametrize("question", ["T.J. Rushing", "tj rushing 2024", "rushing", "rushing 2024", "most receiving yards tj rushing"])
def test_the_player_called_rushing_is_still_found(question):
    assert search.parse(question, RUSHING).links["player"] == "TJ"


def test_a_surname_that_is_no_stat_stays_a_name_in_a_ranking_question():
    assert search.parse("long most receiving yards 2024", RUSHING).links["player"] == "CL2"


@pytest.mark.parametrize("question", ["best rushing defense 2024", "best passing offense 2024"])
def test_a_team_ranking_says_it_covers_every_play(question):
    a = search.parse(question, RUSHING)
    assert a.kind == "team_rank" and a.headline.startswith(f"I couldn't use '{question.split()[1]}', so this is without it.")
