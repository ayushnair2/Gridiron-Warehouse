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
        assert theme.contrast(theme.TEXT, theme.tint(fill)) >= 4.5  # both numbers in a tinted cell


def _markup(monkeypatch, draw) -> str:
    out = []
    monkeypatch.setattr(ui, "_html", out.append)
    draw()
    return "".join(out)


def test_a_tinted_cell_and_the_legend_use_the_same_colour(monkeypatch):
    steps = [5.0, 20.0, 50.0, 80.0, 95.0]
    df = pd.DataFrame({"v": steps})
    cells = _markup(monkeypatch, lambda: ui.table(df, [ui.Col("v", "V", ".0f")], pct=df))
    legend = _markup(monkeypatch, ui.percentile_legend)
    fills = re.findall(r'style="background:(#\w+)"', cells)
    assert fills == re.findall(r'style="background:(#\w+)"', legend) and len(fills) == 5
    # the percentile is in the cell's own ink, whose contrast is checked above
    assert not re.search(r'class="p [^"]*(pos|neg)', cells)


def test_a_labelled_bar_column_puts_zero_in_the_middle(monkeypatch):
    df = pd.DataFrame({"a": ["x", "y"], "v": [-1.0, 3.0]})
    html = _markup(monkeypatch, lambda: ui.table(df, [ui.Col("a", "A"), ui.Col("v", "worse, better", kind="div")]))
    assert html.count("--z:50.0%") == 2 and 'class="bar mid"' in html
    html = _markup(monkeypatch, lambda: ui.table(df, [ui.Col("a", "A"), ui.Col("v", "", kind="div")]))
    assert html.count("--z:25.0%") == 2


def test_notes_link_only_where_asked_and_stay_escaped(monkeypatch):
    html = _markup(monkeypatch, lambda: ui.note("[how](methods) <b> [x](javascript:alert) [[EPA]]"))
    assert '<a href="methods" target="_self">how</a>' in html and html.count("<a ") == 1
    assert "&lt;b&gt;" in html and "gw-tip" in html


def test_running_total_labels_name_the_best_of_the_rest():
    import charts
    d = pd.DataFrame({"id": ["a", "a", "b", "b"], "name": ["Al Ames"] * 2 + ["Bo Best"] * 2, "week": [1, 2] * 2,
                      "cum": [1.0, 5.0, 2.0, 9.0]})
    def labels(first, second):
        return {r["text"] for rows in charts.cumulative(d, [first, second], 2, "EPA").to_dict()["datasets"].values()
                for r in rows if "text" in r}
    assert labels("a", "b") == {"Ames 5", "best: Best 9"}
    assert labels("b", "a") == {"Best 9", "next: Ames 5"}


def test_why_model_quotes_the_counts_it_loses():
    import awardnotes
    full = pd.Series(dict(SEASONS=12, TOP1_MODEL=6, TOP1_EPA=6, TOP3_MODEL=10, TOP3_EPA=8, LOGLOSS_MODEL=1.366, LOGLOSS_EPA=2.192))
    live = pd.Series(dict(WEEK=15, SEASONS=10, TOP1_MODEL=4, TOP1_EPA=6, TOP3_MODEL=9, TOP3_EPA=8))
    text = awardnotes.why_model(full, live)
    assert "from week 15 it had the winner first more often (6 of 10 against 4)" in text and "1.37 against 2.19" in text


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


def test_a_value_that_prints_as_zero_has_no_colour(monkeypatch):
    out = []
    monkeypatch.setattr(ui, "_html", out.append)
    ui.table(pd.DataFrame({"n": ["a", "b", "c"], "v": [-0.3, -1.2, 2.0]}),
             [ui.Col("n", "Name"), ui.Col("v", "Value", "+.0f", kind="sign")])
    cells = re.findall(r'<td class="([^"]*)">([+-]?\d)</td>', out[0].replace("−", "-"))
    zero = [c for c, t in cells if t.strip("+-") == "0"]
    assert zero and not any(set(c.split()) & {ui.sign_class(-1), ui.sign_class(1)} for c in zero)
    assert any(ui.sign_class(-1) in c.split() for c, t in cells if t == "-1")


def test_the_sideways_hint_is_above_the_table_it_is_about(monkeypatch):
    df = pd.DataFrame({k: [1] for k in "abcdefg"})
    html = _markup(monkeypatch, lambda: ui.table(df, [ui.Col(k, k) for k in "abcdefg"]))
    assert html.index("slide the table sideways") < html.index("<table")
    html = _markup(monkeypatch, lambda: ui.table(df, [ui.Col("a", "a")]))
    assert "sideways" not in html  # nothing hidden, nothing to slide


def test_epa_per_play_always_has_its_sign():
    for key in ("epa_per_play", "epa_per_dropback", "rush_epa_per_carry", "rec_epa_per_target"):
        assert metrics.METRICS[key].fmt_value(0.1234) == "+0.123", key


def test_a_tapped_dot_is_named_with_a_link_and_the_explorer_does_not_jump(monkeypatch):
    html = _markup(monkeypatch, lambda: ui.picked("<b>Al", "BUF · EPA +0.1", "player?player=A&season=2026", "open the player page"))
    assert "&lt;b&gt;Al" in html and 'href="player?player=A&amp;season=2026"' in html
    explorer = (ROOT / "dashboard/views/explorer.py").read_text()
    assert "ui.picked(" in explorer and "switch_page" not in explorer


def test_the_headline_figure_has_its_own_row_up_to_900px_and_never_wraps():
    narrow = theme.CSS.split("@media (max-width: 900px) {")[1].split("\n}")[0]
    assert ".gw-hero > div:first-child { grid-column: 1 / -1" in narrow
    assert "white-space: nowrap" in theme.CSS.split(".gw-hero strong {")[1].split("}")[0]


def test_a_headline_name_wraps_on_a_phone_and_a_number_never_does(monkeypatch):
    html = _markup(monkeypatch, lambda: ui.hero([("Best record", "San Francisco 49ers", ""), ("Net", "+0.101", ""),
                                                 ("Made", "8 of 12", ""), ("Record", "14–3", "")]))
    assert '<strong class="words">San Francisco 49ers' in html
    assert "<strong>+0.101" in html and "<strong>14–3" in html and "<strong>8 of 12" in html
    assert "white-space: normal" in theme.CSS.split(".gw-hero strong.words {")[1].split("}")[0]


def test_departed_visitors_are_not_kept_for_long():
    import tomllib
    config = tomllib.loads((ROOT / ".streamlit/config.toml").read_text())
    assert config["server"]["disconnectedSessionTTL"] <= 30  # each one holds 2-3 MB


def test_places_are_given_by_the_printed_value():
    import teamstats
    g = pd.DataFrame([{"season": 2024, "team": t, "season_type": "REG", "game_id": f"g{i}", "plays": 1000, "total_epa": e, "success_rate": 0.5,
                       "def_plays": 1000, "def_epa": 0.0, "def_success_rate": 0.5}
                      for i, (t, e) in enumerate((("AA", 100.4), ("BB", 100.1), ("CC", 90.0)))])
    s = teamstats.team_seasons(g).set_index("team")
    assert s["net_rank"].to_dict() == {"AA": 1, "BB": 1, "CC": 3}  # both print +0.100
    ref = pd.DataFrame({"total_epa": [50.04, 50.01, 40.0], "qualified": True})
    assert [metrics.rank_text(r, "total_epa", ref, "QB", fmt=".1f") for _, r in ref.iterrows()] == ["1st of 3 QBs", "1st of 3 QBs", "3rd of 3 QBs"]
    # a share prints three digits: rounded to whole numbers, everybody was 1st
    ref = pd.DataFrame({"target_share": [0.2151, 0.2149, 0.170, 0.310], "qualified": True})
    assert [metrics.rank_text(r, "target_share", ref, "WR", fmt=".1%") for _, r in ref.iterrows()] == [
        "2nd of 4 WRs", "2nd of 4 WRs", "4th of 4 WRs", "1st of 4 WRs"]


def test_a_player_page_has_a_heading_a_screen_reader_can_find(monkeypatch):
    html = _markup(monkeypatch, lambda: ui.player_header("Al <b>", 9, "KC", None, "QB"))
    assert '<div class="gw-name" role="heading" aria-level="1">Al &lt;b&gt;</div>' in html


def test_rows_that_print_level_share_a_place(monkeypatch):
    drawn = []
    monkeypatch.setattr(ui, "_html", drawn.append)
    df = pd.DataFrame({"name": list("abcd"), "ints": [20, 17, 17, 16], "rate": [0.1004, 0.1001, 0.09, 0.08]})
    cols = [ui.Col("name", "Player", left=True), ui.Col("ints", "INT", ".0f"), ui.Col("rate", "Rate", ".3f")]
    ui.table(df, cols, rank="ints")
    ui.table(df, cols, rank="rate")
    assert [re.findall(r'<td class="rk">(\d+)</td>', h) for h in drawn] == [["1", "2", "2", "4"], ["1", "1", "3", "4"]]
