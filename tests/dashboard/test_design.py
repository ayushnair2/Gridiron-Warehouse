"""Colour contrast and season-rate arithmetic, checked without rendering anything."""

import re
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard"))

import components as ui  # noqa: E402
import glossary  # noqa: E402
import metrics  # noqa: E402
import theme  # noqa: E402

TEAMS = pd.read_csv(ROOT / "dbt/gridiron/seeds/teams.csv")


@pytest.mark.parametrize("team", list(TEAMS.itertuples()), ids=lambda t: t.team)
def test_team_colours_are_readable(team):
    # jersey number on the badge: normal-text minimum
    assert theme.contrast(theme.text_on(team.color), team.color) >= 4.5
    # badge ring / scatter dot against the page: non-text minimum
    assert theme.contrast(theme.identity_color(team.color, team.color2), theme.BG) >= 3


def test_text_and_percentile_fills_are_readable():
    for fg in [theme.TEXT, theme.TEXT_2]:
        for bg in [theme.BG, theme.SURFACE]:
            assert theme.contrast(fg, bg) >= 4.5
    for _, fill in theme.PCT_SCALE:
        assert theme.contrast(theme.PCT_TEXT, fill) >= 4.5


def test_percentile_scale_arms_get_stronger_away_from_the_middle():
    # each arm darkens toward the neutral middle; the poles are the most saturated
    fills = [f for _, f in theme.PCT_SCALE]
    def chroma(h):
        r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
        return max(r, g, b) - min(r, g, b)
    assert chroma(fills[0]) > chroma(fills[1]) > chroma(fills[2])
    assert chroma(fills[4]) > chroma(fills[3]) > chroma(fills[2])


def test_above_and_below_are_readable_and_never_a_series_colour():
    import charts
    for sign in (theme.POS, theme.NEG):
        assert theme.contrast(sign, theme.BG) >= 4.5
        assert sign not in charts.SERIES
    assert all(theme.contrast(c, theme.BG) >= 4.5 for c in charts.SERIES)


def test_nothing_is_set_smaller_than_13px():
    sources = [ROOT / "dashboard" / f for f in ("theme.py", "charts.py", "passingmap.py", "gamepage.py")]
    for path in sources:
        text = path.read_text()
        sizes = re.findall(r"font-size: (\d+(?:\.\d+)?)px", text) + re.findall(r"(?:fontSize|FontSize)[\"']?[=:] ?(\d+)", text)
        assert all(float(s) >= 13 for s in sizes), (path.name, sorted(set(sizes)))
    assert min(theme.FS.values()) >= 13


@pytest.mark.parametrize("path", sorted((ROOT / "dashboard/views").glob("*.py")), ids=lambda p: p.stem)
def test_pages_carry_no_styling_of_their_own(path):
    """Looks live in the theme and the shared components, so every page changes together."""
    text = path.read_text()
    assert "style=" not in text and "<style" not in text and "font-size" not in text
    assert not re.search(r"#[0-9A-Fa-f]{6}\b", text), "a page names a colour"


def test_definitions_are_found_by_the_labels_pages_use():
    assert set(glossary.ALIASES) <= set(glossary.TERMS)
    for label in ["EPA/play", "Total EPA", "CPOE (approx.)", "Tgt share", "80% range", "Sack %"]:
        assert "gw-tip" in ui.define(label), label
    assert ui.define("Games") == "Games"  # plain words stay plain
    html = ui.explain("rank by [[plays|epa_play]] <b>")
    assert "gw-tip" in html and "&lt;b&gt;" in html and "[[" not in html


def test_metric_labels_that_need_explaining_have_definitions():
    plain = {"Completion %", "TD %", "Pass yds / game", "Rush yds / game", "Rec yds / game", "Total TDs", "Catch %",
             "Yards / carry", "Yards / target", "Targets / game"}
    for m in metrics.METRICS.values():
        assert m.label in plain or glossary.find(m.label), m.label


def _season(**kw):
    base = {c: 0.0 for c in metrics.COUNT_COLS}
    base.update({"player_id": "P", "season": 2026, "position": "QB", "team_games": 2,
                 "player_name": "P", "teams": "A", "last_team": "A", "jersey_number": 1})
    base.update(kw)
    return pd.DataFrame([base])


def test_season_rates_are_totals_over_totals():
    # game 1: 30 attempts, 300 yds (10.0 Y/A); game 2: 10 attempts, 20 yds (2.0 Y/A)
    # average of game rates = 6.0; the season rate is 320 / 40 = 8.0
    d = metrics.prepare(_season(games=2, dropbacks=42, sacks=2, passing_yards=320))
    assert d["yards_per_attempt"].iloc[0] == pytest.approx(8.0)
    assert d["sack_rate"].iloc[0] == pytest.approx(100 * 2 / 42)


def test_qualifier_uses_team_games_and_official_attempts():
    # 28 dropbacks with 2 sacks is 26 attempts: short of 14 per team game over 2 games
    d = metrics.prepare(_season(games=2, dropbacks=28, sacks=2))
    assert not d["qualified"].iloc[0]
    d = metrics.prepare(_season(games=2, dropbacks=30, sacks=2))
    assert d["qualified"].iloc[0]


def test_percentile_counts_ties_half_and_flips_lower_is_better():
    ref = pd.Series([1.0, 2.0, 3.0, 4.0])
    assert metrics.percentile(3.0, ref) == pytest.approx(62.5)
    assert metrics.percentile(1.0, ref, higher_is_better=False) == pytest.approx(87.5)


def test_identical_search_labels_get_the_id_appended():
    rows = pd.concat([_season(player_id=pid, player_name="Mike Williams", position="WR")
                      for pid in ["A1", "B2"]])
    idx = metrics.player_index(metrics.prepare(rows))
    assert idx["label"].is_unique
    assert all(pid in idx.at[pid, "label"] for pid in ["A1", "B2"])
