"""The graphics of the week, run as the export runs them, over a small league whose answers are worked out here.

Two seasons of four teams, two games a week. Every game is the same ordinary one except for what is planted
in week 4 of 2026, the last finished week. Week 5 has one game played, with numbers that would win if it counted.
"""

import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import pandas as pd
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "snapshot"), str(ROOT / "tests" / "dashboard")]

import export  # noqa: E402
import snapshot  # noqa: E402
from test_app import _errors, published, run_app  # noqa: E402, F401

TEAMS = {"BUF": ("Buffalo Bills", "Bills"), "KC": ("Kansas City Chiefs", "Chiefs"), "DAL": ("Dallas Cowboys", "Cowboys"),
         "NYG": ("New York Giants", "Giants")}
JOBS = ["QB", "RB", "WR", "TE", "DE", "K"]
BIG = "2026_04_KC_BUF"      # the game with the planted numbers
OTHER = "2026_04_NYG_DAL"


COLUMNS = ["PLAYER_ID", "GAME_ID", "SEASON", "WEEK", "SEASON_TYPE", "PASSING_YARDS", "RUSHING_YARDS", "RUSHING_TDS", "RECEIVING_YARDS", "RECEIVING_TDS",
           "DEF_SACKS", "DEF_INTERCEPTIONS", "FG_MADE", "FG_LONG"]


def pid(team, job):
    return f"00-{list(TEAMS).index(team):03d}{JOBS.index(job):04d}"


def league(weeks={2025: 6, 2026: 5}, drop=(), playoffs=False) -> dict[str, pd.DataFrame]:
    """The export's frames, and the official player stats. `drop`: scheduled games not played yet.
    `playoffs`: each season's last week is one."""
    offence, defence, kicks, team_rows, games, ahead, plays = [], [], [], [], [], [], {}
    for season, last in weeks.items():
        for week in range(1, last + 1):
            kind = ("POST", "WC") if playoffs and week == last else ("REG", "REG")
            for away, home in (("KC", "BUF"), ("NYG", "DAL")):
                g = f"{season}_{week:02d}_{away}_{home}"
                base = {"SEASON": season, "WEEK": week, "GAME_ID": g}
                if g in drop:
                    ahead.append({**base, "GAME_TYPE": "REG", "GAMEDAY": pd.Timestamp("2026-10-12"), "HOME_TEAM": home, "AWAY_TEAM": away})
                    continue
                played = {**base, "SEASON_TYPE": kind[0]}
                yards = {t: 200 + week for t in (home, away)}
                sacks, long = {home: 1.0, away: 1.0}, {home: 40, away: 40}
                if g == BIG:
                    yards["BUF"], sacks["KC"], long["BUF"] = 480, 4.0, 61
                if week == 5 and season == 2026:
                    yards["BUF"], sacks["KC"], long["BUF"] = 600, 7.0, 70
                for t, o in ((home, away), (away, home)):
                    y = yards[t]
                    def person(job, **k):
                        zero = dict.fromkeys(["DROPBACKS", "COMPLETIONS", "PASSING_YARDS", "PASSING_TDS", "INTERCEPTIONS", "SACKS", "CARRIES",
                                              "RUSHING_YARDS", "RUSHING_TDS", "TARGETS", "RECEPTIONS", "RECEIVING_YARDS", "RECEIVING_TDS"], 0)
                        return {**played, "PLAYER_ID": pid(t, job), "PLAYER_NAME": f"{TEAMS[t][1]} {job}", "POSITION": job, "TEAM": t,
                                "OPPONENT": o, "VENUE": "vs" if t == home else "@", **zero, "EPA": 1.0, **k}
                    offence += [person("QB", DROPBACKS=30 + sacks[o], SACKS=sacks[o], COMPLETIONS=20, PASSING_YARDS=y, PASSING_TDS=1),
                                person("RB", CARRIES=20, RUSHING_YARDS=80, RUSHING_TDS=int(t == "DAL" or week == 2)),
                                person("WR", TARGETS=8, RECEPTIONS=5, RECEIVING_YARDS=100, RECEIVING_TDS=1),
                                person("TE", TARGETS=22, RECEPTIONS=15, RECEIVING_YARDS=y - 100)]
                    defence.append({**played, "PLAYER_ID": pid(t, "DE"), "PLAYER_NAME": f"{TEAMS[t][1]} DE", "POSITION": "DE", "TEAM": t, "OPPONENT": o,
                                    "VENUE": "vs" if t == home else "@", "SACKS": sacks[t], "INTERCEPTIONS": 0, "TACKLES": 5, "PASSES_DEFENDED": 0,
                                    "FORCED_FUMBLES": 0})
                    kicks.append({**played, "PLAYER_ID": pid(t, "K"), "PLAYER_NAME": f"{TEAMS[t][1]} K", "TEAM": t, "OPPONENT": o, "FG_MADE": 1, "FG_ATT": 1,
                                  "FG_LONG": float(long[t]), "FG_MADE_50": int(long[t] >= 50), "POINTS": 3 + (t == home),
                                  "VENUE": "vs" if t == home else "@"})
                    # +0.05 a play everywhere but for the planted offence's +0.50
                    epa = 30.0 if g == BIG and t == "BUF" else 3.0
                    team_rows.append({**played, "TEAM": t, "OPPONENT": o, "HOME_TEAM": home, "PLAYS": 60, "TOTAL_EPA": epa, "PASS_EPA": epa - 1,
                                      "RUSH_EPA": 1.0, "PASS_ATTEMPTS": 40, "RUSH_ATTEMPTS": 20, "SUCCESS_RATE": 0.5, "TOTAL_YARDS": y + 80,
                                      "TOUCHDOWNS": 1 + int(t == "DAL" or week == 2), "TURNOVERS": 0, "COMPLETIONS": 20, "PASSING_YARDS": y,
                                      "RUSHING_YARDS": 80, "FIRST_DOWNS": 20})
                games.append({**played, "GAME_TYPE": kind[1], "GAMEDAY": pd.Timestamp("2026-10-04"), "HOME_TEAM": home, "AWAY_TEAM": away,
                              "HOME_SCORE": 24.0, "AWAY_SCORE": 23.0, "OVERTIME": False, "HAS_PLAYS": True})
                low = 0.003 if g == OTHER else 0.4  # the home team always wins from here
                wp = [0.5, low, 0.6, 0.9]
                score = [(0, 0), (3, 0), (3, 3), (24, 23)]
                plays.setdefault(season, []).extend(
                    {"SEASON": season, "GAME_ID": g, "PLAY_NUMBER": i + 1, "QTR": i + 1.0, "QUARTER_SECONDS_REMAINING": 300.0,
                     "ELAPSED_SECONDS": 900.0 * i + 600, "POSTEAM": home if i == 1 else away, "HOME_WP": wp[i], "HOME_WP_AFTER": [*wp[1:], 1.0][i],
                     "SWING": 0.1, "HOME_SCORE_BEFORE": float(score[max(i - 1, 0)][0]), "AWAY_SCORE_BEFORE": float(score[max(i - 1, 0)][1]),
                     "HOME_SCORE": float(score[i][0]), "AWAY_SCORE": float(score[i][1]), "SWING_RANK": i + 1.0,
                     "DESCRIPTION": f"(5:00) B.Kicker {long[home if i == 1 else away]} yard field goal is GOOD." if i in (1, 2) else "Play."}
                    for i in range(4))
    offence = pd.DataFrame(offence)
    totals = offence.drop(columns=["WEEK", "SEASON_TYPE", "GAME_ID", "OPPONENT", "VENUE", "EPA"]).groupby(
        ["PLAYER_ID", "PLAYER_NAME", "POSITION", "TEAM", "SEASON"], as_index=False).sum()
    totals = totals.assign(TEAMS=totals["TEAM"], LAST_TEAM=totals["TEAM"], JERSEY_NUMBER="1", PASSING_EPA=1.0, RUSHING_EPA=0.0, RECEIVING_EPA=0.0,
                           GAMES=5, TEAM_GAMES=5)
    teams = pd.DataFrame([{"TEAM": t, "TEAM_NAME": n, "TEAM_NICK": k, "COLOR": "#002244", "COLOR2": "#C60C30", "CONFERENCE": "AFC", "DIVISION": "AFC East"}
                          for t, (n, k) in TEAMS.items()])
    names = {"SACKS": "DEF_SACKS", "INTERCEPTIONS": "DEF_INTERCEPTIONS"}
    official = pd.concat([offence.assign(ATTEMPTS=offence["DROPBACKS"] - offence["SACKS"]).drop(columns=list(names)),
                          pd.DataFrame(defence).rename(columns=names), pd.DataFrame(kicks)])
    official = official[official["SEASON"] == max(weeks)][COLUMNS].fillna(0)
    return {"official": official, "season_totals": totals, "teams": teams, "team_games": pd.DataFrame(team_rows), "games": pd.DataFrame(games),
            "all_player_games": offence, "defender_games": pd.DataFrame(defence), "kicker_games": pd.DataFrame(kicks),
            **({"upcoming_games": pd.DataFrame(ahead)} if ahead else {}),
            **{f"player_games/{y}": d.reset_index(drop=True) for y, d in offence.groupby("SEASON")},
            **{f"game_plays/{y}": pd.DataFrame(d) for y, d in plays.items()}}


def release(out: Path, frames: dict) -> Path:
    out.mkdir(parents=True)
    files = {}
    for name, d in frames.items():
        path = out / f"{name.replace('/', '.')}.parquet"
        d.to_parquet(path, index=False)
        files[name] = {"file": path.name, "rows": len(d), "bytes": path.stat().st_size, "sha256": snapshot.sha256(path)}
    (out / "manifest.json").write_text(json.dumps({"format": 2, "exported_at": "2026-10-06T00:00:00+00:00", "season": 2026, "week": 5, "files": files}))
    return out


def run(folder: Path, frames: dict) -> pd.DataFrame:
    """The export's own step over these frames; the official stats come from the open connection."""
    asked = []
    result = SimpleNamespace(fetch_pandas_all=lambda: frames["official"])
    conn = SimpleNamespace(cursor=lambda: SimpleNamespace(execute=lambda sql: asked.append(sql) or result))
    d = export.weekly_graphics(release(folder, {k: v for k, v in frames.items() if k != "official"}), conn, 2026)
    assert len(asked) == 1 and "STG_PLAYER_STATS" in asked[0] and "season = 2026" in asked[0]
    return d


WAITING = ("2026_05_NYG_DAL",)


@pytest.fixture(scope="module")
def picked(tmp_path_factory):
    return run(tmp_path_factory.mktemp("w") / "rel", league(drop=WAITING))


def test_the_five_are_the_planted_ones_with_their_ranks_and_denominators(picked):
    d = picked
    assert (d["season"] == 2026).all() and (d["week"] == 4).all() and set(d["label"]) == {"Week 4, 2026"}
    # 2025 has 6 weeks of 2 games and 2026 has 4: 20 games, 40 team games, 10 weeks. week 5 isn't counted
    said = dict(zip(d["title"], d["subtitle"]))
    assert said["Bills QB threw for 480 yards against the Chiefs"] == \
        "Week 4, 2026 · most of 40 regular-season games with 15+ pass attempts since 1999"
    assert said["The Cowboys beat the Giants from an estimated win chance of 0.3%"] == \
        "Week 4, 2026 · no other of 20 regular-season winners since 1999 came back from a lower chance"
    rare = d.set_index("title")["rarity"]
    assert rare["Bills QB threw for 480 yards against the Chiefs"] == \
        "1 of 10 regular-season weeks since 1999 had a best at least this good, this one included."
    assert d["rank"].tolist() == list(range(1, len(d) + 1)) and len(d) <= 5
    assert d[["title", "subtitle", "filters", "minimum", "rarity", "alt"]].map(bool).all().all()
    assert d.loc[d["title"].str.startswith("Bills QB"), "minimum"].item() == "15+ pass attempts in the game"


def test_a_season_leader_is_placed_at_the_same_week_with_a_pace(tmp_path):
    d = run(tmp_path / "rel", league(drop=("2026_05_KC_BUF", *WAITING))).set_index("title")
    # 101 + 102 + 103 + 380 in four games, or 171.5 a game over the five to be played
    r = d.loc["Bills TE has 686 receiving yards through week 4 of 2026"]
    assert r["subtitle"] == "Most by week 4 of 16 player seasons with a catch since 1999 · pace 858 over 5 games; most in a season since 1999: 621"
    assert r["rarity"].startswith("1 of 2 seasons since 1999") and r["minimum"] == "a catch in the season"


def test_a_season_graphic_that_would_count_a_part_played_week_is_dropped(tmp_path, capfd):
    run(tmp_path / "rel", league(drop=WAITING))
    assert ("season receiving yards: DROPPED Bills TE has 686 receiving yards through week 4 of 2026: "
            "the graphic the Studio draws doesn't show this number") in capfd.readouterr().out


def test_one_per_game_and_two_of_a_kind(picked):
    # the sacks, the 61-yard kick and the +0.50 offence are as rare as the passing yards and in the same game
    assert not picked["title"].str.contains("sacks|61-yard|0.50").any()
    assert picked["title"].str.contains("through week 4").sum() <= 2


def test_the_images_are_square_and_the_link_opens_the_same_question(picked):
    for r in picked.itertuples():
        assert Image.open(io.BytesIO(r.png)).size == (1080, 1080)
        assert Image.open(io.BytesIO(r.preview)).size == (720, 720) and len(r.preview) < len(r.png)
        q = parse_qs(r.query)
        assert q["title"] == [r.title] and q["sub"] == [r.subtitle] and r.file.endswith("-square.png")


def test_the_same_data_gives_the_same_bytes(picked, tmp_path):
    again = run(tmp_path / "rel", league(drop=WAITING))
    for d, name in ((picked, "a"), (again, "b")):
        d.to_parquet(tmp_path / name, index=False)
    assert (tmp_path / "a").read_bytes() == (tmp_path / "b").read_bytes()


def test_every_family_of_pick_is_dropped_when_its_second_source_disagrees(tmp_path, capfd):
    f = league(drop=WAITING)

    def change(name, column, value, **where):
        d = f[name]
        d.loc[pd.concat([d[k] == v for k, v in where.items()], axis=1).all(axis=1), column] = value
    change("official", "PASSING_YARDS", 470, GAME_ID=BIG, PLAYER_ID=pid("BUF", "QB"))
    change("official", "RECEIVING_YARDS", 381, GAME_ID=BIG, PLAYER_ID=pid("BUF", "TE"))
    change("all_player_games", "SACKS", 3, GAME_ID=BIG, PLAYER_ID=pid("BUF", "QB"))  # who was sacked four times
    f["game_plays/2026"]["DESCRIPTION"] = f["game_plays/2026"]["DESCRIPTION"].str.replace("61 yard", "60 yard")
    change("game_plays/2026", "HOME_WP_AFTER", 0.2, GAME_ID=OTHER, PLAY_NUMBER=1)
    d = run(tmp_path / "rel", f)
    out = capfd.readouterr().out
    for reason in ("passing yards: DROPPED Bills QB threw for 480 yards against the Chiefs: passing_yards is 480 here and 470 in nflverse's official player stats",
                   "receiving yards: DROPPED Bills TE had 380 receiving yards against the Chiefs: receiving_yards is 380 here and 381 in nflverse's official player stats",
                   "sacks: DROPPED Chiefs DE had 4 sacks against the Bills: def_sacks is 4 here and 3 in the play-by-play",
                   "longest field goal: DROPPED Bills K made a 61-yard field goal against the Chiefs: fg_long is 61 here and 60 in the play-by-play",
                   "comeback: DROPPED The Cowboys beat the Giants from an estimated win chance of 0.3%: "
                   "win probability is 0.003 here and 0.2 in the column after each play",
                   "season passing yards: DROPPED Bills QB has 1,086 passing yards through week 4 of 2026: "
                   "passing_yards is 1086 here and 1076 in nflverse's official player stats"):
        assert reason in out
    # the one thing left is the offence, which has no second source
    assert d["title"].tolist() == ["The Bills offence averaged +0.50 EPA per play against the Chiefs"]
    assert "games by an offence with 40+ plays since 2001" in d["subtitle"].item()


def test_a_kick_whose_play_text_is_missing_is_not_published(tmp_path, capfd):
    f = league(drop=WAITING)
    f["game_plays/2026"]["DESCRIPTION"] = f["game_plays/2026"]["DESCRIPTION"].where(~f["game_plays/2026"]["DESCRIPTION"].str.contains("61 yard"))
    f["official"][["PASSING_YARDS", "RECEIVING_YARDS", "DEF_SACKS"]] += 1
    d = run(tmp_path / "rel", f)
    assert "longest field goal: DROPPED Bills K made a 61-yard field goal against the Chiefs: the export holds the play text" in capfd.readouterr().out
    assert "61-yard" not in " ".join(d["title"])


def test_a_different_count_or_a_graphic_without_the_number_is_dropped(monkeypatch):
    import weekly
    right = weekly.place(pd.Series([3.0, 5.0, 5.0, 2.0]), [pd.Series([1, 1, 2, 3])], 5.0)
    assert right == weekly.Place(5.0, 1, 1, 4, 2, 3) == weekly.recount([(1, 3.0), (1, 5.0), (2, 5.0), (3, 2.0)], 5.0)
    assert weekly.place(pd.Series([3.0, 5.0, 1.0]), [pd.Series([1, 1, 2])], 3.0, up=False) == weekly.Place(3.0, 2, 0, 3, 2, 2) \
        == weekly.recount([(1, 3.0), (1, 5.0), (2, 1.0)], 3.0, up=False)

    def pick(again, drawn=True):
        return weekly.Pick("x", "t", "s", "", "", "", right, {"src": "finder"}, lambda: again, lambda c: drawn)
    with pytest.raises(weekly.Dropped, match="counted again it is .*rank=2"):
        weekly.check(None, pick(weekly.replace(right, rank=2)))
    monkeypatch.setattr(weekly.sources, "build", lambda spec, w: None)
    with pytest.raises(weekly.Dropped, match="doesn't show this number"):
        weekly.check(SimpleNamespace(w=None), pick(right, drawn=False))


def test_without_the_official_stats_nothing_is_published(tmp_path):
    frames = league(drop=WAITING)
    del frames["official"]
    out = release(tmp_path / "rel", frames)
    r = subprocess.run([sys.executable, str(ROOT / "snapshot" / "weekly.py"), str(tmp_path / "absent.parquet"), str(tmp_path / "result.parquet")],
                       env={**os.environ, "GRIDIRON_DATA_SOURCE": "snapshot", "GRIDIRON_SNAPSHOT_URL": out.as_uri(), "GRIDIRON_SNAPSHOT_DIR": str(tmp_path / "c")},
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "no official player stats" in r.stderr and not (tmp_path / "result.parquet").exists()


def test_a_playoff_week_may_use_one_game_for_several(tmp_path):
    d = run(tmp_path / "rel", league(playoffs=True))
    assert set(d["label"]) == {"Wild Card round, 2026"} and (d["week"] == 5).all()
    # all from KC at BUF: 8 team games in the playoffs of two seasons. what both seasons' playoffs matched is left out
    assert d["title"].tolist() == ["Bills QB threw for 600 yards against the Chiefs", "Bills TE had 500 receiving yards against the Chiefs",
                                   "Chiefs DE had 7 sacks against the Bills", "Bills K made a 70-yard field goal against the Chiefs"]
    assert d["subtitle"].iloc[0] == "Wild Card round, 2026 · most of 8 playoff games with 15+ pass attempts since 1999"


def test_a_first_week_still_being_played_says_so_far(tmp_path):
    f = league({2025: 6, 2026: 1}, drop=("2026_01_NYG_DAL",))
    for name in ("all_player_games", "official"):
        f[name].loc[(f[name]["GAME_ID"] == "2026_01_KC_BUF") & (f[name]["PLAYER_ID"] == pid("BUF", "QB")), "PASSING_YARDS"] = 300
    d = run(tmp_path / "rel", f)
    assert len(d) and (d["week"] == 1).all() and set(d["label"]) == {"Week 1, 2026 so far"}
    # nothing about the season, and one game means one graphic
    assert not d["title"].str.contains("through|in a row").any() and len(d) == 1
    assert d["subtitle"].str.startswith("Week 1, 2026 so far").all()


def test_ties_go_by_the_fixed_order_and_interest_comes_first(monkeypatch):
    import weekly

    def pick(kind, interest, player="", game=""):
        at = weekly.Place(0.0, 1, 0, 10, round(10 * interest), 10)
        return weekly.Pick(kind, f"{kind} {player}", "", "", "", "", at, {}, tuple, bool, player, game)
    rules = {"a": pick("x", 0.2, "p1"), "b": pick("x", 0.1, "p2"), "c": pick("x", 0.2, "p3"), "d": pick("x", 0.1, "p4"),
             "e": pick("y", 0.3, "p2"), "f": pick("y", 0.3, "p5", "g1"), "g": pick("z", 0.4, "p6", "g1"), "h": None, "i": pick("w", 0.5, "p7"),
             "j": pick("v", 0.6, "p8")}
    monkeypatch.setattr(weekly, "RULES", {k: (lambda wk, p=p: p) for k, p in rules.items()})
    monkeypatch.setattr(weekly, "Week", lambda w, official: SimpleNamespace(label="", season=2026, week=1, type="REG"))
    monkeypatch.setattr(weekly, "check", lambda wk, p: (b"", weekly.model.Spec(), "f"))
    monkeypatch.setattr(weekly, "small", lambda png: b"")
    lines = []
    d = weekly.choose(SimpleNamespace(games=lambda: pd.DataFrame({"x": [1]})), None, lines.append)
    # b and d are the rarest; a and c are a third and fourth of a kind; e repeats p2 and g repeats g1
    assert d["title"].tolist() == ["x p2", "x p4", "y p5", "w p7"]  # half of weeks is still in, more is not
    assert any("h: no data" in s for s in lines) and any("j: v p8: too common (60.0%)" in s for s in lines)

    def broken(wk):
        raise KeyError("column")
    monkeypatch.setitem(weekly.RULES, "b", broken)
    d = weekly.choose(SimpleNamespace(games=lambda: pd.DataFrame({"x": [1]})), None, lines.append)
    assert d["title"].tolist() == ["x p4", "x p1", "y p2", "y p5", "w p7"] and any("b: FAILED KeyError" in s for s in lines)


# --- Home -----------------------------------------------------------------------------------------

@pytest.fixture
def home(run_app, published, tmp_path, picked):  # noqa: F811
    """Home on the fake release, with or without the week's graphics in it."""
    def _run(rows):
        m, out = json.loads((published / "manifest.json").read_text()), tmp_path / "rel"
        out.mkdir()
        for f in published.glob("*.parquet"):
            (out / f.name).symlink_to(f)
        m["files"].pop("weekly_graphics", None)
        if rows is not None:
            rows.to_parquet(out / "weekly.parquet", index=False)
            m["files"]["weekly_graphics"] = {"file": "weekly.parquet", "sha256": snapshot.sha256(out / "weekly.parquet"), "lazy": True}
        (out / "manifest.json").write_text(json.dumps(m))
        return run_app(snapshot_from=out), out
    return _run


def test_home_shows_each_graphic_with_its_words_button_link_and_alt_text(home, picked):
    rows = picked.copy()
    rows.loc[0, "title"] = 'A <script>x</script> "quote"'
    rows.loc[1, "title"] = "The Bills offence averaged +0.50 EPA per play against the Chiefs"
    rows.loc[0, "alt"] = 'A "quoted" <b> title'
    at, _ = home(rows)
    assert not _errors(at)
    html = " ".join(m.value for m in at.markdown)
    assert html.count("data:image/webp;base64,") == html.count(' alt="') == len(rows)
    assert 'alt="A &quot;quoted&quot; &lt;b&gt; title"' in html and "<script>" not in html
    assert "15+ pass attempts in the game" in html and html.count("Open in Studio") == len(rows)
    assert "up to five standouts" in html and "more than half of weeks since 1999 matched is left out" in html
    assert re.search(r'<b>The Bills offence averaged \+0.50 <span class="gw-def"[^>]*>EPA per play<span class="gw-tip"', html)
    assert "studio?src=" in html and html.index("Graphics of the week") > html.index("Rising")
    assert [b.label for b in at.get("download_button")] == ["Download PNG"] * len(rows)


def test_home_without_the_file_or_with_a_lost_one_leaves_the_section_out(home, run_app, picked):  # noqa: F811
    at, out = home(None)
    assert not _errors(at) and "Graphics of the week" not in " ".join(m.value for m in at.markdown)
    # named by the manifest, gone from the release
    m = json.loads((out / "manifest.json").read_text())
    m["files"]["weekly_graphics"] = {"file": "gone.parquet", "sha256": "0", "lazy": True}
    (out / "manifest.json").write_text(json.dumps(m))
    at = run_app(snapshot_from=out)
    html = " ".join(m.value for m in at.markdown)
    assert not _errors(at) and "Graphics of the week" not in html and "Rising" in html
