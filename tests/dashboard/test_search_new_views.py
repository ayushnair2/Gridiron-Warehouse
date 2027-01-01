"""Search over defenders, kickers, the Stat Finder's games, seasons, awards, drafts and matchups.

Synthetic data; each loader records its calls, so a question that doesn't need a table is shown
not to load it. The page and its graphics run on the app's own fakes."""

import datetime as dt
import re
import sys
from html import unescape
from urllib.parse import parse_qsl, urlsplit

import pandas as pd
import pytest

import fake_extras as fx
from fake_extras import CORNER, KICKER, OTHER_PUNTER, PUNTER, RETURNER, RUSHER
from test_app import _errors, _html, _words, published, run_app  # noqa: F401
from test_search import ROOT, TEAMS, _p, _qb, _rb, _wr, metrics, search

import defence  # noqa: E402  test_search puts dashboard/ on the path
import finder  # noqa: E402

lower = lambda d: d.rename(columns=str.lower)  # noqa: E731
PM = "00-0099900"
WATT, REED, SAFETY, JEFF_LB, FOLK, TUCKER = "D-WATT", "D-REED", "D-SAFETY", "D-JEFF", "K-FOLK", "K-TUCKER"
SEASONS = metrics.prepare(pd.DataFrame([
    _qb(PM, "Patrick Mahomes", 2021, "KC", 4839), _qb(PM, "Patrick Mahomes", 2026, "KC", 3587),
    _qb("JA", "Josh Allen", 2021, "BUF", 4407, ints=15), _qb("JA", "Josh Allen", 2026, "BUF", 3400, ints=8),
    _wr("JJ", "Justin Jefferson", "WR", 2021, "MIN", 1616, rec=108), _wr("JJ", "Justin Jefferson", "WR", 2026, "MIN", 983),
    _wr("TWO", "Travis Hunter", "WR", 2026, "JAX", 298, rec=28), _wr("TT", "Tre Tucker", "WR", 2026, "LV", 500),
    _rb("DW", "Derek Watt", 2021, "PIT", 20, carries=9), _rb("DH", "Derrick Henry", 2021, "TEN", 937),
    _p(WATT, "T.J. Watt", "LB", 2021, "PIT", receptions=1, targets=1, receiving_yards=4),  # one catch doesn't make a receiver
]))


def _defenders() -> pd.DataFrame:
    rows = fx._defender(WATT, "T.J. Watt", "LB", 2021, 15, "PIT", TACKLES=4, SACKS=1.5, PRESSURES=2.0, TARGETS=0.0)
    rows += fx._defender(WATT, "T.J. Watt", "LB", 2026, 14, "PIT", TACKLES=3, SACKS=0.5)
    rows += fx._defender(REED, "Ed Reed", "S", 2004, 16, "BAL", TACKLES=5)
    rows[-1]["INTERCEPTIONS"], rows[-2]["INTERCEPTIONS"] = 5, 4
    rows += fx._defender(REED, "Ed Reed", "S", 2005, 10, "BAL", TACKLES=4)
    rows[-1]["INTERCEPTIONS"] = 1
    rows += fx._defender(SAFETY, "Kyle Pickens", "S", 2021, 17, "KC", TACKLES=6)
    rows[-1]["INTERCEPTIONS"] = 3
    rows += fx._defender("D-CO", "Sam Corners", "CB", 2021, 17, "KC", TACKLES=2)
    rows[-1]["INTERCEPTIONS"] = 3
    rows += fx._defender("D-SUB", "Bench Backer", "LB", 2021, 3, "PIT", TACKLES=1, SACKS=9.0)  # not qualified
    rows += fx._defender(JEFF_LB, "Justin Jefferson", "LB", 2026, 14, "CLE", TACKLES=2)
    rows += [{**r, "POSITION": "WR"} for r in fx._defender("TWO", "Travis Hunter", "CB", 2026, 14, "JAX", TACKLES=4)]
    return pd.DataFrame(rows)


D_GAMES = _defenders()
D_SEASONS = lower(fx._seasons(D_GAMES, [*fx.DEFENCE, *(c for c in fx.GAPPED if c != "SNAP_SHARE")], lambda g: {
    "STAT_GAMES": len(g), "SNAP_SHARE": g["SNAP_SHARE"].mean(), "POSITION": g["POSITION"].iloc[-1],
    "POSITION_GROUP": None if g["POSITION"].iloc[-1] == "WR" else fx._group(g["POSITION"].iloc[-1]), "IS_QUALIFIED": len(g) >= 10}))


def _kicks(pid, name, season, team, made, tried, long=50.0) -> list[dict]:
    zero = {c: 0 for c in fx.KICKS}
    return [{"PLAYER_ID": pid, "PLAYER_NAME": name, "POSITION": "K", "SEASON": season, "WEEK": w, "SEASON_TYPE": "REG", "GAME_ID": f"{season}_{w:02d}_DAL_{team}",
             "TEAM": team, "OPPONENT": "DAL", "VENUE": "vs", "FG_LONG": long - w, **zero, "FG_MADE": made, "FG_ATT": tried,
             "FG_MADE_UNDER_40": made, "FG_ATT_UNDER_40": tried, "PAT_MADE": 2, "PAT_ATT": 2, "POINTS": 3 * made + 2} for w in range(1, 17)]


K_GAMES = pd.DataFrame(_kicks(FOLK, "Nick Folk", 2024, "TEN", 3, 3) + _kicks("K-MISS", "Wide Wright", 2024, "NYG", 1, 2)
                       + _kicks(TUCKER, "Justin Tucker", 2016, "BAL", 2, 2, 58.0) + _kicks(TUCKER, "Justin Tucker", 2024, "BAL", 2, 3, 54.0))
K_SEASONS = lower(fx._seasons(K_GAMES, fx.KICKS, lambda g: {"FG_LONG": g["FG_LONG"].max(), "POSITION": "K", "IS_QUALIFIED": True}))


def _offence() -> pd.DataFrame:
    zero = {c: 0.0 for c in metrics.COUNT_COLS if c not in ("games", "passing_epa", "rushing_epa", "receiving_epa")}
    out = []

    def add(pid, name, pos, season, week, team, kind="REG", **stats):
        out.append({**zero, "player_id": pid, "player_name": name, "position": pos, "season": season, "week": week, "season_type": kind,
                    "game_id": f"{season}_{week:02d}_DAL_{team}", "team": team, "opponent": "DAL", "venue": "vs", "epa": 5.0, **stats})
    for season, yards in ((2012, 410), (2021, 350), (2026, 299)):
        for w in range(1, 17):
            add(PM, "Patrick Mahomes", "QB", season, w, "KC", dropbacks=40, completions=25, passing_yards=yards, passing_tds=w % 4)
            add("JA", "Josh Allen", "QB", season, w, "BUF", dropbacks=40, completions=20, passing_yards=yards - 100, interceptions=1)
            add("DH", "Derrick Henry", "RB", season, w, "TEN", carries=20, rushing_yards=150 if season == 2021 else 60)
    add(PM, "Patrick Mahomes", "QB", 2021, 19, "KC", kind="POST", dropbacks=44, completions=33, passing_yards=378)
    return pd.DataFrame(out)


SPECIAL = {k: lower(v) for k, v in fx.extras(pd.DataFrame()).items() if k.startswith(("punter", "returner"))}
GAMES = {"offence": _offence(), "defence": lower(D_GAMES), "kicking": lower(K_GAMES), "punting": SPECIAL["punter_games"],
         "return": SPECIAL["returner_games"]}


def _game(gid, week, kind, day, home, away, hs, aws):
    return dict(game_id=gid, season=2021, week=week, season_type="REG" if kind == "REG" else "POST", game_type=kind, gameday=day, home_team=home,
                away_team=away, home_score=float(hs), away_score=float(aws), overtime=False, has_plays=True)


def _records() -> pd.DataFrame:
    rows = []
    for i, (team, conf, div) in enumerate([("KC", "AFC", "AFC West"), ("LV", "AFC", "AFC West"), ("BUF", "AFC", "AFC East"), ("LA", "NFC", "NFC West")]):
        won = [12, 10, 12, 12][i]
        rows.append(dict(season=2021, team=team, conference=conf, division=div, games=17, wins=won, losses=17 - won, ties=0, win_pct=won / 17,
                         points_for=480.0 - i, points_against=360.0, **{f"{k}_{r}": 3 for k in ("home", "division", "conference") for r in ("wins", "losses", "ties")},
                         is_complete=True, playoff_result=["Lost conference championship", "Missed playoffs", "Lost divisional round", "Won Super Bowl"][i]))
    return pd.DataFrame(rows)


def _picks() -> pd.DataFrame:
    rows = []
    for season in (1985, 2017, 2026):
        for i, (pid, name, pos, team, value) in enumerate([("NONE", "Top Tackle", "T", "BUF", 20.0), (PM, "Patrick Mahomes", "QB", "KC", 115.0),
                                                           (None, "Never Played", "DE", "KC", None)], start=1):
            young = season == 2026
            rows.append(dict(season=season, round=1, pick=i * 5, team=team, player_id=pid, player_name=name, position=pos, position_group=pos, college="State",
                             hall_of_fame=False, all_pros=0, pro_bowls=0, seasons_started=0, games=None if value is None or young else 80.0, last_season=2026.0,
                             career_value=None if young else value, slot_value=None if young else 50.0))
    return pd.DataFrame(rows)


FRAMES = {
    "defender_seasons": D_SEASONS, "kicker_seasons": K_SEASONS, "punter_seasons": SPECIAL["punter_seasons"],
    "returner_seasons": SPECIAL["returner_seasons"], "team_records": _records(), "draft_picks": _picks(),
    "award_winners": pd.DataFrame([
        dict(season=y, award=a, player_id=p, player_name=n, position=pos, team=t) for y, a, p, n, pos, t in [
            (2021, "DPOY", WATT, "T. J. Watt", "LB", "PIT"), (2021, "MVP", PM, "Patrick Mahomes", "QB", "KC"), (2003, "MVP", "PEY", "Peyton Manning", "QB", "IND"),
            (2003, "MVP", "MCN", "Steve McNair", "QB", "TEN"), (2023, "DPOY", REED, "Ed Reed", "S", "BAL"), (2025, "DPOY", WATT, "T. J. Watt", "LB", "PIT"), (2021, "SBMVP", "KUPP", "Cooper Kupp", "WR", "LA")]]),
    "games": pd.DataFrame([_game("2021_05_BUF_KC", 5, "REG", "2021-10-10", "KC", "BUF", 20, 38), _game("2021_22_LA_BUF", 22, "SB", "2022-02-13", "BUF", "LA", 20, 23)]),
    "upcoming_games": pd.DataFrame([dict(game_id="2026_17_BUF_KC", season=2026, week=17, game_type="REG", gameday=dt.date(2027, 1, 3), gametime=dt.time(13), home_team="KC",
                                         away_team="BUF", neutral=False, home_rest=7, away_rest=7)]),
}
CALLS: list[str] = []


def _load(name):
    def load():
        CALLS.append(name)
        return FRAMES[name]
    return load


def find(q):
    CALLS.append(f"all {q.subject.table}")
    return finder.run(q, GAMES[q.subject.table])


LOADERS = {**{n: _load(n) for n in FRAMES}, "find": find}


def _context(**loaders) -> "search.Context":
    teams = pd.DataFrame([dict(team=c, season=y, off_epa_play=0.1, def_epa_play=0.0, net_epa_play=0.1, games=17, off_rank=1, def_rank=1)
                          for c in TEAMS.index for y in (2021, 2026)])
    seasons = pd.concat([SEASONS, SEASONS.head(1).assign(season=1999, player_id="FIRST", player_name="First Passer")], ignore_index=True)
    return search.Context(seasons, TEAMS, teams, (2026, 15), search.Loaders(**loaders))


CTX = _context(**LOADERS)
BARE = _context()  # a snapshot from before any of these datasets


@pytest.fixture(autouse=True)
def _clear():
    CALLS.clear()


def ask(q, ctx=CTX):
    return search.parse(q, ctx)


def interp(a):
    return " | ".join(a.interpretation)


# --- what is loaded ---------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["most passing yards 2021", "best offense 2021", "chiefs 2021", "top 3 rushing yards 2021", "completion percentage 2021", "best quarterback 2026"])
def test_offence_and_team_rankings_load_nothing_new(q):
    ctx = _context(**LOADERS)
    assert ask(q, ctx).kind in {"leaders", "team_rank", "team_season"} and not CALLS


def test_every_game_is_only_read_by_a_question_over_many_games():
    ctx = _context(**LOADERS)
    for q in ("most sacks 2021", "ed reed interceptions", "patrick mahomes 2021", "2021 season", "dpoy 2021", "2017 draft", "bills vs chiefs"):
        assert ask(q, ctx).kind != "unsupported"
    assert not [c for c in CALLS if c.startswith("all ")]
    ask("300 yard passing games 2021", ctx)
    assert "all offence" in CALLS and "all defence" not in CALLS


@pytest.mark.parametrize("q", ["most sacks 2021", "best kicker 2024", "most rushing yards since 2015", "20 sack seasons", "2021 season", "2017 draft",
                               "who has the most sacks", "most playoff passing yards"])
def test_a_missing_dataset_is_said(q):
    a = ask(q, BARE)
    assert a.headline.endswith("aren't in this data snapshot yet."), a.headline
    assert a.table is None


# --- defenders ----------------------------------------------------------------------------------------

def test_sack_leaders_are_the_defenders_pages_rows():
    a = ask("most sacks 2021")
    assert a.kind == "specialists" and a.headline == "Bench Backer had the most sacks among all 4 defenders in 2021: 27.0."
    ref = defence.ranked(defence.everyone(defence.prepare(D_SEASONS), 2021, "ALL"), defence.STATS["sacks"])
    rows, column, low = a.ranked
    ref = ref[ref["sacks"] > 0]
    assert rows["player_name"].tolist() == ref["player_name"].tolist() and rows["rank"].tolist() == ref["rank"].tolist() and not low
    assert "no minimum: only rates need one" in interp(a) and a.readings[0][0] == "most sacks taken 2021"
    assert ask(a.readings[0][0]).table.iloc[0]["sacks"] > 0


def test_interceptions_read_as_caught_unless_the_wording_or_position_says_thrown():
    a = ask("interception leaders 2021")
    assert a.kind == "specialists" and "caught by defenders" in interp(a) and a.headline.startswith("Kyle Pickens and Sam Corners shared the most interceptions")
    assert a.table["rank"].tolist()[:2] == [1, 1]
    question, says = a.readings[0]
    assert "quarterbacks" in says and ask(question).table.iloc[0]["player_name"] == "Josh Allen"
    for q in ("most interceptions thrown 2021", "qb interceptions 2021", "fewest interceptions 2021", "interceptions thrown 2021"):
        assert ask(q).kind == "leaders", q
    assert ask("most interceptions 2021", BARE).kind == "leaders"  # no defenders loaded: only one reading is left


def test_a_players_side_decides_what_the_word_means():
    a = ask("ed reed interceptions")
    assert a.kind == "specialist_seasons" and a.headline == "Ed Reed has 10 interceptions in 26 games, 2004–2005. Best season: 9 in 2004."
    assert ask("josh allen interceptions 2021").headline.startswith("Josh Allen in 2021: 15 interceptions thrown")
    a = ask("josh allen sacks 2021")
    assert "30 sacks taken" in a.headline and "the ones taken" in interp(a)


def test_one_defenders_season():
    a = ask("tj watt 2021")
    assert a.kind == "specialist" and a.headline == "T.J. Watt in 2021: 60 tackles and 22.5 sacks in 15 games." and a.links == {"player": WATT, "side": "defence", "season": 2021}
    values = a.table.set_index("stat")
    assert values.at["Sacks", "value"] == "22.5" and values.at["Sacks", "note"] == "1st of 1 LBs" and values.at["Pressures", "value"] == "30"
    assert "no regular-season defensive stats in 2005" in ask("tj watt 2005").headline


def test_not_recorded_is_said_and_never_a_zero():
    a = ask("most tackles for loss 2005")
    assert a.table is None and a.headline == "Tackles for loss: not recorded 2003–2011, so there is nothing to rank in 2005."
    a = ask("ed reed pressures 2004")
    assert "recorded since 2018" in a.headline and "no figure" in a.headline
    a = ask("ed reed 2004")
    assert a.table.set_index("stat").at["Yards allowed per target", "value"] == "–"


def test_positions_and_teams_narrow_a_ranking():
    assert set(ask("linebacker tackles 2021").table["position_group"]) == {"LB"}
    a = ask("cornerback interceptions 2021")
    assert set(a.table["position_group"]) == {"DB"} and "positions are grouped" in interp(a)
    a = ask("chiefs tackles 2021")
    assert a.table["player_name"].tolist() == ["Kyle Pickens", "Sam Corners"] and "played for the Kansas City Chiefs" in a.headline


# --- kickers ------------------------------------------------------------------------------------------------

def test_best_kicker_is_field_goal_percentage_and_says_so():
    a = ask("best kicker 2024")
    assert a.headline == "Nick Folk had the highest field goal % among 3 qualified kickers in 2024: 100.0 (48 of 48 field goals)."
    assert "no stat named" in interp(a) and "one field goal attempt per team game" in interp(a) and a.table["made"].tolist() == ["48/48", "32/48", "16/32"]
    worst = ask("worst kicker 2024")
    assert worst.ranked[0]["player_name"].tolist() == ["Wide Wright", "Justin Tucker", "Nick Folk"] and worst.ranked[0]["rank"].tolist() == [1, 2, 3]
    assert ask("field goal percentage 2024").table["player_name"].tolist() == a.table["player_name"].tolist()


def test_one_kicker():
    a = ask("justin tucker field goals 2016")
    assert a.headline == "Justin Tucker in 2016: 32 of 32 field goals (100.0%) in 16 games, 1st of 1 kickers."
    a = ask("justin tucker field goal percentage by season")
    assert a.kind == "specialist_seasons" and "64 of 80 field goals (80.0%)" in a.headline and a.table["season"].tolist() == [2016, 2024]
    a = ask("tucker by season")
    assert a.kind == "ambiguous" and a.pages == {"TT": "player", TUCKER: "kickers"} and a.followups[TUCKER] == "justin tucker by season"
    assert ask("tucker field goals by season").links["player"] == TUCKER  # only one Tucker kicks


# --- names on both sides -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("q, side, by, first", [
    ("most punts 2026", "punting", "punts", "Boomer Legg had the most punts among all 2 punters in 2026 (through week 15): 70."),
    ("best punter 2026", "punting", "net_avg", "Al Coffin had the highest net punt average among 2 qualified punters in 2026 (through week 15): 42.0 on 56 punts."),
    ("punt return average 2026", "return", "punt_return_avg", "Zip Dash had the highest punt return average among 1 qualified punt returners in 2026 (through week 15): 12.5 on 28 punt returns."),
    ("best returner 2026", "return", "punt_return_avg", "Zip Dash had the highest punt return average")])
def test_punters_and_returners_are_ranked(q, side, by, first):
    a = ask(q)
    assert a.kind == "specialists" and (a.links["side"], a.links["by"]) == (side, by) and a.headline.startswith(first)
    assert (defence.RULES[side] if "qualified" in first or q.startswith("best") else "no minimum") in a.interpretation[0]


def test_fewest_and_rates_keep_the_minimum():
    a = ask("fewest sacks 2021")
    assert "qualified" in a.headline and "Bench Backer" not in set(a.ranked[0]["player_name"])


def test_a_kind_of_return_nobody_qualified_on_says_the_minimum():
    a = ask("kickoff return average 2026")
    assert a.headline.startswith("No kickoff returners qualify in 2026") and defence.RULES["return"] in a.headline


def test_one_punter_and_one_returner():
    a = ask("boomer legg 2026")
    assert a.kind == "specialist" and a.links["player"] == PUNTER and "net punt average 41.4, on 71 punts" in a.headline
    assert {r["stat"]: r["value"] for _, r in a.table.iterrows()}["Punts"] == "70"
    assert ask("al coffin").links["player"] == OTHER_PUNTER
    assert ask("boomer legg punts by season").kind == "specialist_seasons"
    a = ask("zip dash kick return yards 2026")
    assert a.links["player"] == RETURNER and "90 kickoff return yards" in a.headline and a.links["group"] == "KR"
    assert "5 or more" not in a.headline and "below the qualifier" in " ".join(a.interpretation)


@pytest.mark.parametrize("q, sort, level", [("longest punt", "punt_long", "game"), ("most punt return tds since 2010", "punt_return_tds", "career"),
                                            ("60 yard punts 2026", "punt_long", "game"), ("return yards 2026", "return_yards", "season")])
def test_punts_and_returns_over_many_games(q, sort, level):
    a = ask(q)
    assert a.kind == "finder" and (a.query.sort_stat.key, a.query.level) == (sort, level) and a.table is not None


def test_a_word_that_changes_the_stat_is_never_dropped():
    assert ask("most punt return touchdowns 2026").links["by"] == "punt_return_tds"
    assert ask("most kickoff touchdowns 2026").links["by"] == "kickoff_return_tds"
    for q in ("kicking passing yards 2021", "most kick receiving yards 2021"):
        assert ask(q).kind in ("unsupported", "unknown_name"), q
    assert "isn't held" in ask("longest punt return").headline


@pytest.fixture
def forecast(monkeypatch):
    class Day(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 3, 12, tzinfo=tz)
    monkeypatch.setattr(search.dt, "datetime", Day)
    return _context(**LOADERS, game_estimates=lambda: pd.DataFrame({"GAME_ID": ["2026_17_BUF_KC"], "HOME_WIN_PROB": [0.62]}))


@pytest.mark.parametrize("q", ["who wins tonight", "will the chiefs win", "bills vs chiefs prediction", "next chiefs game", "will the bills beat the chiefs"])
def test_who_will_win_is_the_models_estimate_and_said_to_be(forecast, q):
    a = ask(q, forecast)
    assert a.kind == "games" and a.links == {"matchup": "2026_17_BUF_KC"} and not a.graphic
    assert a.headline == "3 January 2027: Bills at Chiefs, Chiefs 62% (model estimate)." and "not a certainty" in interp(a)


def test_a_game_that_is_not_coming_has_no_estimate(forecast):
    a = ask("bills vs rams prediction", forecast)
    assert a.kind == "unsupported" and "no game left against each other" in a.headline
    assert ask("mahomes prediction", forecast).kind != "games"


def test_defenders_side_by_side_open_in_compare():
    a = ask("sam corners vs ed reed")
    assert a.kind == "compare" and a.links == {"pos": "DB", "p": f"D-CO:2021,{REED}:2005"}
    assert ask("boomer legg vs al coffin").links == {"pos": "P", "p": f"{PUNTER}:2026,{OTHER_PUNTER}:2026"}
    assert ask("sam corners vs boomer legg").kind == "unsupported"  # no group in common


def test_a_nickname_is_read_and_said(monkeypatch):
    assert len(search.NICKNAMES) >= 25 and "megatron" in search.NICKNAMES
    monkeypatch.setitem(search.NICKNAMES, "the wall", "Josh Allen")
    a = ask("the wall 2021")
    assert a.links["player"] == "JA" and "'the wall' read as Josh Allen" in interp(a)
    assert ask("megatron").kind != "player_season"  # not in this data, so not guessed


def test_the_same_name_on_offence_and_defence_is_listed_not_guessed():
    a = ask("justin jefferson 2026")
    assert a.kind == "ambiguous" and [label for _, label in a.options] == ["Justin Jefferson · WR · MIN 2026", "Justin Jefferson · LB · CLE 2026"]
    assert a.pages == {"JJ": "player", JEFF_LB: "defenders"}
    assert ask(a.followups["JJ"]).kind == "player_season" and ask(a.followups[JEFF_LB]).links["player"] == JEFF_LB
    assert ask("justin jefferson 2021").kind == "player_season"  # the season settles it
    assert ask("justin jefferson 100 yard receiving games").query.player == "JJ"  # so does the stat
    assert ask("justin jefferson receiving yards 2026").links["player"] == "JJ" and ask("justin jefferson tackles 2026").links["player"] == JEFF_LB


def test_a_last_name_is_looked_up_on_both_sides():
    a = ask("watt 2021")
    assert {pid for pid, _ in a.options} == {"DW", WATT}
    assert ask("watt sacks 2021").links["player"] == WATT and ask("watt rushing yards 2021").links["player"] == "DW"


def test_the_wrong_side_gets_an_honest_answer():
    a = ask("tj watt passing yards 2021")
    assert a.headline.startswith("T.J. Watt plays defence, so there are no passing yards to show.") and a.kind == "specialist"
    a = ask("derrick henry tackles 2021")
    assert a.kind == "player_season" and a.headline.startswith("Derrick Henry has no tackles here.")
    a = ask("tj watt vs patrick mahomes 2021")
    assert a.kind == "unsupported" and "T.J. Watt plays defence" in a.headline and ask(a.readings[0][0]).links["player"] == WATT
    assert "plays defence" in ask("ed reed third down 2004").headline


def test_a_player_on_both_sides_of_the_ball():
    a = ask("travis hunter 2026")
    assert a.kind == "player_season"
    b = ask(a.readings[0][0])
    assert b.kind == "specialist" and "56 tackles" in b.headline and "isn't ranked" in interp(b)


def test_a_misspelled_defender_is_suggested():
    a = ask("ed reeed 2004")
    assert a.kind == "unknown_name" and REED in [p for p, _ in a.options] and a.pages[REED] == "defenders"


@pytest.mark.parametrize("q, why", [
    ("sacks allowed 2021", "couldn't use 'allowed'"), ("most sacks 99999", "couldn't use '99999'"), ("sacks per game 2021", "season totals"),
    ("tj watt sacks per game 2021", "season totals"), ("kicker stats", "Say what to rank kickers by"), ("most sacks and tackles 2021", "one stat at a time"),
    ("running back tackles 2021", "not RBs"), ("best defense sacks 2021", "Teams aren't ranked"), ("most sacks 1998", "1998 isn't"),
    ("kicker tackles 2024", "don't go together"), ("sacks by season", "Name a player")])
def test_defence_and_kicking_refuse_with_a_reason(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline


# --- the Stat Finder's questions ------------------------------------------------------------------------------------

Q = finder.Query


@pytest.mark.parametrize("q, query", [
    ("QB games with 300+ yards and 3+ TDs since 2010", Q("QB", "game", 2010, filters=(("passing_yards", "gte", 300), ("passing_tds", "gte", 3)), sort="passing_yards")),
    ("300 yard passing games 2021", Q("QB", "game", 2021, 2021, filters=(("passing_yards", "gte", 300),), sort="passing_yards")),
    ("20 sack seasons", Q("DEF", "season", filters=(("sacks", "gte", 20),), sort="sacks")),
    ("2,000 yard rushing seasons", Q("ANY", "season", filters=(("rushing_yards", "gte", 2000),), sort="rushing_yards")),
    ("over 10.5 sacks in a season", Q("DEF", "season", filters=(("sacks", "gte", 11),), sort="sacks")),
    ("most rushing yards since 2015", Q("ANY", "career", 2015, sort="rushing_yards")),
    ("most passing yards ever", Q("QB", "career", sort="passing_yards")),
    ("career sacks", Q("DEF", "career", sort="sacks")),
    ("most receiving yards in a game", Q("ANY", "game", sort="receiving_yards")),
    ("longest field goal", Q("K", "game", sort="fg_long")),
    ("60 yard field goals", Q("K", "game", filters=(("fg_long", "gte", 60),), sort="fg_long")),
    ("most rushing yards 2010s", Q("ANY", "career", 2010, 2019, sort="rushing_yards")),
    ("most sacks from 2010 to 2015", Q("DEF", "career", 2010, 2015, sort="sacks")),
    ("most rushing yards 2010-2015", Q("ANY", "career", 2010, 2015, sort="rushing_yards")),
    ("most interceptions thrown since 2015", Q("QB", "career", 2015, sort="interceptions")),
    ("most playoff passing yards 2021", Q("QB", "season", 2021, 2021, "POST", sort="passing_yards")),
    ("mahomes 400 yard games", Q("QB", "game", filters=(("passing_yards", "gte", 400),), sort="passing_yards", player=PM)),
    ("chiefs 100 yard rushing games since 2015", Q("ANY", "game", 2015, filters=(("rushing_yards", "gte", 100),), sort="rushing_yards", team="KC")),
    ("300 yard passing games against the cowboys", Q("QB", "game", filters=(("passing_yards", "gte", 300),), sort="passing_yards", opponent="DAL")),
    ("best completion percentage since 2015", Q("QB", "career", 2015, sort="completion_pct")),
    ("most sacks last 3 seasons", Q("DEF", "career", 2024, sort="sacks")),
    ("best quarterback ever", Q("QB", "career", sort="epa")),
])
def test_questions_over_many_games_become_a_finder_query(q, query):
    a = ask(q)
    assert a.kind == "finder" and a.query == query, a.query
    # the link holds the same query
    assert finder.parse(a.query.params(), TEAMS.index) == query


def test_a_thresholds_answer_is_the_finders_own_count():
    a = ask("QB games with 300+ yards and 3+ TDs since 2010")
    g = GAMES["offence"]
    n = int(((g["position"] == "QB") & (g["season"] >= 2010) & (g["season_type"] == "REG") & (g["passing_yards"] >= 300) & (g["passing_tds"] >= 3)).sum())
    assert a.headline.startswith(f"{n} QB games with 300+ pass yards and 3+ pass TDs since 2010.") and "read as passing yards" in interp(a)
    assert ask("mahomes 400 yard games").headline.startswith("Patrick Mahomes has 16 games with 400+ pass yards since 1999.")


def test_ever_is_since_1999_and_said_so():
    for q in ("most passing yards ever", "most passing yards all time", "most passing yards in nfl history"):
        a = ask(q)
        assert "since 1999" in a.headline and "read as since 1999, where this data starts" in interp(a) and "all-time" not in a.headline + interp(a)
    assert "Patrick Mahomes has the most pass yards since 1999: 16,944, in 48 games." == ask("most passing yards ever").headline
    assert "starts at 1999" in interp(ask("most rushing yards since 1990")) and "nothing for '1980s'" in ask("most rushing yards 1980s").headline


def test_other_readings_ask_a_question_that_answers():
    for q in ("most passing yards since 2012", "most interceptions in a season", "career sacks", "20 sack seasons"):
        a = ask(q)
        assert a.readings, q
        for question, _ in a.readings:
            assert ask(question).kind == "finder", question


def test_which_yards_is_asked_not_guessed():
    a = ask("300 yard games")
    assert a.kind == "ambiguous" and [says for _, says in a.readings] == ["passing yards", "rushing yards", "receiving yards"] and "all offence" not in CALLS
    assert [ask(q).query.sort for q, _ in a.readings] == ["passing_yards", "rushing_yards", "receiving_yards"]


def test_one_player_over_a_span():
    a = ask("patrick mahomes passing yards since 2021")
    assert a.headline == "Patrick Mahomes has 10,384 pass yards in 32 games since 2021. The best season: 5,600 in 2021." and a.table["season"].tolist() == [2021, 2026]


def test_nothing_found_says_so():
    a = ask("700 yard passing games")
    assert a.kind == "finder" and a.table is None and a.headline == "No QB games with 700+ pass yards since 1999."


@pytest.mark.parametrize("q, why", [
    ("most rushing yards by a rookie since 2015", "couldn't use 'rookie'"), ("fewest rushing yards since 2010", "is 0"), ("best offense ever", "one season at a time"),
    ("most passing yards per game since 2015", "one season at a time"), ("yards per target since 2015", "one season at a time"),
    ("300 passing yards and 2 sacks games as a linebacker", "mixes"), ("tj watt 300 yard passing games", "plays defence"),
    ("josh allen vs mahomes since 2020", "one season at a time"), ("top target share all time", "one season at a time")])
def test_questions_over_many_games_refuse_with_a_reason(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline and not [c for c in CALLS if c.startswith("all ")]


# --- seasons, awards, drafts, matchups ----------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["2021 season", "2021 standings", "best record 2021", "2021-22 season", "2021 playoffs"])
def test_a_season(q):
    a = ask(q)
    assert a.kind == "season" and a.links == {"season": 2021} and "Los Angeles Rams won the 2021 season, beating the Buffalo Bills 23–20 in Super Bowl LVI" in a.headline
    assert a.headline.endswith("Best record: the Kansas City Chiefs, the Buffalo Bills and the Los Angeles Rams at 12–5.") and a.table["rank"].tolist() == [1, 1, 1, 4]


def test_a_divisions_standings():
    a = ask("afc west standings 2021")
    assert a.table["name"].tolist() == ["Kansas City Chiefs", "Las Vegas Raiders"] and "The AFC West in 2021. Won by the Kansas City Chiefs at" in a.headline
    assert "NFL's tiebreakers" in interp(a) and a.table["rank"].tolist() == [1, 2]
    assert "13" not in ask("chiefs record 2021").headline and ask("chiefs record 2021").headline.startswith("Record: 12–5, lost conference championship.")


def test_the_playoff_picture_lists_seeds_only_once_half_a_season_is_played():
    records = FRAMES["team_records"].assign(is_complete=False, playoff_result=None)
    games = FRAMES["games"][FRAMES["games"]["game_type"] == "REG"]
    early, late = (_context(**{**LOADERS, "games": lambda: games, "upcoming_games": lambda: FRAMES["upcoming_games"].iloc[:0],
                               "team_records": lambda n=n: records.assign(games=n)}) for n in (5, 12))
    for q in ("playoff picture 2021", "playoff teams 2021"):
        assert ask(q, late).headline.startswith("If the 2021 season ended now, the playoff seeds, first to last, would be AFC: ")
        assert "; NFC: " in ask(q, late).headline and "ended now" not in ask(q, early).headline
    assert "NFC: " not in ask("afc playoff picture 2021", late).headline
    assert "ended now" not in ask("afc west playoff picture 2021", late).headline


def test_past_award_winners():
    a = ask("dpoy 2021")
    assert a.kind == "award" and a.headline == "T.J. Watt (LB, Pittsburgh Steelers) won the 2021 Defensive Player of the Year award." and a.pages == {WATT: "defenders"}
    assert "Peyton Manning (QB, Indianapolis Colts) and Steve McNair (QB, Tennessee Titans) shared the 2003" in ask("mvp 2003").headline
    assert "Cooper Kupp" in ask("super bowl mvp 2021").headline and "using 2021, the latest one decided" in interp(ask("who won mvp"))
    assert ask("patrick mahomes mvp").headline.endswith("for 2021.") and "hasn't won" in ask("josh allen mvp").headline
    assert "Cooper Kupp" in ask("super bowl 2021 mvp").headline  # not the season's MVP
    assert ask("dpoy winners").table["season"].tolist() == [2025, 2023, 2021]


def test_this_seasons_awards_without_the_race_quote_nothing():
    for q in ("mvp", "who will win mvp", "mvp 2026"):
        a = ask(q)
        assert a.links == {"award": "MVP"} and not re.search(r"\d%", a.headline) and "award_winners" not in q
    races = pd.DataFrame({"AWARD": ["MVP", "DPOY", "DROY", "DPOY"], "PLAYER_ID": [PM, JEFF_LB, JEFF_LB, WATT], "PLAYER_NAME": ["P", "J", "J", "W"],
                          "PROB": [0.44, 0.286, 0.2, 0.1], "SEASON": 2026, "AS_OF_WEEK": 15})
    now, older = (_context(**LOADERS, award_races=lambda d=d: d) for d in (races, races.head(1)))
    for q, award in (("dpoy", "DPOY"), ("who will win defensive rookie of the year", "DROY")):
        a = ask(q, now)
        assert a.kind == "award" and a.links == {"award": award} and "Justin Jefferson, at 2" in a.headline and "(model estimate)" in a.headline
        assert ("Most sacks so far: T.J. Watt, 7.0." if award == "DPOY" else "Most sacks by a rookie so far") in a.headline or award == "DROY"
        a = ask(q, older)  # data from before the defensive races: true, and past winners are still offered
        assert a.kind == "unsupported" and "race isn't in the data loaded here yet" in a.headline
        assert award != "DPOY" or ask(a.readings[0][0]).kind == "award"  # this data holds past DPOY winners only
    a = ask("comeback player of the year", now)
    assert a.kind == "unsupported" and "doesn't cover this award" in a.headline and "offensive awards only" not in a.headline


def test_drafts():
    a = ask("best draft picks 2017")
    assert a.kind == "draft" and a.links == {"season": 2017} and "Patrick Mahomes (QB, pick 10, Kansas City Chiefs), career value 115 where that pick usually returns 50" in a.headline
    assert a.table["over"].tolist() == [65.0, -30.0, -50.0] and a.pages == {PM: "player"}
    worst = ask("worst draft picks 2017")
    assert "Never Played (DE, pick 15, Kansas City Chiefs), never played" in worst.headline and worst.table["over"].tolist() == [-50.0, -30.0, 65.0]
    a = ask("chiefs draft")
    assert a.links == {"team": "KC", "from": 2008, "to": 2017} and set(a.table["team"]) == {"KC"}
    a = ask("2026 draft")
    assert "too early" in a.headline and not a.graphic
    assert ask("1985 draft").kind == "draft"  # drafts go back further than the games


@pytest.mark.parametrize("q, why", [("1979 draft", "1979 isn't"), ("best draft picks ever", "one class or one team"), ("tom brady draft", "couldn't use 'tom', 'brady'"),
                                    ("chiefs bills draft", "one class or one team")])
def test_drafts_refuse_with_a_reason(q, why):
    a = ask(q)
    assert a.kind == "unsupported" and why in a.headline


def test_two_teams_with_a_game_to_come_offer_the_preview():
    a = ask("bills vs chiefs")
    assert a.kind == "games" and "Bills 38, Chiefs 20" in a.headline and a.links["matchup"] == "2026_17_BUF_KC" and "week 17 of 2026" in interp(a)
    assert ask("bills vs chiefs 2026").links["matchup"] == "2026_17_BUF_KC"  # none played yet this season
    assert "matchup" not in ask("bills vs chiefs 2021").links and "matchup" not in ask("bills vs rams").links
    assert ask("bills chiefs next game").headline == "The Buffalo Bills visit the Kansas City Chiefs in week 17 of 2026, on 3 January 2027."


@pytest.mark.parametrize("q", ["<script>alert(1)</script> most sacks 2021", "sacks'; drop table x; --", "²⁰²¹ sacks", "0 0 0 yard games", "+ + 300", "300+", "since", "since 2015",
                               "top 0 sacks 2021", "draft draft draft", "afc", "sacks sacks 2021", "٣٠٠ yard passing games", "5" * 150 + " yards"])
def test_odd_input_never_breaks(q):
    a = ask(q)
    assert a.headline and a.kind in {"unsupported", "unknown_name", "ambiguous", "specialists", "finder", "season", "draft", "player_season"}


# --- the page and its graphics ---------------------------------------------------------------------------------------------

PAGE = [("most sacks 2026", f"defenders?player={RUSHER}&amp;season=2026", "Max Rusher"),
        ("interception leaders 2026", f"defenders?player={CORNER}&amp;season=2026", "Lee Corner"),
        ("best kicker 2026", f"kickers?player={KICKER}&amp;season=2026", "Bud Boots"),
        ("max rusher 2026", f"defenders?player={RUSHER}&amp;season=2026", "14.0 sacks"),
        ("max rusher sacks", "defenders?player=", "22.5 sacks"),
        ("bud boots points by season", "kickers?player=", "points in"),
        ("QB games with 200+ yards since 2025", "stat-finder?who=QB&amp;level=game", "QB games with 200+ pass yards"),
        ("most rushing yards in a season", "records?side=offence&amp;level=season", "Runner 5"),
        ("2025 season", "season?season=2025", "Best record"), ("dpoy 2025", f"defenders?player={RUSHER}", "Max Rusher"),
        ("2018 draft", "draft?season=2018", "career value"), ("bills vs chiefs", "matchups?game=2026_15_KC_BUF", "due to play")]


@pytest.mark.parametrize("q, link, words", PAGE)
def test_the_page_answers_links_and_draws(run_app, published, q, link, words):  # noqa: F811
    for snap in (None, published):
        at = run_app("views/search.py", {"q": q}, snapshot_from=snap)
        assert not _errors(at), _errors(at)
        html, text = _html(at), _words(at)
        assert link in html, (link, re.findall(r'href="([^"]+)"', html))
        assert words in text
    made = re.findall(r'class="gw-make" href="(studio\?[^"]+)"', html)
    from studio import model, sources
    x = search_now().parse(q, sources.search_context(sys.modules["warehouse"].data_version(), sys.modules["warehouse"]))
    if x.kind == "award" or x.kind == "games" and len(x.table) > 1:
        assert not made
        return
    assert len(made) == 1
    built = sources.make(model.parse(dict(parse_qsl(urlsplit(unescape(made[0])).query))), sys.modules["warehouse"])
    c = built.content
    assert c.templates() and built.page == "Search"
    if x.ranked and x.kind in ("specialists", "finder"):
        rows, column, _ = x.ranked
        assert [r.name for r in c.rows][:10] == rows["player_name"].astype(str).tolist()[:10]
        assert [r.rank for r in c.rows][:10] == rows["rank"].tolist()[:10] and [r.value for r in c.rows][:10] == [float(v) for v in rows[column]][:10]
        assert c.rows[0].text in text
    if x.kind == "specialist":
        assert c.card.figures[0].text in text
    if x.kind == "specialist_seasons":
        assert [y for _, y in c.trend.lines[0].points] == [float(v) for v in x.table.sort_values("season")[x.ranked[1]]]


def search_now():
    return sys.modules["search"]  # run_app loads the app's modules afresh


def test_the_finders_table_here_is_the_stat_finders(run_app):  # noqa: F811
    here = run_app("views/search.py", {"q": "most rushing yards in a season"})
    href = re.search(r'href="(stat-finder\?[^"]+)"', _html(here))[1]
    there = run_app("views/finder.py", dict(parse_qsl(urlsplit(unescape(href)).query)))

    def rows(at):
        body = re.search(r"<tbody>.*?</tbody>", _html(at), re.S)[0]
        return re.findall(r"<tr[^>]*>.*?</tr>", body, re.S)[:5]
    strip = lambda r: re.sub(r"<[^>]+>|\s+", " ", r).split()  # noqa: E731
    assert [strip(r) for r in rows(here)] == [strip(r) for r in rows(there)]


def test_the_page_on_an_empty_warehouse_or_an_odd_question(run_app):  # noqa: F811
    assert not _errors(run_app("views/search.py", {"q": "most sacks 2026"}, empty=True))
    html = _html(run_app("views/search.py", {"q": "<img src=x onerror=alert(1)> sacks 2026"}))
    assert "<img src=x" not in html


# --- limits, negations and ties -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, op, value", [
    ("no more than 5", "lte", 5), ("not more than 5", "lte", 5), ("no fewer than 5", "gte", 5), ("not less than 5", "gte", 5), ("up to 5", "lte", 5),
    ("under 5", "lte", 4), ("over 5", "gte", 6), ("at least 5", "gte", 5), ("at most 5", "lte", 5), ("not over 5", "lte", 5), ("max 5", "lte", 5), ("min 5", "gte", 5),
    ("5+", "gte", 5), ("5", "gte", 5), ("0", "lte", 0), ("no", "lte", 0), ("zero", "lte", 0), ("without any", "lte", 0), ("0 or more", "gte", 0)])
def test_how_a_limit_is_worded(said, op, value):
    q = ask(f"qb seasons with {said} interceptions and 30 passing tds").query
    assert q.filters == (("interceptions", op, value), ("passing_tds", "gte", 30)), q.filters
    # ranked by what there should be a lot of, the most first
    assert q.sort == ("passing_tds" if op == "lte" else "interceptions") and q.descending


def test_a_bare_zero_means_none():
    g = GAMES["offence"]
    n = int(((g["position"] == "QB") & (g["season_type"] == "REG") & (g["passing_yards"] >= 200) & (g["interceptions"] == 0)).sum())
    assert n < int(((g["position"] == "QB") & (g["season_type"] == "REG") & (g["passing_yards"] >= 200)).sum())
    for said in ("and 0 interceptions games", "and no interceptions games", "without an interception games", "without throwing an interception games"):
        assert ask(f"200 passing yards {said}").headline.startswith(f"{n} QB games with 200+ pass yards and no interceptions thrown since 1999."), said


@pytest.mark.parametrize("q", ["most sacks not by tj watt 2021", "best quarterback not named mahomes 2021", "no 300 yard games", "who didn't throw an interception 2021",
                               "players who never had 300 passing yards", "300 yard games without 3 tds", "most passing yards except mahomes 2021", "mvp not josh allen 2021"])
def test_any_other_negation_is_refused(q):
    a = ask(q)
    assert a.kind == "unsupported" and "turn the question around" in a.headline and not CALLS


def test_the_number_sign_is_not_a_negation():
    assert ask("No. 1 defense 2021").kind == "team_rank"


def test_or_and_wins_are_not_dropped():
    assert "not 'or'" in ask("300 passing yards or 100 rushing yards games").headline
    assert "couldn't use 'wins'" in ask("300 yard passing games in wins").headline


def test_at_least_does_not_turn_a_ranking_around():
    a = ask("qb games with at least 200 passing yards")
    assert a.query.descending and a.table["passing_yards"].is_monotonic_decreasing
    assert not ask("fewest passing yards games with at least 200 passing yards").query.descending


def test_points_are_a_kickers():
    for q in ("most points ever", "most points in a season"):
        a = ask(q)
        assert "the most kicking points" in a.headline and "touchdown scorers aren't in this list" in interp(a) and "most points" not in a.headline + interp(a)
    assert "most kicking points among" in ask("most points 2024").headline and "kicking points" in ask("nick folk points 2024").headline
    assert ask("derrick henry points 2021").headline.startswith("Derrick Henry has no kicking points here.")
    assert "10+ kicking points" in ask("10 point games").headline


def test_ties_are_counted_over_every_row_not_the_ones_held():
    def capped(q):  # as finderui.answer hands it over
        r = finder.run(q, GAMES[q.subject.table])
        r.rows = r.rows.assign(tied=r.rows["rank"].map(r.rows["rank"].value_counts())).head(2)
        return r
    ctx = _context(**{**LOADERS, "find": capped})
    d = GAMES["offence"]
    d = d[(d["season_type"] == "REG") & (d["position"] == "QB")]
    n = int((d["passing_tds"] == 3).sum())
    assert n > 2 and ask("most passing tds in a game", ctx).headline == f"{n} games share the most pass TDs in a game since 1999: 3."
    assert ask("qb games with 300 passing yards and 1 passing td", ctx).headline.endswith(f" The highest: 410 pass yards, in {int(((d.passing_yards == 410) & (d.passing_tds >= 1)).sum())} games.")
    assert "3 seasons share" in ask("most interceptions thrown in a season", ctx).headline  # one player's three seasons, two of them held


def test_safeties_the_score_and_safeties_the_position():
    for q in ("most safeties since 1999", "career safeties leaders", "most safeties in a game"):
        a = ask(q)
        assert a.query.sort == "safeties" and "not the position" in interp(a) and a.readings[-1][1] == "the best players at safety", q
        assert "defensive backs" in interp(ask(a.readings[-1][0])).lower()
    assert ask("most safeties 2021").links["by"] == "safeties"
    assert ask("best safeties 2021").links["group"] == ask("safeties tackles 2021").links["group"] == "DB"
    assert ask("ed reed safeties").headline == "Ed Reed has 0 safeties in 26 games, 2004–2005."


# --- a season under way, and the names of the time -------------------------------------------------------------------------------

def _postseason(played: bool, scheduled: bool) -> "search.Context":
    """2021 with its regular season over and the Super Bowl still to come: is_complete is false until then."""
    games = FRAMES["games"][FRAMES["games"]["game_type"] == "REG"]
    if played:
        games = pd.concat([games, pd.DataFrame([_game("2021_20_BUF_KC", 20, "DIV", "2022-01-23", "KC", "BUF", 42, 36)])])
    final = pd.DataFrame([dict(game_id="2021_22_LA_KC", season=2021, week=22, game_type="SB", gameday=dt.date(2022, 2, 13), gametime=dt.time(18), home_team="KC",
                               away_team="LA", neutral=True, home_rest=14, away_rest=14)])
    frames = {"team_records": FRAMES["team_records"].assign(is_complete=False, playoff_result=None), "games": games,
              "upcoming_games": final if scheduled else final.iloc[:0]}
    return _context(**{**LOADERS, **{n: (lambda d=d: d) for n, d in frames.items()}})


@pytest.mark.parametrize("played, scheduled", [(True, True), (False, True), (True, False)])
def test_a_part_finished_postseason(played, scheduled):
    ctx = _postseason(played, scheduled)
    a = ask("2021 season", ctx)
    assert a.headline.startswith("The 2021 regular season is over and the playoffs are still being played. Best record: ") and "so far" not in a.headline
    assert ask("afc west standings 2021", ctx).headline == "The AFC West in 2021. Won by the Kansas City Chiefs at 12–5."


def test_a_regular_season_under_way_still_says_so():
    assert "is through week 5. Best record so far" in ask("2021 season", _postseason(False, False)).headline
    assert "The AFC West in 2021 through week 5." in ask("afc west standings 2021", _postseason(False, False)).headline


def test_drafts_use_the_names_of_the_time():
    picks = FRAMES["draft_picks"]
    old = pd.concat([picks, picks[picks["season"] == 1985].assign(team=["LV", "TEN", "ARI"])])
    ctx = _context(**{**LOADERS, "draft_picks": lambda: old})
    assert "the Los Angeles Raiders' picks in the 1985 draft" in ask("raiders draft 1985", ctx).headline
    a = ask("oilers draft 1985", ctx)
    assert "the Houston Oilers' picks" in a.headline and a.links["team"] == "TEN" and "now called the Tennessee Titans" in interp(a)
    for q in ("st louis cardinals draft 1985", "st louis draft 1985"):
        assert ask(q, ctx).links["team"] == "ARI", q
    a = ask("1985 draft", ctx)
    assert {"Los Angeles Raiders", "Houston Oilers", "St. Louis Cardinals"} <= set(a.table["team_name"])
    assert any("Oilers" in x for x in a.ranked[0]["detail"])


def test_the_old_names_are_the_seeds():
    seed = pd.read_csv(ROOT / "dbt/gridiron/seeds/team_names.csv")
    assert set(search.OLD_NAMES) == set(seed[["team", "team_name", "first_season", "last_season"]].itertuples(index=False, name=None))


def test_a_missing_dataset_is_said_in_a_sentence():
    assert ask("20 sack seasons", BARE).headline == "Games since 1999 aren't in this data snapshot yet."


def test_small_phrasings_people_really_type():
    assert ask("2025").kind == ask("2025 season").kind == "season" and ask("2025").headline == ask("2025 season").headline
    assert ask("fg% 2024").headline == ask("field goal percentage 2024").headline != ""
    assert ask("fg% 2024").kind not in ("unsupported", "unknown_name")


def test_dates_are_written_as_the_rest_of_the_site_writes_them():
    import re
    for q in ("super bowl 2016", "bills vs chiefs 2021"):
        a = ask(q)
        words = a.headline + " ".join(a.interpretation) + ("" if a.table is None else a.table.to_csv())
        assert not re.search(r"\b(19|20)\d\d-\d\d-\d\d\b", words), q


def test_what_fans_call_a_team_and_a_kick():
    for short, name in (("niners", "San Francisco 49ers"), ("bucs", "Tampa Bay Buccaneers"), ("pats", "New England Patriots"),
                        ("jags", "Jacksonville Jaguars")):
        assert ask(f"{short} 2024").interpretation[0].startswith(f"Team season · {name}")
    assert ask("xp% 2024").headline == ask("extra point percentage 2024").headline
    assert ask("xp% 2024").kind not in ("unsupported", "unknown_name")


def test_one_game_in_the_playoffs_is_a_game_and_not_a_playoff_career():
    a = ask("most rushing yards in a playoff game since 1999")
    assert (a.query.level, a.query.season_type) == ("game", "POST")
    assert (ask("most rushing yards in the playoffs").query.level, ask("most rushing yards in a game").query.season_type) == ("career", "REG")


def test_punts_inside_the_20_are_punts_and_not_the_red_zone():
    a = ask("most punts inside the 20 in 2026")
    assert a.kind == "specialists" and "punts inside the 20" in a.headline


def test_defenders_ranked_in_different_groups_say_so_and_offer_each_ones_season():
    a = ask("sam corners vs t.j. watt 2021")
    assert a.kind == "unsupported" and "ranked apart" in a.headline and "QBs" not in a.headline
    assert [q for q, _ in a.readings] == ["sam corners 2021", "t.j. watt 2021"]


def test_every_nickname_in_a_question_is_read(monkeypatch):
    monkeypatch.setattr(search, "NICKNAMES", {"the wall": "Ed Reed", "sammy": "Sam Corners"})
    text, notes = search._nicknames("sammy vs the wall", CTX)
    assert text == "sam corners vs ed reed" and notes == ["'the wall' read as Ed Reed", "'sammy' read as Sam Corners"]
    assert search._nicknames("sam corners 2021", CTX) == ("sam corners 2021", [])


def test_a_stat_named_alone_asks_for_the_most_even_when_less_is_better():
    assert "had the most" in ask("touchbacks 2026").headline and "fewest" in ask("best touchbacks 2026").headline


def test_the_length_of_one_return_is_refused_not_read_as_a_season_total():
    for q in ("longest punt return ever", "zip dash 50 yard punt returns"):
        a = ask(q)
        assert a.kind == "unsupported" and "How far a single return went" in a.headline
    assert ask("punt return yards 2026").kind == "specialists"


# --- one team's games ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["did the chiefs win", "who won the chiefs game", "chiefs score", "chiefs game", "chifes result"])
def test_a_teams_last_result_and_next_game(forecast, q):
    a = ask(q, forecast)
    assert a.kind == "games" and a.links == {"teams": ["KC"], "season": 2021, "game": "2021_05_BUF_KC", "matchup": "2026_17_BUF_KC"}
    assert a.headline == ("The Kansas City Chiefs lost to the Buffalo Bills 38–20 (week 5, 10 October 2021). "
                          "Next: Bills at Chiefs (week 17, 3 January 2027), Chiefs 62% (model estimate).")


@pytest.mark.parametrize("q", ["when do the chiefs play next", "chiefs schedule"])
def test_the_next_game_comes_first_when_it_is_asked_for(forecast, q):
    assert ask(q, forecast).headline.startswith("Next: Bills at Chiefs")


def test_one_week_and_a_past_season_of_a_team(forecast):
    assert ask("bills week 5 score 2021", forecast).links["game"] == "2021_05_BUF_KC"
    assert ask("chiefs week 17 game", forecast).links["matchup"] == "2026_17_BUF_KC"
    assert ask("chiefs week 9 result", forecast).headline == "The Kansas City Chiefs have no game in week 9 of 2026."
    a = ask("bills results 2021", forecast)
    assert a.headline == "The Buffalo Bills went 1–0 in the 2021 regular season and 0–1 in the playoffs." and len(a.table) == 2


def test_a_team_question_about_something_else_is_not_its_last_result(forecast):
    assert ask("bills highest score", forecast).kind == "team_season" and ask("bills 2021", forecast).kind == "team_season"
    assert "Record: 12–5" in ask("how many games did the bills win 2021", forecast).headline
    assert ask("rams game", _context(**{k: v for k, v in LOADERS.items() if k != "upcoming_games"})).headline.endswith("No game to come is on the schedule loaded.")


def test_the_page_draws_the_new_answers(run_app):  # noqa: F811
    html = _html(run_app("views/search.py", {"q": "opoy 2026"}))
    assert "model estimate" in html and "awards?award=OPOY" in html
    for q, says in (("buffalo bills game", "matchups?game="), ("josh allen career", "player?player="), ("best defense last 2 years", "together")):
        at = run_app("views/search.py", {"q": q})
        assert not _errors(at) and says in _html(at), q
