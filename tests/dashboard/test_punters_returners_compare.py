"""The Punters and Returners pages, their metrics, and Compare for everyone but the offence."""

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fake_extras import CORNER, KICKER, OLD_LB, OTHER_PUNTER, PUNTER, RETURNER, RUSHER
from test_app import _errors, _html, _pane, _words, published, run_app  # noqa: F401  fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))
import defence as D  # noqa: E402
import finder as F  # noqa: E402

PUNTERS, RETURNERS, COMPARE = "views/punters.py", "views/returners.py", "views/compare.py"


# --- metrics --------------------------------------------------------------------------

def _punters(**columns) -> pd.DataFrame:
    """Counts as the snapshot stores them: 8- and 16-bit integers."""
    n = len(columns["punts"])
    base = dict.fromkeys(("punts_blocked", "inside_20", "touchbacks"), np.zeros(n, "int8"))
    d = {"player_id": [f"p{i}" for i in range(n)], "player_name": [f"P {i}" for i in range(n)], "season": 2024, "is_qualified": True, **base,
         **{k: np.array(v, "int16" if "yards" in k else "int8") if k != "is_qualified" else v for k, v in columns.items()}}
    return D.prepare(pd.DataFrame(d))


def test_the_net_average_counts_blocked_punts_and_the_gross_does_not():
    # Andy Lee 2011: 78 punts for 3,970, one blocked. the league's figures are 50.9 and 44.0
    d = _punters(punts=[78], punts_blocked=[1], punt_yards=[3970], net_yards=[3475])
    assert (d["punt_avg"][0], d["net_avg"][0]) == (50.9, 44.0)
    assert d["position_group"].tolist() == ["P"]


def test_a_punting_average_needs_the_leagues_minimum_to_rank():
    d = _punters(punts=[3, 60], punt_yards=[180, 2700], net_yards=[180, 2400], is_qualified=[False, True])
    assert D.ranked(d, D.STATS["punt_avg"])["player_id"].tolist() == ["p1"]
    assert D.minimum_text(D.STATS["net_avg"]) == "2.5 punts per team game"


def test_fewer_touchbacks_are_better():
    d = _punters(punts=[60, 60], punt_yards=[2700, 2700], net_yards=[2400, 2400], touchbacks=[1, 9])
    assert D.ranked(d, D.STATS["touchback_pct"])["player_id"].tolist() == ["p0", "p1"]


def test_a_returner_is_ranked_apart_on_each_kind_of_return():
    row = {"player_id": "a", "player_name": "A", "season": 2024, "punt_returns": 30, "punt_return_yards": 300, "punt_return_tds": 1,
           "kickoff_returns": 2, "kickoff_return_yards": 90, "kickoff_return_tds": 0, "is_qualified_punts": True, "is_qualified_kickoffs": False}
    none = {"punt_returns": 0, "punt_return_yards": 0, "punt_return_tds": 0, "is_qualified_punts": False}
    d = D.prepare(D.by_kind(pd.DataFrame([row, {**row, **none, "player_id": "b", "player_name": "B"}])))
    assert list(zip(d["player_id"], d["position_group"], d["is_qualified"])) == [("a", "PR", True), ("a", "KR", False), ("b", "KR", False)]
    assert d["punt_return_avg"][0] == 10.0 and D.by_kind(pd.DataFrame()).empty
    assert D.pool(d, 2024, "KR").empty


def test_career_punting_and_returning_are_totals_over_totals():
    g = pd.DataFrame([{"player_id": "00-0000001", "player_name": "P", "season": 2020, "week": w, "season_type": "REG", "game_id": f"g{w}",
                       "team": "KC", "opponent": "LV", "venue": "vs", "punts": n, "punts_blocked": b, "punt_yards": y, "net_yards": y - 10,
                       "inside_20": 1, "touchbacks": 0, "fair_catches": 0, "return_yards_allowed": 10, "punt_long": float(m)}
                      for w, n, b, y, m in ((1, 120, 5, 6000, 60), (2, 120, 5, 4800, 71), (3, 10, 0, 450, 55))]).astype({"punts": "int8"})
    r = F.run(F.Query("P", "career", sort="net_avg"), g).rows.iloc[0]
    assert r["net_avg"] == pytest.approx((11250 - 30) / 260) and r["punt_avg"] == pytest.approx(11250 / 250) and r["punt_long"] == 71
    assert F.run(F.Query("P", "career", sort="net_avg"), g[g["week"] < 3]).minimum == "250 punts"
    assert F.run(F.Query("P", "career", sort="net_avg"), g[g["week"] < 2]).rows.empty


# --- pages ------------------------------------------------------------------------------

@pytest.mark.parametrize("page, says", [(PUNTERS, "Punting stats"), (RETURNERS, "Return stats")])
def test_an_older_snapshot_gets_a_sentence(run_app, page, says):  # noqa: F811
    at = run_app(page, empty=True)
    assert not _errors(at) and f"{says} aren't in the data loaded here yet" in at.info[0].value


def test_punters_leaderboard(run_app):  # noqa: F811
    at = run_app(PUNTERS)
    assert not _errors(at)
    board = _pane(at, "Leaderboard")
    # Coffin 42.0 net on every punt; Boomer 14 x 210 yards over 71 tries is 41.4
    assert board.index("Al Coffin") < board.index("Boomer Legg") and "42.0 75" in board and "41.4 25" in board
    assert "2.5 punts per team game" in _words(at) and "Highest" not in _pane(at, "Leaderboard")
    assert "studio?" not in _html(at), "the Studio has no source for a punting leaderboard"
    assert at.query_params["by"] == ["net_avg"] and "group" not in at.query_params


def test_punter_page(run_app):  # noqa: F811
    at = run_app(PUNTERS, {"player": PUNTER, "season": "2026"})
    assert not _errors(at)
    words = _words(at)
    assert "14 games with a punt" in words and "Net punt average 41.4 2nd of 2 punters" in words and "Punt average 50.0 1st of 2" in words
    ends = _pane(at, "How the punts ended")
    assert "Returned 28 40.0" in ends and "Touchback 14 20.0" in ends and "gained 10.0 yards each (league 10.0), none for a touchdown" in ends
    assert "Since 1999: 155 punts, 50.0 yards each and 41.7 net, 31 inside the 20, in 31 games." in words
    log = _pane(at, "Game log")
    assert log.count("DAL") == 14 and "35.0" in log  # 210 yards over six tries, the blocked one included
    assert "src=kicker" not in _html(at) and "src=finder&amp;who=P" in _html(at)


def test_returners_are_ranked_by_kind_and_open_on_the_job_they_do(run_app):  # noqa: F811
    at = run_app(RETURNERS)
    assert not _errors(at) and at.query_params["group"] == ["PR"] and "Zip Dash" in _pane(at, "Leaderboard")
    at = run_app(RETURNERS, {"group": "KR"})
    assert "No kickoff returners match" in _words(at)  # three kickoffs in 14 games is below the bar
    at = run_app(RETURNERS, {"group": "KR", "who": "everyone", "by": "kickoff_return_yards"})
    assert "Zip Dash" in _pane(at, "Leaderboard") and "90" in _pane(at, "Leaderboard")
    at = run_app(RETURNERS, {"player": RETURNER})
    assert not _errors(at) and at.query_params["group"] == ["PR"]
    words = _words(at)
    assert "Punt return average 12.5 1st of 1 punt returners" in words and "Punt return TDs 1 1st" in words  # 350 on 28
    at = run_app(RETURNERS, {"player": RETURNER, "group": "KR"})
    assert "Below the qualifier, so no ranks: 3 returns in 14 team games" in _words(at)


@pytest.mark.parametrize("page", [PUNTERS, RETURNERS])
@pytest.mark.parametrize("params", [{"season": "²026", "group": "<b>", "by": "nope", "team": "XX"}, {"player": "<script>alert(1)</script>"}])
def test_bad_addresses_fall_back_to_the_leaderboard(run_app, page, params):  # noqa: F811
    at = run_app(page, params)
    assert not _errors(at) and _pane(at, "Leaderboard") and at.query_params["season"] == ["2026"]
    assert "<script>alert" not in _html(at) + " ".join(w.value for w in at.warning)


@pytest.mark.parametrize("page, params", [(PUNTERS, {"player": PUNTER}), (RETURNERS, {"player": RETURNER}),
                                          (COMPARE, {"pos": "P", "p": f"{PUNTER}:2026,{OTHER_PUNTER}:2026"})])
def test_the_published_snapshot_gives_the_same_page(run_app, published, page, params):  # noqa: F811
    live, served = run_app(page, params), run_app(page, params, snapshot_from=published)
    assert not _errors(served)
    page_of = lambda at: _words(at).split("Source on GitHub")[1]  # noqa: E731
    assert page_of(live) == page_of(served) and len(page_of(live)) > 500


def test_records_have_punting_and_returns(run_app):  # noqa: F811
    at = run_app("views/records.py", {"side": "return", "level": "season"})
    assert not _errors(at) and "350" in _words(at) and f"returners?player={RETURNER}&amp;season=2026" in _html(at)
    at = run_app("views/records.py", {"side": "punting", "level": "season"})
    assert "50.0" in _pane(at, "Punt average") and "minimum 40 punts" in _pane(at, "Punt average")


# --- Compare ----------------------------------------------------------------------------

def _row(at, label: str) -> str:
    return next(r for r in _html(at).split("Side by side")[1].split("<tr") if f">{label}<" in r)


@pytest.mark.parametrize("pos, keys, verdict, trend", [
    ("DL", f"{RUSHER}:2026,00-0098014:2026", "DT Player 4 2026 leads in sacks (17.5), Max Rusher 2026 in pressures (56).", "Game by game"),
    ("P", f"{PUNTER}:2026,{OTHER_PUNTER}:2026", "Al Coffin 2026 leads in net punt average (42.0), Boomer Legg 2026 in punt average (50.0).",
     "Net punt average trend"),
    ("K", f"{KICKER}:2026,{KICKER}:2025", None, "Game by game")])
def test_compare_reads_a_shared_link(run_app, pos, keys, verdict, trend):  # noqa: F811
    at = run_app(COMPARE, {"pos": pos, "p": keys})
    assert not _errors(at) and not at.warning
    assert at.query_params["p"] == [keys] and _pane(at, trend)
    if verdict:
        assert verdict in _words(at)
    assert _html(at).count('class="gw-peers') == 2
    assert "src=compare" not in _html(at), "the Studio only compares the offence"
    assert "p" in run_app(COMPARE, {"p": keys}).query_params and run_app(COMPARE, {"p": keys}).query_params["pos"] == [pos]


def test_a_missing_number_never_decides_a_row(run_app):  # noqa: F811
    at = run_app(COMPARE, {"pos": "LB", "p": f"{OLD_LB}:2004,{RUSHER}:2025"})
    assert not _errors(at)
    assert "–" in _row(at, "Tackles for loss") and "▸" not in _row(at, "Tackles for loss") and "▸" not in _row(at, "Pressures")
    assert "▸144" in _row(at, "Tackles") and "▸" not in _row(at, "Games") and "▸" not in _row(at, "Defensive snaps")
    words = _words(at)
    assert "Tackles for loss (not recorded 2003–2011)" in words and "A missing number never decides a row." in words
    assert "Old Backer 2004 leads in tackles (144), Max Rusher 2025 in sacks (8.5)." in words


def test_a_rate_on_too_little_is_printed_and_not_marked(run_app, monkeypatch):  # noqa: F811
    from test_app import _warehouse
    data = _warehouse()
    s = data["punter_seasons"]
    s.loc[(s["PLAYER_ID"] == OTHER_PUNTER), ["IS_QUALIFIED"]] = False
    monkeypatch.setattr("test_app._warehouse", lambda: data)
    at = run_app(COMPARE, {"pos": "P", "p": f"{PUNTER}:2026,{OTHER_PUNTER}:2026"})
    row = _row(at, "Net punt average")
    assert "42.0" in row and "▸" not in row
    assert "it takes 2.5 punts per team game for" in _words(at) and "Below the qualifier in 2026" in _words(at)


def test_a_comparison_stays_in_one_group_and_opens_with_places_to_start(run_app):  # noqa: F811
    at = run_app(COMPARE, {"pos": "DB", "p": f"{CORNER}:2026,{RUSHER}:2026"})
    assert "aren't DBs" in at.warning[0].value or "aren't defensive backs" in at.warning[0].value
    at = run_app(COMPARE, {"pos": "DL"})
    links = re.findall(r'href="(compare\?pos=DL[^"]+)"', _html(at))
    assert not _errors(at) and len(links) == 2


def test_compare_without_the_new_tables_says_so(run_app):  # noqa: F811
    from test_app import _warehouse
    data = _warehouse()
    data["punter_seasons"] = data["punter_seasons"].iloc[0:0]
    with pytest.MonkeyPatch.context() as m:
        m.setattr("test_app._warehouse", lambda: data)
        at = run_app(COMPARE, {"pos": "P", "p": f"{PUNTER}:2026"})
    assert not _errors(at) and "Punters aren't in the data loaded here yet" in at.info[0].value
