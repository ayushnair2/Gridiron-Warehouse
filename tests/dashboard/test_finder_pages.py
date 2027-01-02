"""The Stat Finder and Records pages, against the canned warehouse in test_app and fake_extras."""

import re
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from fake_extras import CORNER, KICKER, OLD_LB, RUSHER
from test_app import ALLEN, _errors, _html, _words, published, run_app  # noqa: F401  fixtures

FINDER, RECORDS = "views/finder.py", "views/records.py"


@pytest.fixture
def open_page(run_app):  # noqa: F811
    """A page at an address. switch_page would drop the parameters, so they are set again."""
    def _open(page, params=None, **kw):
        at = run_app(page, **kw)
        for k, v in (params or {}).items():
            at.query_params[k] = v
        at.run()
        assert not _errors(at)
        return at
    return _open


def _answer(at) -> str:
    return unescape(re.search(r'<div class="gw-answer">(.*?)</div>', _html(at))[1])


def _links(at, page: str) -> list[dict]:
    """The parameters of every link to a page."""
    found = [urlparse(unescape(h)) for h in re.findall(r'href="([^"]+)"', _html(at))]
    return [{k: v[0] for k, v in parse_qs(u.query).items()} for u in found if u.path == page]


def _rows(at) -> list[list[str]]:
    body = next(m.value for m in at.markdown if '<div class="gw-table-wrap' in m.value)
    return [[unescape(re.sub(r"<[^>]+>", "", c)) for c in re.findall(r"<td[^>]*>(.*?)</td>", r)]
            for r in re.findall(r"<tr[^>]*>(.*?)</tr>", body.split("<tbody>")[1])]


def _address(at) -> dict:
    return {k: v[0] if isinstance(v, list) else v for k, v in at.query_params.items()}


# --- Stat Finder ------------------------------------------------------------------------------

def test_opens_on_an_answer_with_questions_to_try(open_page):
    at = open_page(FINDER)
    assert "QB games with 300+ pass yards and 3+ pass TDs" in _answer(at)
    assert not at.query_params, "opening the page should not rewrite its address"
    asked = _links(at, "stat-finder")
    assert {"who": "DEF", "level": "season", "f": "sacks.gte.20"} in asked
    assert len([a for a in asked if "f" in a]) >= 8


def test_counts_ranks_and_links_a_question(open_page):
    at = open_page(FINDER, {"who": "LB", "level": "season", "f": "sacks.gte.8"})
    assert _answer(at) == "1 linebacker season with 8+ sacks"  # 17 x 0.5 in 2025; a lineman's 14 in 2026 isn't one
    at = open_page(FINDER, {"who": "DEF", "level": "season", "f": "sacks.gte.8,tackles.gte.50"})
    assert _answer(at) == "5 defender seasons with 8+ sacks and 50+ tackles"
    rows = _rows(at)
    assert [(r[0], r[1], r[2], r[4]) for r in rows] == [
        ("1", "DT Player 4", "17.5", "2026"), ("=2", "DT Player 3", "14.0", "2026"), ("=2", "Max Rusher", "14.0", "2026"),
        ("4", "DT Player 2", "10.5", "2026"), ("5", "Max Rusher", "8.5", "2025")]
    assert [p["season"] for p in _links(at, "defenders") if p["player"] == RUSHER] == ["2026", "2025"]
    assert {"src": "finder", "who": "DEF", "level": "season", "f": "sacks.gte.8,tackles.gte.50"} in _links(at, "studio")


def test_games_link_to_the_game_and_ties_share_a_rank(open_page):
    at = open_page(FINDER, {"who": "K", "f": "points.gte.9", "from": "2026"})
    rows = _rows(at)
    assert _answer(at) == "12 kicker games with 9+ kicking points in 2026"  # 14 games, a miss in weeks 5 and 10
    assert {r[0] for r in rows} == {"=1"}
    assert {"game": "2026_14_DAL_BUF"} in _links(at, "games")
    assert _links(at, "kickers")[0] == {"player": KICKER, "season": "2026"}


def test_offence_links_to_the_player_page(open_page):
    at = open_page(FINDER, {"who": "QB", "level": "season", "f": "passing_yards.gte.4000"})
    assert _answer(at) == "1 QB season with 4,000+ pass yards"
    assert _links(at, "player") == [{"player": ALLEN, "season": "2025"}]


def test_every_season_is_offered_and_only_those(open_page):
    at = open_page(FINDER, {"who": "DEF"})
    assert at.selectbox(key="sf_from").options == ["2026", "2025", "2004"]
    assert at.selectbox(key="sf_to").options == ["2026", "2025", "2004"]


def test_an_unrecorded_stat_is_a_dash_and_an_unrecorded_filter_is_explained(open_page):
    at = open_page(FINDER, {"who": "LB", "level": "season", "to": "2004"})
    old = _rows(at)[0]
    assert old[1] == "Old Backer" and "–" in old and _links(at, "defenders")[0]["player"] == OLD_LB
    assert "Tackles for loss: not recorded 2003–2004" in _words(at)
    at = open_page(FINDER, {"who": "LB", "level": "season", "to": "2004", "f": "tackles_for_loss.gte.0"})
    words = _words(at)
    assert _answer(at).startswith("No linebacker seasons with 0+ tackles for loss")
    assert "Not recorded in 2004, so nothing can match: Tackles for loss." in words
    assert {"who": "LB", "level": "season", "f": "tackles_for_loss.gte.0"} in _links(at, "stat-finder")
    assert not any(a.get("src") == "finder" for a in _links(at, "studio")), "there is nothing to draw"


def test_no_match_offers_the_question_without_the_part_that_rules_it_out(open_page):
    at = open_page(FINDER, {"who": "DEF", "level": "season", "f": "sacks.gte.99,tackles.gte.1"})
    assert _answer(at).startswith("No defender seasons")
    asked = _links(at, "stat-finder")
    assert {"who": "DEF", "level": "season", "f": "tackles.gte.1"} in asked
    assert {"who": "DEF", "level": "season", "f": "sacks.gte.99"} not in asked


def test_a_rate_states_its_minimum(open_page):
    at = open_page(FINDER, {"who": "QB", "level": "season", "sort": "completion_pct"})
    assert "minimum 200 attempts" in _words(at)


@pytest.mark.parametrize("params", [
    {"who": "<script>", "level": "x", "from": "²²²²", "to": "99999", "f": "epa;drop.gte.1,sacks.gte.1e9", "sort": "__class__",
     "team": "<b>", "opp": "'", "player": "../x", "rows": "7", "type": "PRE"},
    {"from": "2050", "to": "2060"}, {"from": "1980", "to": "1990"}, {"rows": "-1", "f": ",,,"},
])
def test_bad_addresses_fall_back(open_page, params):
    at = open_page(FINDER, params)
    assert "<script>" not in _html(at) and "<b>" not in _answer(at)
    assert "who=QB&level=game" in at.code[0].value and at.selectbox(key="sf_who").value == "QB"


def test_a_backwards_range_is_read_forwards(open_page):
    at = open_page(FINDER, {"who": "DEF", "from": "2026", "to": "2025"})
    assert (at.selectbox(key="sf_from").value, at.selectbox(key="sf_to").value) == (2025, 2026)
    at.selectbox(key="sf_to").set_value(2004).run()
    assert (at.selectbox(key="sf_from").value, at.selectbox(key="sf_to").value) == (2004, 2025)
    assert _address(at)["to"] == "2025" and "from" not in _address(at) or _address(at)["from"] == "2004"


def test_changing_who_drops_filters_that_mean_something_else(open_page):
    at = open_page(FINDER, {"who": "QB", "f": "interceptions.lte.0,rushing_yards.gte.10", "sort": "interceptions"})
    at.selectbox(key="sf_who").set_value("RB").run()
    assert _address(at) == {"who": "RB", "level": "game", "f": "rushing_yards.gte.10"}
    # "interceptions" is a defender's stat too, but not the same one
    at = open_page(FINDER, {"who": "QB", "f": "interceptions.lte.0", "sort": "interceptions"})
    at.selectbox(key="sf_who").set_value("DB").run()
    assert not _errors(at) and _address(at) == {"who": "DB", "level": "game"}
    assert _answer(at) == "Most interceptions in a game"


def test_filters_are_added_changed_and_removed(open_page):
    at = open_page(FINDER, {"who": "DEF", "level": "season"})
    at.button(key="sf_add").click().run()
    assert _address(at)["f"].startswith("sacks.gte.") and not _answer(at).startswith("No ")
    at.selectbox(key="sf_stat0").set_value("tackles").run()
    assert _address(at)["f"].startswith("tackles.gte.") and not _answer(at).startswith("No ")
    at.number_input(key="sf_n0").set_value(56.0).run()
    assert _address(at)["f"] == "tackles.gte.56"
    assert _answer(at) == "10 defender seasons with 56+ tackles"  # 14 x 4 or more: Rusher, Old Backer, 3 DT, 3 S, 2 LB
    at.button(key="sf_x0").click().run()
    assert "f" not in _address(at) and _answer(at) == "Most sacks in a season"


def test_counts_move_to_the_new_scale_with_the_level(open_page):
    at = open_page(FINDER, {"who": "DEF", "f": "tackles.gte.4"})
    at.segmented_control(key="sf_level").set_value("season").run()
    key, op, n = _address(at)["f"].split(".", 2)
    assert (key, op) == ("tackles", "gte") and float(n) > 40 and not _answer(at).startswith("No ")


def test_show_more_keeps_the_question(open_page):
    at = open_page(FINDER, {"who": "DEF", "level": "game", "f": "tackles.gte.2"})
    assert len(_rows(at)) == 50
    at.button(key="sf_more").click().run()
    assert len(_rows(at)) == 100 and _address(at) == {"who": "DEF", "level": "game", "f": "tackles.gte.2", "rows": "100"}


def test_the_link_to_copy_is_the_question(open_page):
    at = open_page(FINDER, {"who": "K", "level": "season", "team": "BUF"})
    assert at.code[0].value.endswith("?who=K&level=season&team=BUF")


def test_one_players_games_say_so_and_lead_back_to_everyone(open_page):
    at = open_page(FINDER, {"who": "DB", "player": CORNER})
    assert "Only one player's games are counted" in _words(at)
    assert {r[1] for r in _rows(at)} == {"Lee Corner"}
    assert {"who": "DB", "level": "game"} in _links(at, "stat-finder")


# --- Records -----------------------------------------------------------------------------------

def _held(at) -> list[tuple[str, str]]:
    """(figure, who holds it) for each record on the page."""
    return [(a, unescape(re.sub(r"<[^>]+>", "", b))) for a, b in re.findall(r"<strong>(.*?)</strong><em>(.*?)</em>", _html(at))]


def test_records_name_the_holder_and_link_onwards(open_page):
    at = open_page(RECORDS, {"side": "offence", "level": "season"})
    assert _held(at)[0] == ("4,300", "Josh Allen BUF · 2025")
    full = {"who": "QB", "level": "season"}
    assert full in _links(at, "stat-finder") and {"src": "finder", **full} in _links(at, "studio")
    assert {"player": ALLEN, "season": "2025"} in _links(at, "player")
    # a record and its full list are the same question, for every one on the page
    assert len(_links(at, "studio")) == len(_held(at)) == 13
    assert [{k: v for k, v in g.items() if k != "src"} for g in _links(at, "studio")] == _links(at, "stat-finder")


def test_records_count_a_tie_too_large_to_name(open_page):
    at = open_page(RECORDS, {"side": "kicking"})
    assert _held(at)[0] == ("9", "26 games share it")  # 31 games, five with a miss
    assert "21 more are level at 9" in _words(at)


def test_defence_records_say_what_started_later(open_page):
    at = open_page(RECORDS, {"side": "defence", "level": "career"})
    words = _words(at)
    assert _held(at)[0] == ("22.5", "Max Rusher BUF · 2025–2026")
    assert "not recorded 2003–2011" in words and "pressures only start in 2018" in words.lower()
    assert "Careers count from 1999" in words
    assert {"player": RUSHER, "season": "2026"} in _links(at, "defenders")


def test_records_without_playoff_games_say_nobody(open_page):
    at = open_page(RECORDS, {"type": "POST"})
    assert "Nobody has one in these games." in _words(at) and _held(at) == []


def test_a_zero_is_not_a_record(open_page):
    at = open_page(RECORDS, {"side": "defence"})  # nobody in the canned games has forced a fumble
    assert "0" not in [figure for figure, _ in _held(at)] and "Nobody has one in these games." in _words(at)


def test_records_keep_their_choices_in_the_address(open_page):
    at = open_page(RECORDS)
    assert not at.query_params
    at.segmented_control(key="rec_side").set_value("kicking").run()
    assert _address(at) == {"side": "kicking", "level": "game", "type": "REG"}
    at = open_page(RECORDS, {"side": "<b>", "level": "week"})
    assert (at.segmented_control(key="rec_side").value, at.segmented_control(key="rec_level").value) == ("offence", "game")


@pytest.mark.parametrize("page,params", [(FINDER, {}), (FINDER, {"who": "DEF"}), (RECORDS, {}), (RECORDS, {"side": "kicking"})])
def test_nothing_is_called_all_time(open_page, page, params):
    assert not re.search(r"all[- ]time", _words(open_page(page, params)), re.I)


@pytest.mark.parametrize("page", [FINDER, RECORDS])
def test_an_older_snapshot_gets_a_sentence(open_page, page):
    at = open_page(page, empty=True)
    assert "arrive with the next weekly load" in at.info[0].value


@pytest.mark.parametrize("page", [FINDER, RECORDS])
def test_snapshot_mode_shows_the_same(open_page, published, page):  # noqa: F811
    params = {"who": "DEF", "level": "season"} if page == FINDER else {"side": "defence"}

    def words(**kw):  # what follows the footer, which is drawn first and states each source's own date
        return _words(open_page(page, params, **kw)).split("Source on GitHub")[1]
    live = words()
    assert "Max Rusher" in live and live == words(snapshot_from=published)
