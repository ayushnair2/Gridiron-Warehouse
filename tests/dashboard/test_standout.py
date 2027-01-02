"""Where They Rank: the rules on small made-up seasons, the page, its graphics and the questions Search takes.

test_standout_oracle.py checks the ranks themselves against a calculation of its own."""

import re
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import finder  # noqa: E402
import standout as so  # noqa: E402
from fake_extras import CORNER, KICKER, RUSHER  # noqa: E402
from test_app import ALLEN, _errors, _html, _words, published, run_app  # noqa: E402,F401
from test_finder import BASE  # noqa: E402
from test_search import GAMES, SEASONS, TEAMS, search, teamstats  # noqa: E402

LATEST = 2026


def game(pid, week, season=LATEST, st="REG", pos="WR", team="KC", **kw):
    return {"player_id": f"00-{pid:07d}", "player_name": f"P{pid}", "position": pos, "season": season, "week": week, "season_type": st,
            "game_id": f"{season}_{week:02d}_LV_{team}", "team": team, "opponent": "LV", "venue": "vs", **BASE, **kw}


def schedule(rows):
    d = pd.DataFrame(rows).drop_duplicates("game_id")
    day = pd.Timestamp("2026-09-10")
    return pd.DataFrame({"game_id": d["game_id"], "season": d["season"], "season_type": d["season_type"], "home_team": d["team"], "away_team": "LV",
                         "gameday": [str((day + pd.DateOffset(years=int(y) - 2026, weeks=int(w) - 1)).date()) for y, w in zip(d["season"], d["week"])]})


def field(n=30, weeks=17, **kw):
    """n receivers with 100, 99, 98 ... yards a game."""
    return [game(i + 1, w, receiving_yards=100 - i, receptions=5, targets=8, **kw) for i in range(n) for w in range(1, weeks + 1)]


def ask(rows, pid=1, **k):
    d, plan = pd.DataFrame(rows), schedule(rows)
    a = so.Ask(f"00-{pid:07d}", **k)
    return so.find(a, ["offence"], lambda t, w: so.totals(t, d, w, plan), LATEST, f"P{pid}")


def line(found, key):
    return next((x for x in [*found.lines, *(y for x in found.lines for y in x.also), *found.closest] if x.stat.key == key), None)


# --- standings ----------------------------------------------------------------------------

@pytest.mark.parametrize("top, of, n", [("10p", 61, 6), ("10p", 20, 2), ("10p", 19, 0), ("25p", 39, 9), ("1", 5, 1), ("1", 4, 0), ("3", 6, 3),
                                        ("3", 5, 0), ("10", 20, 10), ("10", 19, 0)])
def test_how_many_places_a_standing_has(top, of, n):
    assert so.places(top, of) == n


def test_a_tie_too_wide_for_the_standing_does_not_count():
    rows = [r | {"receiving_tds": int(r["player_id"][-2:]) <= 12 and r["week"] == 1} for r in field()]
    assert line(ask(rows, top="3"), "receiving_tds") is None or not ask(rows, top="1").lines or all(x.stat.key != "receiving_tds" for x in ask(rows, top="3").lines)
    found = ask(rows, top="25p")  # 12 share first, and a quarter of 30 is 7
    assert all(x.stat.key != "receiving_tds" for x in found.lines)
    two = [r | {"receiving_tds": int(r["player_id"][-2:]) <= 2 and r["week"] == 1} for r in field()]
    x = line(ask(two, pid=2, top="1"), "receiving_tds")
    assert (x.rank, x.tied, x.place, x.leaders) == (1, 2, "tied 1st of 30", ("P1",))


def test_better_players_with_fewer_games_still_count():
    rows = field() + [game(99, w, receiving_yards=900) for w in (1, 2)]  # 1,800 yards in two games
    found = ask(rows, top="3")
    assert line(found, "receiving_yards").place == "2nd of 31" and line(found, "receiving_yards").leaders == ("P99",)
    assert line(ask(rows, pid=99, top="1"), "receiving_yards").rank == 1


def test_weaknesses_are_rates_and_things_to_avoid_never_low_totals():
    rows = [game(i, w, pos="QB", dropbacks=30, completions=10 + i, passing_yards=100 + i, interceptions=int(i == 4)) for i in range(1, 25) for w in range(1, 18)]
    keys = {x.stat.key for x in [*ask(rows, pid=1, weak=True).lines, *(y for x in ask(rows, pid=1, weak=True).lines for y in x.also)]}
    assert "completion_pct" in keys and not keys & {"passing_yards", "passing_tds", "completions"}
    x = line(ask(rows, pid=4, weak=True, top="1"), "interceptions")
    assert x.place == "worst of 24" and x.name == "Most interceptions thrown"
    assert all(x.stat.key != "interceptions" for x in ask(rows, pid=5, top="1").lines)  # 23 share none at all


def test_another_positions_job_and_mere_use_are_left_out():
    rows = [r | {"rushing_tds": 1, "carries": 2} if r["player_id"] == "00-0000001" else r for r in field()]
    keys = {x.stat.key for x in [*ask(rows).lines, *(y for x in ask(rows).lines for y in x.also)]}
    assert "receiving_yards" in keys and not keys & {"rushing_tds", "carries", "passing_yards"}


def test_stats_that_say_the_same_are_one_row():
    found = ask(field())
    kinds = [x.stat.key for x in found.lines]
    assert "receiving_yards" in kinds and "scrimmage_yards" not in kinds
    assert "scrimmage_yards" in {y.stat.key for x in found.lines if x.stat.key == "receiving_yards" for y in x.also}


# --- windows ------------------------------------------------------------------------------

def test_last_games_are_each_players_own_and_need_a_game_this_season():
    rows = field(weeks=6) + [game(50, w, season=2020, receiving_yards=999) for w in range(1, 11)] + [game(51, w, receiving_yards=500) for w in (1, 2)] \
        + [game(1, w, season=2025, receiving_yards=1) for w in range(1, 11)]
    found = ask(rows, when="last", games=5, top="1")
    x = line(found, "receiving_yards")
    assert x.value == 500 and x.of == 30 and x.least == 5 and found.short == 1  # not the retired one, nor the two-game one
    assert ask(rows, pid=50, when="last", games=5).status and ask(rows, pid=51, when="last", games=5).status


def test_last_games_say_their_dates_and_how_many_are_this_seasons():
    rows = field(weeks=6) + [game(1, w, season=2025, receiving_yards=1) for w in range(1, 11)]
    found = ask(rows, when="last", games=8)
    assert (found.began, found.ended, found.this_season) == ("2025-11-05", "2026-10-15", 6)
    text = so.last_games_text(8, found.began, found.ended, found.this_season, LATEST)
    assert text == "5 November 2025 to 15 October 2026, 6 of the 8 in the 2026 season"
    assert so.last_games_text(3, "2026-10-01", "2026-10-15", 3, LATEST).endswith("all in the 2026 season")
    assert not ask(rows).began  # a season needs no such note


def test_a_game_missing_from_the_schedule_leaves_the_dates_out():
    rows = field(weeks=6)
    d, plan = pd.DataFrame(rows), schedule(rows).iloc[1:]
    found = so.find(so.Ask("00-0000001", when="last", games=6), ["offence"], lambda t, w: so.totals(t, d, w, plan), LATEST, "P")
    assert found.lines and not found.began


def test_dates_cut_by_the_day_and_the_minimum_shrinks_with_the_window():
    found = ask(field(), when="dates", start="2026-09-10", end="2026-09-24")
    x = line(found, "receiving_yards")
    assert x.value == 300 and found.games == 3 and x.least == 1
    rate = line(ask(field(), pid=3, when="dates", start="2026-09-10", end="2026-11-05", top="25p"), "catch_pct")
    assert rate is None or rate.least == round(60 * 9 / 17)
    assert so.when_text(so.Ask(when="dates", start="2026-09-10", end="2026-09-10"), LATEST) == "on 10 September 2026"


def test_the_minimum_for_a_whole_season_is_the_stat_finders():
    d = pd.DataFrame(field())
    t = so.totals("offence", d, so.Window(LATEST, LATEST), schedule(field()))
    assert t.share == 1 and t.least(finder.OFFENCE["catch_pct"].floor) == 60 and t.regular == 8


def test_somebody_who_plays_both_ways_is_told_so_and_offered_the_other_side():
    rows = field()
    tackles = pd.DataFrame([{**{c: 0 for s in finder.DEFENCE.values() for c in s.inputs}, "missed_tackles": 0, "tackles": 3, "interceptions": 1,
                             **{k: r[k] for k in ("player_id", "player_name", "position", "season", "week", "season_type", "game_id", "team", "opponent", "venue")}}
                            for r in rows if int(r["player_id"][-2:]) <= 6])
    frames, plan = {"offence": pd.DataFrame(rows), "defence": tackles}, schedule(rows)
    get = lambda a: so.find(a, ["offence", "defence"], lambda t, w: so.totals(t, frames[t], w, plan), LATEST, "P")  # noqa: E731
    a = so.Ask("00-0000006")
    assert get(a).both_ways and so.easier(a, [LATEST], LATEST, get(a).both_ways)[0].versus == "all"
    assert any(x.table == "defence" for x in get(so.Ask("00-0000006", "25p", "all")).closest) or "everyone with a defensive stat" in get(so.Ask("00-0000006", versus="all")).groups


def test_one_punt_does_not_make_a_punter():
    rows = field()
    punts = pd.DataFrame([{**{c: 1 for c in ("punts", "punt_yards", "net_yards", "punts_blocked", "inside_20", "touchbacks", "fair_catches", "return_yards_allowed", "punt_long")},
                           **{k: r[k] for k in ("player_id", "player_name", "season", "week", "season_type", "game_id", "team", "opponent", "venue")}} for r in rows
                          if int(r["player_id"][-2:]) != 1 or r["week"] == 1])
    frames, plan = {"offence": pd.DataFrame(rows), "punting": punts}, schedule(rows)
    groups = lambda pid: so.find(so.Ask(pid), ["offence", "punting"], lambda t, w: so.totals(t, frames[t], w, plan), LATEST, "P").groups  # noqa: E731
    assert groups("00-0000001") == ["wide receivers"] and groups("00-0000002") == ["wide receivers", "punters"]


def test_position_is_the_one_played_in_the_window():
    rows = field() + [game(70, w, season=2025, pos="WR", receiving_yards=10) for w in range(1, 18)] + [game(70, w, pos="TE", receiving_yards=10) for w in range(1, 18)]
    plan, d = schedule(rows), pd.DataFrame(rows)
    group = lambda w: so.group_of("00-0000070", "offence", "position", so.totals("offence", d, w, plan)).label  # noqa: E731
    assert group(so.Window(2025, 2025)) == "wide receivers" and group(so.Window(2026, 2026)) == "tight ends"


def test_a_stat_not_recorded_all_through_is_left_out_and_named():
    row = {"player_id": "00-0000001", "player_name": "D", "position": "DE", "team": "KC", "opponent": "LV", "venue": "@",
           **{c: 0 for c in ("tackles", "solo_tackles", "sacks", "interceptions", "interception_yards", "passes_defended", "forced_fumbles", "fumble_recoveries",
                             "defensive_tds", "safeties", "snaps", "missed_tackles", "pressures", "targets", "yards_allowed", "tackles_for_loss", "qb_hits")}}
    rows = [row | {"player_id": f"00-{i:07d}", "season": y, "week": w, "season_type": "REG", "game_id": f"{y}_{w:02d}_LV_KC", "sacks": i, "tackles_for_loss": 1.0 * i}
            for i in range(1, 11) for y in (2011, 2012) for w in range(1, 17)]
    d, plan = pd.DataFrame(rows), schedule(rows)
    get = lambda **k: so.find(so.Ask("00-0000010", top="1", **k), ["defence"], lambda t, w: so.totals(t, d, w, plan), 2012, "D")  # noqa: E731
    both, one = get(when="range", first=2011, last=2012), get(when="season", first=2012, last=2012)
    assert "Tackles for loss" in both.unrecorded and all(x.stat.key != "tackles_for_loss" for x in both.lines)
    assert any(x.stat.key == "tackles_for_loss" for x in one.lines)


def test_a_career_is_not_called_weak_for_being_long():
    rows = [game(i, w, season=y, pos="QB", dropbacks=40, completions=20 + i % 5, passing_yards=200, interceptions=1 + i % 2, sacks=2)
            for i in range(1, 25) for y in (2024, 2025, 2026) for w in range(1, 18) if y == 2026 or i < 5]
    keys = lambda f: {x.stat.key for x in [*f.lines, *f.closest]}  # noqa: E731
    long = ask(rows, pid=1, weak=True, when="ever", top="25p")
    assert not keys(long) & {"interceptions", "sacks"} and "Interceptions thrown" in long.by_season
    assert "interceptions" in {x.stat.key for x in [*ask(rows, pid=1, weak=True, top="25p").closest, *ask(rows, pid=1, weak=True, top="25p").lines]} or not ask(rows, pid=1, weak=True).by_season


def test_a_rate_is_never_worked_out_from_one_or_two():
    t = so.Totals(pd.DataFrame(), {}, playoffs=1, window=so.Window(2025, 2025, season_type="POST"))
    assert t.least(finder.KICKING["fg_pct_40_49"].floor) == 3 and t.regular == 2


# --- addresses ----------------------------------------------------------------------------

@pytest.mark.parametrize("a", [
    so.Ask("00-0000001"), so.Ask("00-0000001", "10p", "wider", "range", 2020, 2024, season_type="ALL", weak=True), so.Ask("00-0000001", when="last", games=7),
    so.Ask("00-0000001", "1", "all", "dates", start="2026-09-10", end="2026-10-01"), so.Ask("00-0000001", when="season", first=2003, last=2003), so.Ask("00-0000001", when="ever")])
def test_the_address_round_trips(a):
    assert so.parse(a.params(), LATEST) == a


@pytest.mark.parametrize("bad", [{"player": "x' or 1=1"}, {"top": "7"}, {"vs": "<b>"}, {"when": "dates"}, {"when": "dates", "start": "2026-99-99", "end": "2026-10-01"},
                                 {"when": "x"}, {"type": "PRE"}, {"weak": "yes"}, {"n": "²"}])
def test_nothing_unknown_gets_through_the_address(bad):
    assert so.parse(bad, LATEST) == so.Ask()


def test_the_stat_finder_link_holds_the_same_ranking():
    rows = [game(i, w, pos="QB", dropbacks=30, completions=10 + i % 9, passing_yards=200 + i, interceptions=i % 3) for i in range(1, 25) for w in range(1, 11)]
    d = pd.DataFrame(rows)
    for weak in (False, True):
        found = ask(rows, pid=7, weak=weak, top="25p")
        for x in [*found.lines, *found.closest]:
            q = so.query(x, found.ask, LATEST)
            if q is None:  # the Stat Finder has no minimum number of games to hold a low total to
                assert weak and x.stat.key == "epa"
                continue
            r = finder.run(q, d).rows
            mine = r[r["player_id"] == "00-0000007"].iloc[0]
            assert (mine["rank"], mine[x.stat.key]) == (x.rank, pytest.approx(x.value)), x.stat.key


# --- the page -----------------------------------------------------------------------------

PAGE = "views/ranks.py"



@pytest.fixture
def page(run_app, published):  # noqa: F811
    return lambda **p: run_app(PAGE, params=p, snapshot_from=published)


def test_the_page_opens_without_a_player_and_with_one(page):
    for p in ({}, {"player": RUSHER}, {"player": RUSHER, "top": "25p", "weak": "1"}, {"player": RUSHER, "when": "last", "n": "3"}, {"player": RUSHER, "when": "ever", "type": "ALL"},
              {"player": CORNER}, {"player": KICKER, "top": "1"}, {"player": "00-9999999"}):
        at = page(**p)
        assert not _errors(at), p


def test_an_empty_result_says_why_and_offers_only_what_works(page):
    at = page(player=RUSHER, when="season", season="2001")
    words = _words(at)
    assert "no games with a recorded stat in 2001" in words and "isn't the same as ranking low" in words
    for href in re.findall(r'href="(ranks\?[^"]+)"', _html(at))[:4]:
        params = dict(x.split("=") for x in href.split("?")[1].replace("&amp;", "&").split("&"))
        assert "isn't the same as ranking low" not in _words(page(**params))


def test_a_shared_name_typed_over_a_player_lists_the_choices(page):
    at = page(player=RUSHER)
    at.text_input(key="rk_player").set_value("e").run()
    assert not _errors(at) and "Pick one" in _html(at) and "players match" in _html(at)


def test_seasons_given_back_to_front_are_turned_round(page):
    at = page(player=RUSHER, when="range", **{"from": "2026", "to": "2020"})
    assert [s.value for s in at.selectbox if s.label in ("From", "To")] == [2020, 2026]


def test_every_player_page_links_here(run_app, published):  # noqa: F811
    for view, pid in (("player", ALLEN), ("defenders", CORNER), ("kickers", KICKER)):
        assert f"ranks?player={pid}" in _html(run_app(f"views/{view}.py", params={"player": pid}, snapshot_from=published)), view


# --- search -------------------------------------------------------------------------------

CTX = search.Context(SEASONS, TEAMS, teamstats.team_seasons(GAMES), (2025, 17), search.Loaders(
    ranks=lambda a: (so.Found(a, "N", groups=["quarterbacks"]), "Nothing.")))


def asked(question):
    a = search.parse(question, CTX)
    return so.parse(a.links["ranks"], 2025) if a.kind == "ranks" else a.kind


@pytest.mark.parametrize("question, want", [
    ("what does Josh Allen lead the league in", so.Ask("JA", "1", "all")), ("what does Patrick Mahomes lead quarterbacks in", so.Ask("PM", "1")),
    ("stats where Josh Allen is top 10 since 2023", so.Ask("JA", when="range", first=2023, last=2025)),
    ("what is Lamar Jackson worst at 2024", so.Ask("LJ", weak=True, when="season", first=2024, last=2024)),
    ("which stats is Josh Allen top 5 in over his last 10 games", so.Ask("JA", "5", when="last")),
    ("where does Patrick Mahomes rank in the playoffs", so.Ask("PM", when="ever", season_type="POST")),
    ("stats where Josh Allen is top 25% in his career", so.Ask("JA", "25p", when="ever")),
    # a reviewer got the opposite, or something else, from these
    ("stats where josh allen is bottom 10", so.Ask("JA", weak=True)), ("what does josh allen rank last in", so.Ask("JA", "1", weak=True)),
    ("josh allen's weaknesses", so.Ask("JA", weak=True)), ("what does josh allen lead among all players", so.Ask("JA", "1", "all")),
    ("what does josh allen lead the league in regular season and playoffs since 2023", so.Ask("JA", "1", "all", "range", 2023, 2025, season_type="ALL"))])
def test_questions_search_reads_as_a_ranking(question, want):
    a = search.parse(question, CTX)
    assert a.kind == "ranks", a.headline
    got = a.links["ranks"]
    assert got == {**want.params()}


@pytest.mark.parametrize("question", ["who led the league in rushing 2024", "josh allen 2024", "where does Josh Allen rank in passing yards", "best quarterback 2024",
                                      "where do the bills rank", "bills weaknesses", "what are the bills best at", "which season did josh allen lead the league",
                                      "what is the most josh allen led by", "josh allen vs patrick mahomes 2024", "what is the best offense 2024", "top 5 rushing tds 2024"])
def test_other_questions_are_left_alone(question):
    plain = search.Context(SEASONS, TEAMS, teamstats.team_seasons(GAMES), (2025, 17))
    a, b = search.parse(question, CTX), search.parse(question, plain)
    assert (a.kind, a.headline) == (b.kind, b.headline) and a.kind != "ranks"


def test_what_cannot_be_used_is_said():
    assert "last games can be asked for" in search.parse("what does Josh Allen lead the league in last 100 games", CTX).headline
    assert "not on averages" in search.parse("what does Josh Allen lead the league in per game", CTX).headline
    assert "Ask for one of those" in search.parse("stats where Josh Allen is top 7", CTX).headline
    assert "'home'" in search.parse("what does Josh Allen lead the league in at home", CTX).headline
    assert "no place among" in search.parse("where does Josh Allen rank among running backs", CTX).headline
