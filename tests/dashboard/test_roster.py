"""All Players: the name search, a career with and without snap counts, and the links to it."""

import json
import re
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

from fake_extras import FORGOTTEN, RUSHER, SNAPPER, TACKLE
from test_app import ALLEN, _errors, _html, _pane, _words, published, run_app  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import rosters  # noqa: E402

PAGE = "views/roster.py"


def _show(run_app, **params):  # noqa: F811
    at = run_app(PAGE, params=params)
    assert not _errors(at), _errors(at)
    return at


def test_a_lineman_without_a_stat_has_a_career(run_app):  # noqa: F811
    words = _words(_show(run_app, player=TACKLE))
    assert "Rookie 2018 3 Buffalo Bills · Tackle · on a roster 2018–2026" in words
    assert "Draft Pick 3 2018, round 1, New York Giants" in words
    assert "Games 136 regular season Seasons as main starter 5 whole career Size 6 ft 5 in weight 320 lb" in words
    assert "Born 9 March 1996 · College State, A&M" in words
    assert "2026 BUF T 70 Reserve list 0 0 0 0 0" in words and "2025 BUF T 70 Active 17 1,060 1,000 0 60" in words
    assert "Recorded stats" not in words


def test_what_no_source_has_is_not_recorded_and_never_zero(run_app):  # noqa: F811
    at = _show(run_app, player=SNAPPER)
    words, table = _words(at), _pane(at, "Season by season")
    assert "Draft Undrafted Games 25 since 2012; earlier not recorded Seasons as main starter – not recorded" in words
    assert "2011 KC LS 70 Active – – – – –" in table and "2012 KC LS 70 Active 16 150 0 0 150" in table
    assert "2013 KC/BUF LS 70 Released 9 77 0 0 77" in table and "KC → BUF" in words
    assert "recorded from 2012 on. For earlier seasons the data says who was on the team, not who played" in table

    words = _words(_show(run_app, player=FORGOTTEN))
    assert "Draft – not recorded Games – not recorded Seasons as main starter – not recorded Size – weight not recorded" in words
    assert "Born not recorded · College not recorded" in words


def test_a_player_with_stats_is_linked_to_them(run_app):  # noqa: F811
    for pid, page, title in ((ALLEN, "player", "Player"), (RUSHER, "defenders", "Defenders")):
        at = _show(run_app, player=pid)
        assert f'href="{page}?player={pid}"' in _html(at) and f"are on the {title} page" in _words(at)
    assert "Draft 2012 Buffalo Bills" in _words(at), "a supplemental pick has a year and no number"


def test_an_unknown_player_gets_the_search(run_app):  # noqa: F811
    at = _show(run_app, player="<b>x</b>")
    assert "the id in the link has been on a roster" in at.warning[0].value and at.title[0].value == "All Players"


@pytest.mark.parametrize("typed", ["jj long snapp", "J.J. LONG-SNAPP", "longsnapp", "  snapp "])
def test_a_name_is_found_however_it_is_typed(run_app, typed):  # noqa: F811
    at = _show(run_app)
    assert "Long snappers 1 0" in _pane(at, "Who is here")
    at.text_input(key="roster_name").input(typed).run()
    assert not _errors(at), _errors(at)
    assert "J.J. Long-Snapp LS BUF 2010–2013 undrafted" in _pane(at, "1 player")
    assert f'href="roster?player={SNAPPER}"' in _html(at) and at.query_params["name"] == [typed]


def test_team_season_and_position_narrow_the_list(run_app):  # noqa: F811
    bills = _pane(_show(run_app, team="BUF", season="2026"), "3 players in 2026")
    assert bills.index("Josh Allen") < bills.index("Rookie 2018 3") < bills.index("Max Rusher"), "by position"
    assert "J.J. Long-Snapp LS KC/BUF 9 Released" in _words(_show(run_app, team="KC", season="2013"))
    assert "D'Al Olde G KC – Active" in _words(_show(run_app, season="1999"))
    line = _words(_show(run_app, pos="OL"))
    assert "Rookie 2018 3" in line and "D'Al Olde" in line and "Josh Allen" not in line
    assert "Nobody matches" in _words(_show(run_app, name="zzz"))
    assert "Who is here" in _html(_show(run_app, name="'-", team="ZZZ", season="abcd", pos="X")), "nothing usable was asked"


def test_a_long_list_is_cut_and_says_so(run_app, monkeypatch):  # noqa: F811
    import test_app
    real = test_app._warehouse

    def many():
        data = real()
        one = data["roster_players"].iloc[[0]]
        more = pd.concat([one.assign(PLAYER_ID=f"00-01{i:05d}", PLAYER_NAME=f"Extra {i}") for i in range(400)], ignore_index=True)
        return {**data, "roster_players": more}
    monkeypatch.setattr(test_app, "_warehouse", many)
    at = _show(run_app, name="extra")
    assert "the first 150" in _pane(at, "400 players") and _html(at).count('href="roster?player=') == 150


def test_an_exact_name_comes_first():
    d = pd.DataFrame({"player_id": ["a", "b", "c"], "player_name": ["Joe Thomas Jr.", "Joe Thomas", "Joe Thomason"], "last_season": [2026, 2017, 2020],
                      "group": "OL"})
    assert list(rosters.find(d.assign(key=d["player_name"].map(rosters.key)), "joe thomas")["player_id"]) == ["b", "a", "c"]
    assert rosters.key("José Núñez-O'Brien") == "josenunezobrien"


def test_someone_without_stats_is_linked_to_the_roster_page(run_app):  # noqa: F811
    at = run_app("views/draft.py", params={"season": "2018"})
    assert not _errors(at), _errors(at)
    assert f'href="roster?player={TACKLE}"' in _html(at)
    assert 'href="roster?team=BUF&amp;season=2026"' in _html(run_app("views/teams.py", params={"team": "BUF", "season": "2026"}))


@pytest.fixture
def older(published, tmp_path):  # noqa: F811
    """A release from before the rosters, as the live site serves until the next weekly run."""
    out = tmp_path / "older"
    shutil.copytree(published, out)
    m = json.loads((out / "manifest.json").read_text())
    for name in ("roster_players", "roster_seasons", "defender_seasons"):
        (out / m["files"].pop(name)["file"]).unlink()
    (out / "manifest.json").write_text(json.dumps(m))
    return out


def test_an_older_snapshot_says_so_and_breaks_nothing(run_app, older):  # noqa: F811
    for params in ({}, {"player": TACKLE}):
        at = run_app(PAGE, params=params, snapshot_from=older)
        assert not _errors(at), _errors(at)
        assert "rosters aren't in the data loaded here yet" in at.info[0].value
    at = run_app("views/home.py", snapshot_from=older)
    assert not _errors(at) and "Passing yards" in _html(at) and not re.search(r'gw-section[^>]*><div class="t">[^/]*Sacks', _html(at))
    at = run_app("views/draft.py", params={"season": "2018"}, snapshot_from=older)
    assert not _errors(at) and "roster?player" not in _html(at)
