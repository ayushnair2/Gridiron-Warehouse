"""Search over every season and the newer datasets: passing maps, splits, receiver usage,
similar seasons and games. Synthetic data; each loader records its calls, so a question
that doesn't need one is shown not to load it."""

import ast
import re
from pathlib import Path

import pandas as pd
import pytest

from test_app import ALLEN, TRADED, _errors, _html, published, run_app  # noqa: F401
from test_search_new_views import LOADERS
from test_search import TEAMS, _p, _qb, _rb, _wr, metrics, search, teamstats

HILLS = [_wr(f"H{i:02d}", f"Player{chr(97 + i)} Hill", "WR", 1999 + i % 3, "NYJ", 100 + i, rec=10 + i) for i in range(15)]
SEASONS = metrics.prepare(pd.DataFrame([
    _qb("PEY", "Peyton Manning", 2004, "IND", 4557, tds=49, epa=188.0),
    _qb("ELI", "Eli Manning", 2004, "NYG", 1043, att=197),
    _qb("TB", "Tom Brady", 2007, "NE", 4806, tds=50), _qb("TB", "Tom Brady", 2008, "NE", 76, att=11, games=1),
    _wr("KB", "Kyle Brady", "TE", 2007, "NE", 70, rec=9),
    _wr("MOSS", "Randy Moss", "WR", 2003, "MIN", 1632, rec=111, tds=17), _wr("MOSS", "Randy Moss", "WR", 2007, "NE", 1493, rec=98, tds=23),
    _rb("FAULK", "Marshall Faulk", 1999, "LA", 1381), _rb("FAULK", "Marshall Faulk", 2002, "LA", 953),
    _rb("HOLMES", "Priest Holmes", 2002, "KC", 1615),
    _qb("JA", "Josh Allen", 2024, "BUF", 3731), _qb("JA", "Josh Allen", 2026, "BUF", 3400),
    _rb("SB", "Saquon Barkley", 2024, "PHI", 2005),
    _wr("AJB", "A.J. Brown", "WR", 2024, "PHI", 1079, rec=67), _wr("AB", "Antonio Brown", "WR", 2018, "PIT", 1297, rec=104),
    _wr("NB", "Noah Brown", "WR", 2024, "WAS", 453, rec=35),
    _wr("JC", "Ja'Marr Chase", "WR", 2024, "CIN", 1708, rec=127), _wr("KELCE", "Travis Kelce", "TE", 2024, "KC", 823, rec=97),
    _wr("BACK", "Bench Catcher", "WR", 2024, "KC", 60, rec=5),
    _rb("PASS", "Patrick Pass", 2003, "NE", 27, carries=6), _p("SHORT", "Kay Short", "RB", 2024, "NYJ", carries=12.0),
    *HILLS]))


def _team_games() -> pd.DataFrame:
    rows = []
    for season in (1999, 2002, 2024, 2026):
        # Houston joined in 2002: 31 teams before that
        codes = [c for c in TEAMS.index if not (season < 2002 and c == "HOU")]
        rows += [{"team": c, "game_id": f"{season}_{i}", "season": season, "week": 1, "season_type": "REG",
                  "opponent": codes[i - 1], "plays": 60, "total_epa": 6.0 if c == "LA" else 0.0, "success_rate": 0.45,
                  "def_plays": 60, "def_epa": 1.0, "def_success_rate": 0.4} for i, c in enumerate(codes)]
    return pd.DataFrame(rows)


def _zone(season, role, pid, depth, direction, att, comp, yards, td, ints, epa):
    return dict(season=season, role=role, player_id=pid, depth=depth, direction=direction, attempts=att, completions=comp,
                yards=yards, touchdowns=td, interceptions=ints, epa=epa)


ZONES = pd.DataFrame([
    _zone(2024, "passer", "JA", "deep", "left", 20, 8, 260, 3, 1, 10.0), _zone(2024, "passer", "JA", "deep", "right", 20, 6, 200, 1, 2, -2.0),
    _zone(2024, "passer", "JA", "short", "middle", 50, 40, 380, 4, 0, 15.0), _zone(2024, "passer", "JA", "unknown", "unknown", 10, 0, 0, 0, 0, -4.0),
    _zone(2024, "passer", "LEAGUE", "deep", "left", 900, 360, 11000, 60, 50, 270.0), _zone(2024, "passer", "LEAGUE", "deep", "right", 900, 270, 10000, 60, 50, 90.0),
    _zone(2024, "passer", "LEAGUE", "short", "middle", 1900, 1400, 13000, 90, 24, 340.0),
    _zone(2024, "receiver", "JC", "deep", "right", 10, 1, 40, 1, 0, 5.0), _zone(2024, "receiver", "LEAGUE", "deep", "right", 800, 270, 10000, 60, 50, 400.0),
    _zone(2007, "passer", "TB", "short", "left", 126, 86, 750, 14, 0, 39.0), _zone(2007, "passer", "LEAGUE", "short", "left", 3000, 2000, 17000, 120, 60, 120.0),
])


def _split(season, entity, role, eid, split, value, plays, epa, succ, yards=100, att=0, comp=0, ints=0):
    return dict(season=season, entity=entity, role=role, entity_id=eid, split=split, value=value, plays=plays, epa=epa,
                successes=succ, yards=yards, touchdowns=9, first_downs=5, pass_attempts=att, completions=comp,
                interceptions=ints, sacks=0)


SPLITS = pd.DataFrame([
    _split(2024, "player", "passing", "JA", "down", "1", 200, 20.0, 100, 1400, 195, 130, 1),
    _split(2024, "player", "passing", "JA", "down", "3", 100, 25.0, 44, 700, 96, 60, 2),
    _split(2024, "player", "rushing", "JA", "down", "1", 40, 4.0, 20), _split(2024, "player", "rushing", "JA", "down", "3", 1, 2.0, 1, 1),
    _split(2024, "player", "rushing", "SB", "score", "behind by 9+", 15, 1.5, 8, 103),
    _split(2024, "player", "rushing", "SB", "score", "within 8", 250, 10.0, 100, 1300),
    _split(2024, "player", "rushing", "SB", "quarter", "1", 80, 10.0, 40, 400),
    _split(2024, "team", "offence", "PHI", "down", "3", 220, 11.0, 90, 1200), _split(2024, "team", "defence", "PHI", "down", "3", 211, -48.5, 76, 903),
    # the mart holds each side's own margin, defences included
    _split(2024, "team", "defence", "PHI", "score", "ahead by 9+", 190, -19.0, 70, 800),
    _split(2024, "team", "defence", "PHI", "score", "behind by 9+", 40, 4.0, 20, 200),
])
USAGE = pd.DataFrame([
    dict(player_id=pid, season=y, games_with_target=g, targets=t, receptions=1.0, receiving_yards=1.0, air_yards=air,
         team_targets=tt, team_air_yards=tair, target_share=t / tt, air_yards_share=air and air / tair, depth_of_target=air and air / t)
    for pid, y, g, t, tt, air, tair in [("JC", 2024, 17, 175, 600, 1500.0, 4200.0), ("AJB", 2024, 13, 97, 330, 1200.0, 2800.0),
                                        ("KELCE", 2024, 16, 133, 560, 900.0, 3500.0), ("BACK", 2024, 1, 9, 20, 200.0, 300.0),
                                        ("MOSS", 2003, 16, 172, 500, None, None), ("MOSS", 2007, 16, 160, 580, 2500.0, 5000.0)]])
SIMILAR = pd.DataFrame([
    dict(player_id="MOSS", season=2003, similarity_rank=2, similar_player_id="AB", similar_season=2018, distance=0.52),
    dict(player_id="MOSS", season=2003, similarity_rank=1, similar_player_id="JC", similar_season=2024, distance=0.41)])


def _game(gid, season, week, kind, day, home, away, hs, aws, ot=False):
    return dict(game_id=gid, season=season, week=week, season_type="REG" if kind == "REG" else "POST", game_type=kind,
                gameday=day, home_team=home, away_team=away, home_score=float(hs), away_score=float(aws), overtime=ot, has_plays=True)


GAMES = pd.DataFrame([
    _game("2021_20_BUF_KC", 2021, 20, "DIV", "2022-01-23", "KC", "BUF", 42, 36, True),
    _game("2021_05_BUF_KC", 2021, 5, "REG", "2021-10-10", "KC", "BUF", 20, 38),
    _game("2022_22_KC_PHI", 2022, 22, "SB", "2023-02-12", "PHI", "KC", 35, 38),
    _game("2016_21_NE_ATL", 2016, 21, "SB", "2017-02-05", "ATL", "NE", 28, 34, True),
    _game("2002_01_OAK_SD", 2002, 1, "REG", "2002-10-01", "LAC", "LV", 21, 21, True),
    _game("2002_09_SD_OAK", 2002, 9, "REG", "2002-11-01", "LV", "LAC", 7, 21),
])
FRAMES = {"passing_zones": ZONES, "splits": SPLITS, "receiver_usage": USAGE, "similar_seasons": SIMILAR, "games": GAMES}
CALLS: list = []


def _recorder(name):
    def load(season=None):
        CALLS.append(name if season is None else (name, season))
        d = FRAMES[name]
        return d if season is None else d[d["season"] == season]
    return load


def _ctx(loaders):
    return search.Context(SEASONS, TEAMS, teamstats.team_seasons(_team_games()), (2026, 15), loaders)


CTX = _ctx(search.Loaders(**{n: _recorder(n) for n in FRAMES}))
# a snapshot from before these datasets: every loader gives an empty frame
OLD = _ctx(search.Loaders(**{n: lambda *a: pd.DataFrame() for n in FRAMES}))


@pytest.fixture(autouse=True)
def _clear():
    CALLS.clear()


def ask(q, ctx=CTX):
    return search.parse(q, ctx)


def interp(a):
    return " | ".join(a.interpretation)


# --- every season since 1999 ----------------------------------------------------------

def test_early_season_leaders_and_players():
    assert "2004: 4,557 pass yards" in ask("peyton manning 2004").headline
    assert ask("most rushing yards 1999").table.iloc[0]["player_name"] == "Marshall Faulk"
    assert ask("marshall faulk vs priest holmes 2002").links["players"] == ["FAULK", "HOLMES"]
    assert "1998 isn't" in ask("most passing yards 1998").headline


def test_team_ranking_counts_that_seasons_teams():
    a = ask("best offense 1999")
    assert "31 teams" in interp(a) and "shown by their 1999 names" in interp(a) and a.table.iloc[0]["name"] == "St. Louis Rams" and a.table.iloc[0]["team"] == "LA"
    assert "32 teams" in interp(ask("best offense 2024"))


@pytest.mark.parametrize("q, code, now", [
    ("st louis rams 1999", "LA", "Los Angeles Rams"), ("St. Louis 1999", "LA", "Los Angeles Rams"),
    ("oakland raiders 2002", "LV", "Las Vegas Raiders"), ("san diego chargers 2002", "LAC", "Los Angeles Chargers"),
    ("redskins 2002", "WAS", "Washington Commanders"), ("washington football team 2024", "WAS", "Washington Commanders")])
def test_a_former_name_resolves_to_the_franchise_and_says_so(q, code, now):
    a = ask(q)
    assert a.kind == "team_season" and a.links["team"] == code
    assert f"the franchise now called the {now}" in interp(a)


def test_a_current_name_says_what_the_team_was_called_then():
    a = ask("rams 1999")
    assert "played as the St. Louis Rams in 1999" in interp(a) and "of 31)" in a.headline
    assert "played as" not in interp(ask("rams 2024"))


@pytest.mark.parametrize("q", ["best offense ever", "top target share all time"])  # the rest are answered: test_search_new_views.py
def test_rankings_over_several_seasons_are_refused(q):
    a = ask(q)
    assert a.kind == "unsupported" and "one season at a time" in a.headline and not CALLS


def test_two_seasons_are_refused_and_last_season_is_read():
    assert "names 2003 and 2007" in ask("randy moss 2003 vs 2007").headline
    assert "'last season' read as 2025" in interp(ask("most passing yards last season"))


# --- names -------------------------------------------------------------------------------

def test_a_common_last_name_lists_who_played_most_and_counts_the_rest():
    a = ask("hill")
    assert a.kind == "ambiguous" and len(a.options) == search.MAX_OPTIONS
    assert "matches 15 players" in a.headline and "3 more match" in a.headline
    played = CTX.seasons.groupby("player_id")["plays"].sum()
    ids = [pid for pid, _ in a.options]
    assert list(played[ids]) == sorted(played[ids], reverse=True) and played[ids].min() >= played[played.index.str.fullmatch(r"H\d\d") & ~played.index.isin(ids)].max()


def test_options_for_a_stated_season_are_that_seasons_rows():
    a = ask("brady 2007")
    assert [label for _, label in a.options] == ["Tom Brady · QB · NE 2007", "Kyle Brady · TE · NE 2007"]


def test_options_offer_the_question_again_with_the_full_name():
    a = ask("brady short left 2007")
    assert a.kind == "ambiguous" and not CALLS
    assert a.followups == {"TB": "tom brady short left 2007", "KB": "kyle brady short left 2007"}
    assert ask(a.followups["TB"]).kind == "passing_map"


def test_a_stated_team_narrows_a_shared_name():
    a = ask("brown eagles 2024")
    assert a.headline.startswith("A.J. Brown") and "on the Eagles" in interp(a)
    assert ask("brown 2024").kind == "ambiguous"
    a = ask("brown jets 2024")
    assert a.kind == "ambiguous" and "no 'brown' on the Jets in 2024" in interp(a)
    assert "no 2024 games for the Kansas City Chiefs" in interp(ask("saquon barkley chiefs 2024"))


@pytest.mark.parametrize("q", ["a.j. brown 2024", "aj brown 2024", "A.J. Brown 2024"])
def test_initials_resolve(q):
    assert ask(q).headline.startswith("A.J. Brown in 2024")


def test_vocabulary_words_do_not_break_player_names():
    assert ask("patrick pass 2003").headline.startswith("Patrick Pass in 2003")
    assert ask("short 2024").headline.startswith("Kay Short in 2024")
    assert ask("kay short 2024").kind == "player_season" and not CALLS


def test_two_players_without_vs_are_not_answered_for_one():
    assert "put 'vs' between" in ask("josh allen saquon barkley 2024").headline


def test_words_that_were_ignored_open_the_headline():
    assert ask("most rushing yards by a rookie 2024").headline.startswith("I couldn't use 'rookie', so this is without it. ")
    assert ask("josh allen vs peyton manning in snow 2004").headline.startswith("I couldn't use 'snow'")
    a = ask("who has the most rushing yards right now")
    assert "couldn't" not in a.headline and "not used: 'right', 'now'" in interp(a)  # changes nothing


def test_existing_kinds_never_load_the_large_datasets():
    for q in ["most rushing yards 2024", "best offense 2024", "rams 1999", "josh allen 2024", "josh allen by season",
              "marshall faulk vs priest holmes 2002", "hill", "best kicker", "who has the most passing yards right now"]:
        ask(q)
    assert not CALLS


# --- passing map ----------------------------------------------------------------------------

def test_deep_passing_against_the_league():
    a = ask("josh allen deep passing 2024")
    assert a.kind == "passing_map" and CALLS == [("passing_zones", 2024)]
    # league: 360 EPA on 1,800 deep throws
    assert a.headline == ("Josh Allen on deep throws in 2024: 14 of 40 completed, +0.20 EPA per throw against the league's +0.20.")
    asked = a.table.iloc[0]
    assert asked[["yards", "touchdowns", "interceptions"]].tolist() == [460, 4, 3]
    assert asked["comp_pct"] == asked["lg_comp_pct"] == pytest.approx(35.0)
    assert {"yards", "touchdowns", "interceptions", "comp_pct", "lg_comp_pct"} <= {k for k, _, _ in a.columns}
    assert "deep throws (20+ air yards)" in interp(a) and "throws by Josh Allen" in interp(a)
    assert a.table["zone"].tolist() == ["Deep throws", "Deep left", "Deep middle", "Deep right"]
    assert a.table["share"].iloc[0] == pytest.approx(40 / 90)  # of throws with a zone


def test_depth_and_direction_together_and_apart():
    a = ask("tom brady short left 2007")
    assert "86 of 126" in a.headline and len(a.table) == 1 and "short throws to the left" in interp(a)
    a = ask("josh allen passes over the middle 2024")
    assert "40 of 50" in a.headline and "over the middle" in interp(a)
    assert len(ask("josh allen passing map 2024").table) == 13


def test_a_receivers_map_is_throws_to_them_with_the_receiver_league():
    a = ask("ja'marr chase deep targets 2024")
    assert "throws to Ja'Marr Chase" in interp(a) and "1 reception on 10 targets" in a.headline
    assert "against the league's +0.50" in a.headline


def test_no_throws_to_a_zone_is_said():
    assert "no throws behind the line recorded" in ask("josh allen behind the line 2024").headline


def test_zones_before_2006_say_not_recorded_without_loading():
    a = ask("peyton manning deep passing 2004")
    assert "not recorded before 2006" in a.headline and a.table is None and not CALLS
    assert a.links["player"] == "PEY"


@pytest.mark.parametrize("q, why", [
    ("josh allen deep left short right 2024", "One depth and one direction"),
    ("josh allen deep passing third down 2024", "mixes"),
    ("josh allen deep passing in snow 2024", "couldn't use 'snow'"),
    ("josh allen vs tom brady deep passing 2024", "one player or team at a time"),
    ("most deep passing yards 2024", "for one player: name one"),
    ("bills deep passing 2024", "for one player: name one"),
    ("josh allen deep passing by season", "one season at a time"),
    ("josh allen deep passing yards per game 2024", "no per-game"),
    ("josh allen deep rushing 2024", "covers throws only"),
])
def test_passing_maps_refuse_with_a_reason(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline and not CALLS


# --- splits -------------------------------------------------------------------------------------

def test_player_split_leads_with_plays_for_each_role():
    a = ask("josh allen third down 2024")
    assert a.kind == "split" and CALLS == [("splits", 2024)]
    assert "passing 100 dropbacks, +0.25 EPA per play, 44% success; " in a.headline
    assert a.headline.endswith("rushing 1 carry, +2.00 EPA per play, 100% success.")
    asked = a.table[a.table["asked"]].set_index("role")
    assert asked.loc["passing", ["completions", "pass_attempts", "yards", "touchdowns", "interceptions"]].tolist() == [60, 96, 700, 9, 2]
    assert asked.loc["rushing", ["yards", "touchdowns"]].tolist() == [1, 9]
    assert {"completions", "pass_attempts", "yards", "touchdowns", "interceptions"} <= {k for k, _, _ in a.columns}
    assert "sack yards subtracted" in interp(a)
    t = a.table[a.table["role"] == "passing"]
    assert t["label"].tolist() == ["1st down", "3rd down", "All plays"] and t["plays"].tolist() == [200, 100, 300]
    assert t.loc[t["asked"], "label"].tolist() == ["3rd down"]


def test_a_role_word_or_stat_picks_the_role():
    assert "rushing" not in ask("josh allen third down passing yards 2024").headline
    assert "passing" not in ask("josh allen 3rd down rushing 2024").headline


def test_trailing_is_read_as_the_band_the_data_has():
    a = ask("barkley when trailing 2024")
    assert "rushing 15 carries" in a.headline and "when behind by 9 or more" in a.headline and "three bands" in interp(a)


def test_team_split_by_side():
    a = ask("eagles defense third down 2024")
    assert "defence 211 plays, -0.23 EPA per play allowed" in a.headline and "offence" not in a.headline
    a = ask("eagles third down 2024")
    assert "offence 220 plays" in a.headline and "defence 211 plays" in a.headline and "no side given" in interp(a)
    assert a.links["team"] == "PHI"


def test_a_defences_margin_is_its_own_not_the_opponents():
    assert "defence 190 plays" in ask("eagles defense when ahead 2024").headline
    assert "defence 40 plays" in ask("eagles defense when trailing 2024").headline


def test_touchdowns_by_situation():
    a = ask("josh allen third down passing tds 2024")
    assert a.table.loc[a.table["asked"], ["interceptions", "touchdowns"]].values.tolist() == [[2, 9]]
    assert {"interceptions", "touchdowns"} <= {k for k, _, _ in a.columns}


def test_former_names_agree_with_the_seed():
    seed = pd.read_csv(Path(__file__).resolve().parents[2] / "dbt/gridiron/seeds/team_names.csv")
    seed = seed[seed["last_season"] >= 1999]  # search answers from 1999 on; the seed also names earlier teams
    seed["first_season"] = seed["first_season"].clip(lower=1999)
    assert set(search.FORMER_NAMES) == set(seed[["team", "team_name", "first_season", "last_season"]].itertuples(index=False, name=None))


def test_a_split_with_no_plays_or_too_few():
    assert "rushing 0 carries" in ask("barkley overtime 2024").headline
    assert "fewer than 20" in ask("travis kelce third down 2024").headline


@pytest.mark.parametrize("q, why", [
    ("josh allen third and long 2024", "one situation at a time"),
    ("josh allen first downs 2024", "aren't a search stat"),
    ("josh allen third down red zone 2024", "one at a time"),
    ("eagles rushing red zone 2024", "count passes and runs together"),
    ("best third down defense 2024", "name one"),
    ("josh allen vs barkley third down 2024", "at a time"),
    ("josh allen third down blitz 2024", "couldn't use 'blitz'"),
])
def test_splits_refuse_with_a_reason(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline and not CALLS


# --- receiver usage -----------------------------------------------------------------------------

def test_target_share_for_one_player():
    a = ask("ja'marr chase target share 2024")
    assert a.kind == "usage" and CALLS == ["receiver_usage"]
    assert "29.2% on 175 targets in 17 games (of 600 team targets" in a.headline


def test_usage_leaders_are_qualified_receivers_with_targets_shown():
    a = ask("top target share 2024")
    assert a.kind == "leaders" and a.table["player_name"].tolist() == ["A.J. Brown", "Ja'Marr Chase", "Travis Kelce"]
    assert "among 3 qualified WRs and TEs" in a.headline and "on 97 targets in 13 games" in a.headline
    assert "Bench Catcher" not in a.table["player_name"].tolist() and "1.875 receptions per team game" in interp(a)
    assert ask("te target share 2024").table["player_name"].tolist() == ["Travis Kelce"]


def test_depth_of_target_wordings():
    a = ask("deepest average target 2024")
    assert "A.J. Brown had the highest average depth of target" in a.headline and "12.4 yards" in a.headline
    assert ask("adot 2024").headline == a.headline
    assert ask("lowest adot 2024").table.iloc[0]["player_name"] == "Travis Kelce"


def test_target_share_works_before_2006_but_air_yards_do_not():
    assert "34.4%" in ask("randy moss target share 2003").headline
    CALLS.clear()
    for q in ["randy moss adot 2003", "highest air yards share 2003"]:
        a = ask(q)
        assert "not recorded before 2006" in a.headline and a.table is None
    assert not CALLS


def test_usage_by_season():
    a = ask("randy moss target share by season")
    assert a.kind == "player_seasons" and a.table["season"].tolist() == [2003, 2007] and "2003 with 34.4%" in a.headline
    a = ask("randy moss adot by season")
    assert a.table["season"].tolist() == [2007] and "not recorded before 2006" in interp(a)


# --- similar seasons ------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["seasons like randy moss 2003", "similar to randy moss 2003", "similar seasons to randy moss 2003",
                               "who is most similar to randy moss 2003", "receivers like randy moss 2003"])
def test_similar_seasons(q):
    a = ask(q)
    assert a.kind == "similar" and CALLS == ["similar_seasons"]
    assert "is Ja'Marr Chase's 2024" in a.headline and "distance 0.41" in a.headline
    assert "Randy Moss 2003: 1,632 rec yards, 17 rec TD in 16 games" in interp(a)
    assert a.table.index.tolist() == ["JC:2024", "AB:2018"] and "standard deviations" in interp(a)


def test_similar_seasons_need_a_qualified_season():
    a = ask("seasons like tom brady 2008")
    assert "below the volume" in a.headline and "Qualified seasons: 2007" in a.headline and not CALLS


def test_like_alone_is_not_a_similarity_question():
    assert ask("i would like josh allen 2024").kind == "player_season"


# --- games -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["bills vs chiefs 2021", "bills chiefs 2021", "when did the bills play the chiefs in 2021"])
def test_two_teams_list_their_games_with_playoffs(q):
    a = ask(q)
    assert a.kind == "games" and CALLS == ["games"]
    assert a.table.index.tolist() == ["2021_05_BUF_KC", "2021_20_BUF_KC"]
    assert "played 2 games in the 2021 season, 1 of them in the playoffs: Bills won 1, Chiefs won 1." in a.headline
    assert a.table.iloc[1][["stage", "score", "result"]].tolist() == ["Divisional round", "36–42", "Chiefs by 6 (OT)"]


def test_two_teams_playoffs_only_and_a_single_game():
    a = ask("bills chiefs playoffs 2021")
    assert len(a.table) == 1 and "(Divisional round, 23 Jan 2022): Chiefs 42, Bills 36 after overtime" in a.headline
    a = ask("chiefs eagles 2022")
    assert "Chiefs 38, Eagles 35" in a.headline and a.table.iloc[0]["matchup"] == "Chiefs vs Eagles"


def test_a_tie_and_former_names_in_a_games_list():
    a = ask("oakland raiders vs chargers 2002")
    assert "Raiders won 0, Chargers won 1, 1 tied" in a.headline
    assert "now called the Las Vegas Raiders" in interp(a) and "played as the San Diego Chargers in 2002" in interp(a)


def test_two_teams_without_a_season_use_the_last_one_they_met():
    assert "latest season they met, 2021" in interp(ask("bills chiefs"))
    assert "have no games against each other in 2016" in ask("bills chiefs 2016").headline


@pytest.mark.parametrize("q", ["super bowl 2016", "who won the super bowl 2016", "2016 super bowl score"])
def test_super_bowl_goes_by_season_and_says_so(q):
    a = ask(q)
    assert "played 5 February 2017: New England Patriots 34, Atlanta Falcons 28 after overtime" in a.headline
    assert "belongs to the 2015 season" in interp(a) and a.links["game"] == "2016_21_NE_ATL"


@pytest.mark.parametrize("q, why", [
    ("biggest comeback 2022", "aren't ranked"), ("closest games 2021", "aren't ranked"),
    ("super bowl", "Say which season's"), ("super bowl mvp 2016", "that winner isn't held here"),
    ("super bowl passing yards 2016", "outside what this warehouse"), ("bills playoff offense 2021", "'playoff' is outside"),
    ("bills vs chiefs passing yards 2021", "couldn't use 'passing yards'"), ("bills chiefs odds 2021", "'odds' is outside"),
    ("bills chiefs eagles 2021", "With two teams"), ("josh allen vs chiefs 2024", "one opponent"),
    ("josh allen against chiefs 2024", "one opponent"),
])
def test_game_questions_out_of_scope(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline and not CALLS


def test_a_super_bowl_not_in_the_data():
    assert "isn't in the data yet" in ask("super bowl 2026").headline


# --- an older snapshot ----------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["josh allen deep passing 2024", "josh allen third down 2024", "eagles third down 2024",
                               "top target share 2024", "ja'marr chase target share 2024", "randy moss target share by season",
                               "seasons like randy moss 2003", "bills vs chiefs 2021", "super bowl 2016"])
def test_a_missing_dataset_is_said(q):
    for ctx in (OLD, _ctx(search.Loaders())):
        a = ask(q, ctx)
        assert "aren't in this data snapshot yet" in a.headline and a.table is None


# --- the page ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("q, link", [
    ("josh allen deep passing 2026", f"player?player={ALLEN}&amp;season=2026"),
    ("josh allen third down 2026", f"player?player={ALLEN}&amp;season=2026"),
    ("chiefs defense red zone 2026", "teams?team=KC&amp;season=2026"),
    ("sammy moves target share 2026", f"player?player={TRADED}&amp;season=2026"),
    ("top target share 2026", "player?player=WR"),
    ("seasons like josh allen 2026", "compare?pos=QB"),
    ("bills vs chiefs 2026", "games?game=2026_"),
])
def test_page_answers_and_links_to_the_matching_page(run_app, published, q, link):  # noqa: F811
    for at in (run_app("views/search.py", {"q": q}), run_app("views/search.py", {"q": q}, snapshot_from=published)):
        assert not _errors(at), _errors(at)
        html = _html(at)
        assert 'class="gw-table"' in html and link in html, html[-1500:]


def test_page_offers_the_question_again_for_each_option(run_app):  # noqa: F811
    html = _html(run_app("views/search.py", {"q": "josh allen deep passing 2025"}))
    assert "search?q=josh" not in html
    html = _html(run_app("views/search.py", {"q": "alen deep passing 2026"}))
    assert "search?q=josh%20allen%20deep%20passing%202026" in html


def _page_examples():
    tree = ast.parse((Path(search.__file__).parent / "views/search.py").read_text())
    groups = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and n.targets[0].id == "EXAMPLES")
    return [(kind, e) for kind, (_, _, examples) in groups.items() for e in examples]


# the examples' players and seasons that the small league above leaves out
EXAMPLE_CTX = search.Context(metrics.prepare(pd.concat([SEASONS[["player_id", "player_name", "position", "season", "team", "teams", "last_team",
                                                                 "team_games", "jersey_number", *metrics.COUNT_COLS]], pd.DataFrame([
    _qb("LJ", "Lamar Jackson", 2024, "BAL", 4172), _qb("JA", "Josh Allen", 2025, "BUF", 3900),
    _qb("PM", "Patrick Mahomes", 2023, "KC", 4183), _qb("PM", "Patrick Mahomes", 2025, "KC", 3587)])], ignore_index=True)),
    TEAMS, teamstats.team_seasons(_team_games()), (2026, 15), search.Loaders(**{**{n: _recorder(n) for n in FRAMES if n != "games"}, **LOADERS}))


@pytest.mark.parametrize("kind, q", _page_examples())
def test_page_examples_are_the_kind_they_are_listed_under(kind, q):
    a = ask(q, EXAMPLE_CTX)
    expected = {"player": {"player_season", "player_seasons", "career"}, "teams": {"team_rank", "team_season"}, "throws": {"passing_map", "leaders"},
                "situations": {"split"}, "defence": {"specialists", "specialist_seasons"}, "season": {"season", "award"}}.get(kind, {kind})
    assert a.kind in expected, (q, a.kind, a.headline)


def test_a_bare_shared_name_links_to_players_not_to_itself(run_app):  # noqa: F811
    html = _html(run_app("views/search.py", {"q": "mike williams"}))
    assert "player?player=WR-W1" in html and "player?player=WR-W2" in html and "search?q=" not in html


def test_a_refusal_offers_every_kind_of_example(run_app):  # noqa: F811
    empty, refused = (set(re.findall(r'search\?q=[^"]+', _html(run_app("views/search.py", {"q": q})))) for q in ("", "kicker stats"))
    assert refused == empty and refused
