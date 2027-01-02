"""Search finding the players no stat counts, without changing what it says about anybody else."""

import pandas as pd
import pytest

from test_search import GAMES, SEASONS, TEAMS, search, teamstats

NONE = None
PLAYERS = pd.DataFrame([
    # id, name, position, group, last team, first, last, draft status, year, round, pick, team
    ("R1", "Penei Sewell", "T", "OL", "DET", 2021, 2025, "Drafted", 2021, 1, 7, "DET"),
    ("R2", "Morgan Chase", "LS", "LS", "BAL", 2010, 2011, "Undrafted", NONE, NONE, NONE, NONE),
    ("R3", "Josh Allen", "C", "OL", "TB", 2014, 2018, "Undrafted", NONE, NONE, NONE, NONE),  # shares the quarterback's name
    ("R4", "Tyler Mooney", "G", "OL", "NYJ", 2015, 2016, NONE, NONE, NONE, NONE, NONE),
    ("R5", "Tyler Mooney", "QB", "QB", "KC", 2024, 2024, NONE, NONE, NONE, NONE, NONE),
    ("R6", NONE, "G", "OL", "KC", 2024, 2024, NONE, NONE, NONE, NONE, NONE),
], columns=["player_id", "player_name", "position", "group", "last_team", "first_season", "last_season", "draft_status", "draft_year",
            "draft_round", "draft_pick", "draft_team"])
ROWS = pd.DataFrame([
    ("R1", 2024, 17, 1100.0, 0.0, 80.0), ("R1", 2025, 1, 60.0, 0.0, 4.0), ("R2", 2011, NONE, NONE, NONE, NONE), ("R3", 2018, 0, 0.0, 0.0, 0.0),
    ("R4", 2016, 2, 9.0, 0.0, 1.0), ("R5", 2024, 0, 0.0, 0.0, 0.0)],
    columns=["player_id", "season", "games", "offense_snaps", "defense_snaps", "special_teams_snaps"]).assign(teams="KC")


def context(**loaders):
    return search.Context(SEASONS, TEAMS, teamstats.team_seasons(GAMES), (2025, 17), search.Loaders(**loaders))


WITH, WITHOUT = context(roster_players=lambda: PLAYERS, roster_seasons=lambda: ROWS), context()


def test_a_lineman_is_found_by_name():
    a = search.parse("Penei Sewell", WITH)
    assert a.kind == "rostered" and a.links["player"] == "R1"
    assert a.headline == ("Penei Sewell, tackle: drafted in 2021, round 1, pick 7, by the Detroit Lions. In 2025: 1 game and 64 snaps (through week 17).")
    assert "In 2024: 17 games and 1,180 snaps." in search.parse("penei sewell 2024 snaps", WITH).headline
    assert "On no roster in 2019." in search.parse("penei sewell 2019", WITH).headline


def test_a_last_name_is_enough_only_on_its_own():
    assert search.parse("sewell", WITH).kind == "rostered"
    assert search.parse("sewell touchdowns 2024", WITH).kind != "rostered"


def test_what_is_not_recorded_is_said_and_never_zero():
    a = search.parse("morgan chase", WITH)
    assert "undrafted" in a.headline and "games and snaps are recorded from 2012 on" in a.headline and " 0 " not in a.headline
    assert "draft not recorded" in search.parse("tyler mooney", context(roster_players=lambda: PLAYERS.iloc[[3]], roster_seasons=lambda: ROWS)).headline


def test_a_stat_nobody_keeps_for_them_opens_the_answer():
    a = search.parse("penei sewell touchdowns", WITH)
    assert a.headline.startswith("I couldn't use 'touchdowns', so this is without it. Penei Sewell") and a.partial


def test_two_with_the_name_are_listed():
    a = search.parse("tyler mooney", WITH)
    assert a.kind == "ambiguous" and {p for p, _ in a.options} == {"R4", "R5"} and set(a.pages.values()) == {"roster"}


@pytest.mark.parametrize("question", [
    "Josh Allen", "josh allen 2024", "josh allen vs chiefs 2024", "josh allen deep rushing 2024", "josh allen blitz 2024", "chase 2022", "allen",
    "most passing yards 2024", "mahomes vs allen 2024", "best offense 2024", "nobody atall", "mahoms", "", "x" * 200])
def test_everybody_else_gets_the_same_answer_with_the_rosters_loaded(question):
    a, b = search.parse(question, WITH), search.parse(question, WITHOUT)
    assert (a.kind, a.headline, a.interpretation, a.options) == (b.kind, b.headline, b.interpretation, b.options)


def test_an_older_snapshot_without_rosters_still_answers():
    assert search.parse("Penei Sewell", WITHOUT).kind in ("unknown_name", "unsupported") and not WITHOUT.blockers


def test_linemen_are_known_for_the_link_to_their_own_page():
    assert WITH.blockers["R1"] == "tackle" and WITH.blockers["R2"] == "long snapper" and "R5" not in WITH.blockers
