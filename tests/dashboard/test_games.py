"""The game page: play text, the win-probability line, box scores, and the page itself."""

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import gamepage as gp  # noqa: E402
from test_app import APP, published, run_app  # noqa: E402, F401

PAGE = "views/games.py"
registered = pytest.mark.skipif("views/games.py" not in Path(APP).read_text(),
                                reason="the Games page isn't in app.py")


# --- play text --------------------------------------------------------------------

@pytest.mark.parametrize("raw, clean", [
    ("(8:21) (Shotgun) 17-J.Allen pass deep left to 14-S.Diggs for 32 yards, TOUCHDOWN.",
     "J.Allen pass deep left to S.Diggs for 32 yards, touchdown."),
    ("(:18) (No Huddle, Shotgun) 2-M.Ryan pass incomplete deep left to 81-A.Hooper [98-T.Flowers]. The Replay "
     "Official reviewed the incomplete pass ruling, and the play was Upheld. The ruling on the field was confirmed.",
     "M.Ryan pass incomplete deep left to A.Hooper."),
    ("(14:19) 29-L.Blount left tackle to ATL 29 for 4 yards (45-D.Jones). FUMBLES (45-D.Jones), RECOVERED by "
     "ATL-23-R.Alford at ATL 29.",
     "L.Blount left tackle to ATL 29 for 4 yards. Fumbles, recovered by ATL R.Alford at ATL 29."),
    ("(:03) 8-C.Santos 46 yard field goal is BLOCKED (94-K.Brooks), Center-46-S.Daly, Holder-19-T.Taylor.",
     "C.Santos 46 yard field goal is blocked."),
    ("(5:00) PENALTY on DAL, Unnecessary Roughness, 15 yards, enforced at DAL 30 - No Play.",
     "Penalty on DAL, Unnecessary Roughness, 15 yards, enforced at DAL 30 - No Play."),
])
def test_play_text_is_cleaned(raw, clean):
    assert gp.clean_play(raw) == clean


def test_a_reversed_call_keeps_only_the_ruling_that_stood():
    raw = ("(5:38) 1-J.Hurts up the middle to CIN 1 for no gain (92-B.Hill). The Replay Official reviewed the short "
           "of the goal line ruling, and the play was REVERSED. 1-J.Hurts up the middle for 1 yard, TOUCHDOWN.")
    assert gp.clean_play(raw) == "After review: J.Hurts up the middle for 1 yard, touchdown."
    # nothing but a penalty after the reversal: dropping the first part would lose the play
    raw = "7-G.Joseph 24 yard field goal is GOOD. The play was REVERSED. PENALTY on MIN, 0 yards - No Play."
    assert "field goal is good" in gp.clean_play(raw)


def test_missing_play_text_is_empty():
    assert gp.clean_play(None) == "" and gp.clean_play(float("nan")) == ""


# --- the line ---------------------------------------------------------------------

def _plays(wps, *, qtr=None, clock=None, scores=None, text="(1:00) 1-A.Runner up the middle for 5 yards.", final=1.0):
    """Plays a minute apart whose swing is the step to the next estimate."""
    n = len(wps)
    qtr = qtr or [1 + i // 15 for i in range(n)]
    clock = clock or [900 - 60 * (i % 15) for i in range(n)]
    scores = scores or [(0, 0)] * n
    after = list(wps[1:]) + [final]
    before = [(0, 0)] + scores[:-1]
    d = pd.DataFrame({"play_number": range(1, n + 1), "home_wp_after": after,
                      "home_score_before": [h for h, _ in before], "away_score_before": [a for _, a in before], "qtr": qtr, "quarter_seconds_remaining": clock,
                      "elapsed_seconds": [900 * q - c for q, c in zip(qtr, clock)], "posteam": "BUF",
                      "home_wp": wps, "swing": [a - b for a, b in zip(after, wps)],
                      "home_score": [h for h, _ in scores], "away_score": [a for _, a in scores],
                      "description": text})
    d["swing_rank"] = d["swing"].abs().rank(ascending=False, method="first").astype(int)
    return d


@pytest.mark.parametrize("home, away, end", [(24, 20, 1.0), (20, 24, 0.0), (20, 20, 0.5)])
def test_line_ends_at_the_result(home, away, end):
    line = gp.wp_line(_plays([0.55, 0.6, 0.7], final=0.93), home, away)  # the score settles it, not the last estimate
    assert len(line) == 4
    last = line.iloc[-1]
    assert last["is_final"] and last["home_wp"] == end and last["elapsed_seconds"] == 900
    assert (last["home_score_before"], last["away_score_before"]) == (home, away)


def test_overtime_win_ends_on_the_play_and_an_overtime_tie_at_the_period_end():
    ot = _plays([0.5, 0.6], qtr=[5, 5], clock=[600, 400])
    ot["elapsed_seconds"] = [3600, 3800]
    assert gp.wp_line(ot, 27, 21)["elapsed_seconds"].iloc[-1] == 3800
    assert gp.wp_line(ot, 21, 21)["elapsed_seconds"].iloc[-1] == 4200


# play order, faulty rows and contradictory swings are settled in fct_game_play and tested
# there (assert_win_probability_ends_at_the_result)

def test_biggest_plays_are_ranked_and_numbered():
    p = _plays([0.5, 0.7, 0.65, 0.35, 0.4, 0.42, 0.44, 0.43, 0.6, 0.62])
    p.loc[0, "swing_rank"] = None  # the mart ranks no swing that contradicts the line
    big = gp.biggest_plays(gp.wp_line(p, 24, 20))
    assert big["number"].tolist() == [1, 2, 3, 4, 5]
    assert big["swing"].abs().is_monotonic_decreasing
    assert 0.5 not in big["home_wp"].tolist()


def test_badges_do_not_overlap_at_phone_width():
    p = _plays([0.5, 0.4, 0.3, 0.2, 0.1, 0.05], qtr=[4] * 6, clock=[30, 25, 20, 15, 10, 5], final=0.0)
    big = gp.biggest_plays(gp.wp_line(p, 20, 24))
    at = gp._place(big, 0, 3600)
    ys = sorted(y for _, y in at)
    assert all(b - a >= 0.0799 for a, b in zip(ys, ys[1:]))
    assert min(ys) >= -0.02 and max(ys) <= 1.02
    # beside the end of the line, not over it, in the order of the points they mark
    assert all(x > 3600 for x, _ in at)
    by_height = big.assign(y=[y for _, y in at]).sort_values("home_wp_after")
    assert by_height["y"].is_monotonic_increasing


def test_an_early_badge_stays_with_its_play():
    p = _plays([0.5, 0.7, 0.72, 0.4], qtr=[1, 2, 3, 4], clock=[800, 700, 600, 20])
    big = gp.biggest_plays(gp.wp_line(p, 24, 20))
    beside = [x > 3600 for x, _ in gp._place(big, 0, 3600)]
    assert beside == (big["elapsed_seconds"] > 3600 - 264).tolist() and set(beside) == {True, False}


@pytest.mark.parametrize("home, away, says", [(24, 20, "Bills win"), (20, 24, "Jets win"), (20, 20, "Tie")])
def test_chart_says_who_won_where_the_line_ends(home, away, says):
    line = gp.wp_line(_plays([0.5, 0.6]), home, away)
    spec = str(gp.wp_chart(line, gp.biggest_plays(line), "Bills", "Jets").to_dict())
    assert f"'t': '{says}'" in spec


def test_chart_names_both_sides_and_every_period():
    p = _plays([0.5, 0.6, 0.55], qtr=[1, 4, 5], clock=[900, 100, 300])
    p["elapsed_seconds"] = [0, 3500, 3900]
    line = gp.wp_line(p, 27, 21)
    spec = str(gp.wp_chart(line, gp.biggest_plays(line), "Bills", "Jets").to_dict())
    for text in ["Bills more likely to win", "Jets more likely to win", "'Q1'", "'Q4'", "'OT'"]:
        assert text in spec
    assert "2OT" not in spec


def test_play_list_escapes_text_and_says_who_gained():
    p = _plays([0.5, 0.7], text="<script>x</script> kicks 65 yards", final=0.0)
    line = gp.wp_line(p, 20, 24)
    html = gp.plays_html(gp.biggest_plays(line), {"BUF": "Bills", "NYJ": "Jets"}, "BUF", "NYJ", {})
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "70 points toward Jets" in html and "20 points toward Bills" in html
    assert "Bills receiving" in html


# --- box scores -------------------------------------------------------------------

def test_box_scores():
    rows = pd.DataFrame({"team": ["BUF", "NYJ"], "total_epa": [6.0, -0.001], "plays": [60, 50],
                         "success_rate": [0.45, 0.4], "first_downs": [20, 15], "total_yards": [330, 1200],
                         "passing_yards": [250, 200], "rushing_yards": [100, 90], "turnovers": [1, 0]})
    box = gp.team_box(rows, "NYJ", "BUF").set_index("measure")
    assert box.at["Total yards", "away"] == "1,200" and box.at["EPA per play", "home"] == "+0.100"
    assert box.at["EPA per play", "away"] == "+0.000"  # not "-0.000"
    assert (gp.team_box(rows.iloc[:1], "NYJ", "BUF")["away"] == "–").all()

    players = pd.DataFrame({"player_id": ["q", "r", "lateral"], "dropbacks": [30, 0, 0], "sacks": [2, 0, 0],
                            "passing_yards": [250, 0, 0], "carries": [3, 15, 0], "rushing_yards": [-3, 80, 9]})
    assert gp.player_box(players, "passing")["attempts"].to_dict() == {"q": 28}
    assert gp.player_box(players, "rushing").index.tolist() == ["r", "lateral", "q"]


def _game(**kw):
    return pd.Series({"game_id": "2026_13_NYJ_BUF", "game_type": "REG", "home_team": "BUF", "away_team": "NYJ", "home_score": 24,
                      "away_score": 20, "overtime": False, "has_plays": True, "gameday": "2026-12-06"} | kw)


def test_scoreline_and_slate_mark_the_winner_and_escape_names():
    names = {"BUF": "Bills", "NYJ": "<b>Jets"}
    links = {"BUF": "teams?team=BUF", "NYJ": "teams?team=NYJ"}
    line = gp.scoreline_html(_game(), names, links, {})
    assert 'class="side home won"' in line and 'class="side away"' in line and "won by 4" in line
    assert "<b>Jets" not in line and "&lt;b&gt;Jets" in line
    tie = gp.scoreline_html(_game(home_score=20, overtime=True), names, links, {})
    assert ' won"' not in tie and "<b>Tie</b> after overtime" in tie
    assert "neutral field, listed as home" in gp.scoreline_html(_game(game_type="SB"), names, links, {})
    slate = gp.slate_html([_game(has_plays=False)], names, ["games?game=g"], {})
    assert '<span class="won">Bills</span><span class="p won">24</span>' in slate
    assert "&lt;b&gt;Jets" in slate and "BUF by 4 · Sun 6 Dec 2026 · no play-by-play" in slate


def test_a_result_uses_the_code_of_its_time():
    g = _game()
    g["game_id"], g["home_team"] = "1999_01_NYJ_STL", "LA"
    assert gp.result_text(g) == "STL by 4"


# --- the page ---------------------------------------------------------------------

def _html(at):
    return " ".join(m.value for m in at.markdown)


def _clean(at):
    assert not at.exception, [e.value for e in at.exception]


@registered
def test_page_lists_the_latest_week_and_filters_by_team(run_app):  # noqa: F811
    at = run_app(PAGE)
    _clean(at)
    assert at.selectbox(key="gm_week_2026_None").value == 14
    assert _html(at).count('href="games?game=2026_14_') == 4  # eight fake teams
    at.selectbox(key="gm_team_2026").set_value("BUF").run()
    _clean(at)
    assert _html(at).count('href="games?game=2026_') == 14  # the team's whole season


@registered
def test_season_and_week_can_come_from_the_url(run_app):  # noqa: F811
    at = run_app(PAGE, {"season": "2025", "week": "3"})
    _clean(at)
    assert _html(at).count('href="games?game=2025_03_') == 4
    at = run_app(PAGE, {"season": "x²", "week": "99"})
    _clean(at)
    assert 'href="games?game=2026_14_' in _html(at)


@registered
def test_one_game(run_app):  # noqa: F811
    listed = _html(run_app(PAGE))
    game = "2026_14_" + listed.split("game=2026_14_")[1].split('"')[0]
    at = run_app(PAGE, {"game": game.lower()})
    _clean(at)
    html = _html(at)
    assert at.title[0].value == "Week 14, 2026 season"
    score = html.split('class="gw-score')[1].split('class="gw-section')[0]
    assert score.count('<div class="pts">20</div>') == score.count('<div class="pts">24</div>') == 1
    assert score.count(" won\"") == 1 and "won by 4" in score  # the winner is marked, once
    assert len(at.get("vega_lite_chart") or at.get("arrow_vega_lite_chart")) == 1
    assert "J.Allen pass deep left to S.Moves for 32 yards" in html
    assert "First downs" in html


@registered
def test_a_phone_shows_completions_with_attempts(run_app, monkeypatch):  # noqa: F811
    import test_app
    real = test_app._warehouse

    def played():
        data = real()
        data["player_games"]["GAME_ID"] = "2026_14_XX_YY"
        g = data["games"]
        g.loc[g.index[-1], ["GAME_ID", "HOME_TEAM", "AWAY_TEAM"]] = ["2026_14_XX_YY", "BUF", "KC"]
        p = data["player_games"]
        p.loc[p["PLAYER_ID"] == test_app.ALLEN, ["DROPBACKS", "SACKS", "COMPLETIONS"]] = [67, 5, 43]
        return data
    monkeypatch.setattr(test_app, "_warehouse", played)
    at = run_app(PAGE, {"game": "2026_14_XX_YY"})
    _clean(at)
    box = next(t for t in _html(at).split("<table") if ">Passing<" in t and "Josh Allen" in t)
    assert '<td class="">43/62</td>' in box  # no "wide" class, which a phone hides


@registered
@pytest.mark.parametrize("game", ["<b>hax", "2026_14_XXX_YYY", "a" * 5000])
def test_unknown_game_shows_the_list_and_never_echoes_the_url(run_app, game):  # noqa: F811
    at = run_app(PAGE, {"game": game})
    _clean(at)
    assert "No played game" in at.warning[0].value
    everything = _html(at) + at.warning[0].value
    assert game not in everything and game.upper() not in everything
    assert "gw-slate" in everything


@registered
def test_empty_warehouse(run_app):  # noqa: F811
    at = run_app(PAGE, {"game": "2026_14_NYJ_BUF"}, empty=True)
    _clean(at)
    assert "No games" in at.info[0].value


@registered
def test_snapshot_mode_and_a_snapshot_older_than_game_pages(run_app, published, tmp_path):  # noqa: F811
    at = run_app(PAGE, snapshot_from=published)
    _clean(at)
    assert 'href="games?game=2026_14_' in _html(at)

    import json
    import shutil
    old = tmp_path / "old"
    shutil.copytree(published, old)
    manifest = json.loads((old / "manifest.json").read_text())
    manifest["files"] = {k: v for k, v in manifest["files"].items() if k != "games" and not k.startswith("game_plays")}
    (old / "manifest.json").write_text(json.dumps(manifest))
    at = run_app(PAGE, snapshot_from=old)
    _clean(at)
    assert "No games" in at.info[0].value


@registered
def test_a_game_without_play_by_play(run_app, monkeypatch):  # noqa: F811
    import test_app
    real = test_app._warehouse

    def without():
        data = real()
        data["games"]["HAS_PLAYS"] = False
        return data
    monkeypatch.setattr(test_app, "_warehouse", without)
    game = "2026_14_" + _html(run_app(PAGE)).split("game=2026_14_")[1].split('"')[0]
    at = run_app(PAGE, {"game": game})
    _clean(at)
    assert "no play-by-play" in at.info[0].value
