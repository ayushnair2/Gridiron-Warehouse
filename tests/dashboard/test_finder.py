"""The query engine behind the Stat Finder, Records and the Graphics Studio."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import finder as F  # noqa: E402

BASE = {"dropbacks": 0, "completions": 0, "passing_yards": 0, "passing_tds": 0, "interceptions": 0, "sacks": 0,
        "carries": 0, "rushing_yards": 0, "rushing_tds": 0, "targets": 0, "receptions": 0,
        "receiving_yards": 0, "receiving_tds": 0, "epa": 0.0}


def off(pid, name, season, week, team="KC", opp="LV", pos="QB", st="REG", **kw):
    return {"player_id": f"00-000000{pid}", "player_name": name, "position": pos, "season": season, "week": week,
            "season_type": st, "game_id": f"{season}_{week:02d}_{opp}_{team}", "team": team, "opponent": opp,
            "venue": "vs", **BASE, **kw}


@pytest.fixture
def games():
    return pd.DataFrame([
        off(1, "Ann Arm", 2010, 1, dropbacks=42, sacks=2, completions=30, passing_yards=350, passing_tds=3),
        off(1, "Ann Arm", 2010, 2, dropbacks=30, completions=10, passing_yards=299, passing_tds=4),
        off(1, "Ann Arm", 2011, 1, team="DEN", dropbacks=20, completions=20, passing_yards=400, passing_tds=3),
        off(1, "Ann Arm", 2011, 19, st="POST", team="DEN", dropbacks=20, passing_yards=500, passing_tds=5),
        off(2, "Bo Ball", 2009, 1, dropbacks=40, passing_yards=350, passing_tds=3),
        off(2, "Bo Ball", 2010, 1, dropbacks=40, passing_yards=350, passing_tds=3),
        off(3, "Cy Catch", 2010, 1, pos="WR", dropbacks=1, passing_yards=350, passing_tds=3, receiving_yards=90),
    ])


@pytest.fixture
def defenders():
    base = {"tackles": 0, "solo_tackles": 0, "sacks": 0.0, "tackles_for_loss": 0.0, "interceptions": 0,
            "passes_defended": 0, "forced_fumbles": 0, "qb_hits": 0.0, "missed_tackles": None, "pressures": None}

    def row(pid, season, week, pos, **kw):
        return {"player_id": f"00-000000{pid}", "player_name": f"D{pid}", "position": pos, "season": season,
                "week": week, "season_type": "REG", "game_id": f"{season}_{week}", "team": "KC", "opponent": "LV",
                "venue": "@", **base, **kw}
    return pd.DataFrame([
        row(1, 2002, 1, "DE", sacks=1.5, tackles_for_loss=2.0),
        row(1, 2005, 1, "OLB", sacks=3.0, tackles_for_loss=None, qb_hits=None),
        row(1, 2012, 1, "DE", sacks=0.5, tackles_for_loss=1.0),
        row(2, 2012, 1, "CB", interceptions=2, tackles_for_loss=2.0),
    ])


def ask(games, limit=None, **p):
    q = F.parse(p, teams=("KC", "DEN", "LV"))
    return q, F.run(q, games, limit)


def test_the_example_question(games):
    q, r = ask(games, who="QB", level="game", f="passing_yards.gte.300,passing_tds.gte.3", **{"from": "2010"})
    # not the 299-yard game, the receiver's, the 2009 one or the playoff one
    assert r.rows[["player_name", "season", "passing_yards"]].values.tolist() == [
        ["Ann Arm", 2011, 400], ["Ann Arm", 2010, 350], ["Bo Ball", 2010, 350]]
    assert r.rows["rank"].tolist() == [1, 2, 2]  # a tie shares the better rank
    assert F.title(q) == "QB games with 300+ pass yards and 3+ pass TDs since 2010"
    assert F.scope(q, r) == "Quarterbacks · 2010–2011 regular season"


def test_the_url_round_trips(games):
    q, _ = ask(games, who="QB", level="season", type="ALL", team="KC", opp="LV", dir="asc", sort="epa",
               f="passing_yards.gte.300,interceptions.lte.2", **{"from": "2005", "to": "2010"})
    assert F.parse(q.params(), teams=("KC", "LV")) == q
    assert F.Query().params() == {"who": "QB", "level": "game"}


@pytest.mark.parametrize("bad", [
    {"who": "<script>"}, {"level": "x"}, {"from": "²010"}, {"to": "99999"}, {"f": "passing_yards.gte.1e9"},
    {"f": "__class__.gte.1"}, {"f": "passing_yards.eq.1"}, {"f": "x" * 5000}, {"sort": "player_id"},
    {"team": "XX"}, {"player": "00-0000001' or 1=1"}, {"type": "PRE"}, {"player": "00-000000²"}])
def test_nothing_unknown_gets_through_the_url(bad, games):
    q = F.parse(bad, teams=("KC",))
    assert q == F.Query()
    F.run(q, games)


def test_reversed_seasons_are_put_in_order():
    q = F.parse({"from": "2020", "to": "2010"})
    assert (q.first, q.last) == (2010, 2020)


def test_seasons_and_careers_are_sums_and_rates_are_totals_over_totals(games):
    _, r = ask(games, who="QB", level="season", sort="passing_yards")
    top = r.rows.iloc[0]
    assert (top["player_name"], top["season"], top["passing_yards"], top["games"]) == ("Ann Arm", 2010, 649, 2)
    assert top["completion_pct"] == pytest.approx(100 * 40 / 70)  # attempts leave the two sacks out
    _, r = ask(games, who="QB", level="career", type="ALL")
    top = r.rows.iloc[0]
    assert top["passing_yards"] == 1549 and top["team"] == "KC/DEN"
    assert (top["first_season"], top["last_season"]) == (2010, 2011)


def test_ranking_by_a_rate_needs_volume_and_says_so(games):
    q, r = ask(games, who="QB", level="game", sort="completion_pct")
    assert (r.rows["attempts"] >= 15).all() and len(r.rows) == 5
    assert "minimum 15 attempts" in F.scope(q, r)
    _, r = ask(games, who="QB", level="season", sort="completion_pct")
    assert r.rows.empty  # nobody here has 200 attempts


def test_playoff_rates_need_less_volume_and_say_how_much(games):
    games = games.assign(season_type="POST", dropbacks=60, completions=30, sacks=0)
    q, r = ask(games, who="QB", level="season", type="POST", sort="completion_pct")
    assert len(r.rows) and "minimum 50 attempts" in F.scope(q, r)  # a quarter of 200
    q, r = ask(games, who="QB", level="career", type="POST", sort="completion_pct")
    assert "minimum 150 attempts" in F.scope(q, r)


def test_words_for_one_player_and_for_an_upper_limit(games):
    q, r = ask(games, who="QB", player="00-0000001", f="completion_pct.lte.60,interceptions.lte.1")
    assert F.scope(q, r).startswith("Ann Arm")
    assert F.filter_text(q) == ["completion % of 60 or lower", "interceptions thrown of 1 or fewer"]


def test_a_stat_that_was_not_recorded_is_left_out_never_zero(defenders):
    _, r = ask(defenders, who="DEF", level="career", sort="tackles_for_loss")
    d1 = r.rows.set_index("player_id").loc["00-0000001"]
    assert d1["tackles_for_loss"] == 3 and d1["games"] == 2  # 2005 isn't part of the total
    assert r.gaps[0] == "Tackles for loss: not recorded 2003–2011, so those seasons are left out"
    # beside another stat it is blank for a span that crosses the gap
    _, r = ask(defenders, who="DEF", level="career", sort="sacks", f="tackles.gte.0")
    q = F.Query(who="DL", level="career")
    r = F.run(q, defenders)
    assert r.rows.iloc[0]["sacks"] == 5 and pd.isna(r.rows.iloc[0]["tackles_for_loss"])
    assert F.value_text(F.DEFENCE["tackles_for_loss"], r.rows.iloc[0]["tackles_for_loss"]) == "–"


def test_a_career_keeps_the_seasons_a_player_was_listed_elsewhere(defenders):
    r = F.run(F.Query(who="DL", level="career"), defenders)
    assert r.rows["games"].tolist() == [3]  # the outside-linebacker season counts
    r = F.run(F.Query(who="DL", level="season"), defenders)
    assert sorted(r.rows["season"]) == [2002, 2012]  # season lists use that season's position


def test_a_career_split_evenly_between_two_groups_is_in_one_of_them(defenders):
    d = defenders[defenders["player_id"] == "00-0000001"].head(2)  # a lineman in 2002, a linebacker in 2005
    lists = {who: F.run(F.Query(who=who, level="career"), d).total for who in ("DL", "LB")}
    assert lists == {"DL": 0, "LB": 1}  # the later listing


def test_limit_keeps_the_full_count(games):
    _, r = ask(games, 1, who="QB")
    assert len(r.rows) == 1 and r.total == 5


def test_empty_data_and_no_matches(games):
    _, r = ask(games, f="passing_yards.gte.900")
    assert r.rows.empty and r.total == 0
    assert F.run(F.Query(), games.iloc[0:0]).rows.empty


def test_the_input_is_not_changed(games):
    before = games.copy(deep=True)
    for level in F.LEVELS:
        ask(games, who="ANY", level=level, sort="epa_per_play")
    pd.testing.assert_frame_equal(games, before)


@pytest.mark.parametrize("who", F.WHO)
def test_every_subject_describes_itself(who):
    w = F.WHO[who]
    assert w.sort in w.stats and set(w.show) <= set(w.stats)
    for key, s in w.stats.items():
        for level in F.LEVELS:
            t = F.title(F.Query(who=who, level=level, sort=key))
            assert t and "  " not in t and t == t.strip()
        assert s.is_rate == (s.floor is not None)


@pytest.mark.parametrize("params, title", [
    ({"level": "career"}, "Most pass yards since 1999"),
    ({"level": "career", "from": "2010"}, "Most pass yards since 2010"),
    ({"level": "career", "f": "passing_tds.gte.300"}, "Quarterbacks with 300+ pass TDs since 1999"),
    ({"level": "game"}, "Most pass yards in a game"),
    ({"level": "season", "to": "2005"}, "Most pass yards in a season from 1999 to 2005"),
    ({"level": "season", "from": "2020", "to": "2020"}, "Most pass yards in 2020"),
    ({"level": "game", "type": "POST"}, "Most pass yards in a game in the playoffs"),
    ({"level": "season", "sort": "completion_pct", "dir": "asc"}, "Lowest completion % in a season"),
    ({"who": "K", "level": "game", "sort": "fg_long"}, "Longest field goal in a game"),
    ({"level": "game", "f": "passing_yards.gte.400,interceptions.lte.0"}, "QB games with 400+ pass yards and no interceptions thrown"),
    ({"who": "K", "level": "season"}, "Most kicking points in a season"),
    ({"who": "K", "level": "game", "f": "fg_long.gte.58"}, "Kicker games with a longest field goal of 58 or more")])
def test_a_title_never_claims_seasons_it_does_not_cover(params, title):
    assert F.title(F.parse(params)) == title


@pytest.mark.parametrize("level", F.LEVELS)
def test_ties_are_listed_by_name_however_the_text_is_stored(games, level):
    tied = games.assign(passing_yards=300, position="QB", season=2010, season_type="REG").iloc[::-1]
    coded = tied.assign(player_name=pd.Categorical(tied["player_name"], categories=["Cy Catch", "Bo Ball", "Ann Arm"]))
    plain, stored = (F.run(F.Query(level=level), d).rows for d in (tied, coded))
    assert plain["player_name"].astype(str).tolist() == stored["player_name"].astype(str).tolist()
    for _, g in stored.groupby("rank"):
        assert g["player_name"].astype(str).is_monotonic_increasing


def test_team_codes_are_the_ones_of_the_time_and_links_keep_todays(games):
    codes = {("KC", 2010): "OLD", ("LV", 2010): "OAK"}
    _, _ = ask(games)
    r = F.run(F.Query(level="game"), games, codes=codes).rows
    row = r[(r["season"] == 2010)].iloc[0]
    assert (row["team"], row["team_then"], row["opponent_then"]) == ("KC", "OLD", "OAK")
    assert set(r.loc[r["season"] == 2009, "team_then"].astype(str)) == {"KC"}
    # a career names each stint by its own season, not by one season for the whole career
    r = F.run(F.Query(level="career", season_type="ALL"), games, codes=codes).rows.set_index("player_name")
    assert r.at["Ann Arm", "team_then"] == "OLD/DEN" and r.at["Ann Arm", "team"] == "KC/DEN"
    assert r.at["Bo Ball", "team_then"] == "KC/OLD"  # 2009, then 2010
