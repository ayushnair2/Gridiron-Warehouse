"""The graphics of the week, run as the export runs them, over a small league whose answers are worked out here.

Two seasons of four teams, two games a week. Every game is the same ordinary one except for what is planted
in week 4 of 2026, the last finished week. Week 5 has one game played, with numbers that would win if it counted.
"""

import io
import json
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


def pid(team, job):
    return f"00-{list(TEAMS).index(team):03d}{JOBS.index(job):04d}"


def league(weeks={2025: 6, 2026: 5}, drop=(), big=True) -> dict[str, pd.DataFrame]:
    """The export's frames. `drop`: scheduled games not played yet."""
    offence, defence, kicks, team_rows, games, ahead, plays = [], [], [], [], [], [], {}
    for season, last in weeks.items():
        for week in range(1, last + 1):
            for away, home in (("KC", "BUF"), ("NYG", "DAL")):
                g = f"{season}_{week:02d}_{away}_{home}"
                base = {"SEASON": season, "WEEK": week, "GAME_ID": g}
                if g in drop:
                    ahead.append({**base, "GAME_TYPE": "REG", "GAMEDAY": pd.Timestamp("2026-10-12"), "HOME_TEAM": home, "AWAY_TEAM": away})
                    continue
                played = {**base, "SEASON_TYPE": "REG"}
                yards = {t: 200 + week for t in (home, away)}
                sacks, long = {home: 1.0, away: 1.0}, {home: 40, away: 40}
                if g == BIG and big:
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
                    epa = 30.0 if g == BIG and big and t == "BUF" else 3.0
                    team_rows.append({**played, "TEAM": t, "OPPONENT": o, "HOME_TEAM": home, "PLAYS": 60, "TOTAL_EPA": epa, "PASS_EPA": epa - 1,
                                      "RUSH_EPA": 1.0, "PASS_ATTEMPTS": 40, "RUSH_ATTEMPTS": 20, "SUCCESS_RATE": 0.5, "TOTAL_YARDS": y + 80,
                                      "TOUCHDOWNS": 1 + int(t == "DAL" or week == 2), "TURNOVERS": 0, "COMPLETIONS": 20, "PASSING_YARDS": y,
                                      "RUSHING_YARDS": 80, "FIRST_DOWNS": 20})
                games.append({**played, "GAME_TYPE": "REG", "GAMEDAY": pd.Timestamp("2026-10-04"), "HOME_TEAM": home, "AWAY_TEAM": away,
                              "HOME_SCORE": 24.0, "AWAY_SCORE": 23.0, "OVERTIME": False, "HAS_PLAYS": True})
                low = 0.003 if g == OTHER and big else 0.4  # the home team always wins from here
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
    return {"season_totals": totals, "teams": teams, "team_games": pd.DataFrame(team_rows), "games": pd.DataFrame(games),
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


WAITING = ("2026_05_NYG_DAL",)


@pytest.fixture(scope="module")
def picked(tmp_path_factory):
    return export.weekly_graphics(release(tmp_path_factory.mktemp("w") / "rel", league(drop=WAITING)))


def test_the_five_are_the_planted_ones_with_their_ranks_and_denominators(picked):
    d = picked
    assert (d["season"] == 2026).all() and (d["week"] == 4).all() and set(d["label"]) == {"Week 4, 2026"}
    # 2025 has 6 weeks of 2 games and 2026 has 4: 20 games, 40 team games, 10 weeks. week 5 isn't counted
    said = dict(zip(d["title"], d["subtitle"]))
    assert said["Bills QB threw for 480 yards against the Chiefs"] == \
        "Week 4, 2026 · most of 40 regular-season games with 15+ pass attempts since 1999"
    assert said["The Cowboys beat the Giants from an estimated win chance of 0.3%"] == \
        "Week 4, 2026 · lowest point for a winner in 20 regular-season games since 1999"
    rare = d.set_index("title")["rarity"]
    assert rare["Bills QB threw for 480 yards against the Chiefs"] == \
        "1 of 10 regular-season weeks since 1999 had a best at least this good, this one included."
    assert d["rank"].tolist() == list(range(1, len(d) + 1)) and len(d) <= 5
    assert d[["title", "subtitle", "filters", "minimum", "rarity", "alt"]].map(bool).all().all()
    assert d.loc[d["title"].str.startswith("Bills QB"), "minimum"].item() == "15+ pass attempts in the game"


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
    again = export.weekly_graphics(release(tmp_path / "rel", league(drop=WAITING)))
    for d, name in ((picked, "a"), (again, "b")):
        d.to_parquet(tmp_path / name, index=False)
    assert (tmp_path / "a").read_bytes() == (tmp_path / "b").read_bytes()


def spoiled(change) -> dict:
    frames = league(drop=WAITING)
    change(frames)
    return frames


def _team_yards(f):
    d = f["team_games"]
    d.loc[(d["GAME_ID"] == BIG) & (d["TEAM"] == "BUF"), "PASSING_YARDS"] = 470


def _season_file(f):
    # an older game the Stat Finder's table lacks: the rank and the count no longer agree
    d = f["player_games/2025"]
    d.loc[d["PLAYER_ID"] == pid("KC", "QB"), "PASSING_YARDS"] = 500


@pytest.mark.parametrize("change", [_team_yards, _season_file])
def test_a_number_the_second_path_disagrees_with_is_dropped_and_logged(tmp_path, capfd, change):
    d = export.weekly_graphics(release(tmp_path / "rel", spoiled(change)))
    out = capfd.readouterr().out
    assert "passing yards: DROPPED Bills QB threw for 480 yards" in out
    assert len(d) and not d["title"].str.contains("480").any()
    # what was as rare in the same game takes its place
    assert d["title"].str.contains("61-yard|4 sacks|0.50|380 receiving").any()


def test_a_kick_whose_play_text_is_missing_is_not_published(tmp_path, capfd):
    def silent(f):
        f["game_plays/2026"]["DESCRIPTION"] = None
        _team_yards(f)
    d = export.weekly_graphics(release(tmp_path / "rel", spoiled(silent)))
    out = capfd.readouterr().out
    assert "61-yard" not in " ".join(d["title"]) and ("longest field goal: DROPPED" in out or "longest field goal: Bills K" in out)


def test_a_first_week_still_being_played_says_so_far(tmp_path):
    d = export.weekly_graphics(release(tmp_path / "rel", league({2025: 6, 2026: 1}, drop=("2026_01_NYG_DAL",))))
    assert len(d) and (d["week"] == 1).all() and set(d["label"]) == {"Week 1, 2026 so far"}
    # nothing about the season, and one game means one graphic
    assert not d["title"].str.contains("through|in a row").any() and len(d) == 1
    assert d["subtitle"].str.startswith("Week 1, 2026 so far").all()


def test_ties_go_by_the_fixed_order_and_interest_comes_first(monkeypatch):
    import weekly

    def pick(kind, interest, player="", game=""):
        return weekly.Pick(kind, f"{kind} {player}", "", "", "", "", interest, {}, (), tuple, bool, player, game)
    rules = {"a": pick("x", 0.2, "p1"), "b": pick("x", 0.1, "p2"), "c": pick("x", 0.2, "p3"), "d": pick("x", 0.1, "p4"),
             "e": pick("y", 0.3, "p2"), "f": pick("y", 0.3, "p5", "g1"), "g": pick("z", 0.4, "p6", "g1"), "h": None}
    monkeypatch.setattr(weekly, "RULES", {k: (lambda wk, p=p: p) for k, p in rules.items()})
    monkeypatch.setattr(weekly, "Week", lambda w: SimpleNamespace(label="", season=2026, week=1))
    monkeypatch.setattr(weekly, "check", lambda wk, p: (b"", weekly.model.Spec(), "f"))
    monkeypatch.setattr(weekly, "small", lambda png: b"")
    lines = []
    d = weekly.choose(SimpleNamespace(games=lambda: pd.DataFrame({"x": [1]})), lines.append)
    # b and d are the rarest; a and c are a third and fourth of a kind; e repeats p2 and g repeats g1
    assert d["title"].tolist() == ["x p2", "x p4", "y p5"]
    assert any("h: no data" in s for s in lines)

    def broken(wk):
        raise KeyError("column")
    monkeypatch.setitem(weekly.RULES, "b", broken)
    d = weekly.choose(SimpleNamespace(games=lambda: pd.DataFrame({"x": [1]})), lines.append)
    assert d["title"].tolist() == ["x p4", "x p1", "y p2", "y p5"] and any("b: FAILED KeyError" in s for s in lines)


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
    rows.loc[0, "alt"] = 'A "quoted" <b> title'
    at, _ = home(rows)
    assert not _errors(at)
    html = " ".join(m.value for m in at.markdown)
    assert html.count("data:image/webp;base64,") == html.count(' alt="') == len(rows)
    assert 'alt="A &quot;quoted&quot; &lt;b&gt; title"' in html and "<script>" not in html
    assert "15+ pass attempts in the game" in html and html.count("Open in Studio") == len(rows)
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
