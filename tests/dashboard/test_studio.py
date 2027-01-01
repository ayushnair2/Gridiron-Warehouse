"""The Studio: every source against numbers worked out again from the raw rows, the links that lead to it,
and the page itself. How a graphic looks is test_studio_render.py's business."""

import importlib
import io
import itertools
import re
import sys
from dataclasses import replace
from html import unescape
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from PIL import Image

from fake_extras import CORNER, KICKER, OLD_LB, PUNTER, RETURNER, RUSHER
from test_app import (ALLEN, APP, DASHBOARD_MODULES, ONE_GAME, SNAP, TRADED, WILLIAMS_LAC, _errors, _fake_db, _html, _warehouse,  # noqa: F401
                      _words, published, run_app)

sys.path.insert(0, str(Path(APP).parent))

RAW = _warehouse()
GAME = next(g for g in RAW["games"]["GAME_ID"] if g.startswith("2026_14") and "BUF" in g)
QUERIES = {
    "finder game": "src=finder&who=QB&level=game&sort=epa&from=2026&to=2026",
    "finder season": "src=finder&who=DL&level=season&sort=sacks",
    "finder career": "src=finder&who=ANY&level=career&sort=rushing_yards",
    "finder player": f"src=finder&who=DEF&level=season&player={RUSHER}&sort=sacks",
    "finder kicks": "src=finder&who=K&level=game&sort=points",
    "player": f"src=player&player={ALLEN}&season=2026", "player map": f"src=player&player={ALLEN}&season=2026&t=map",
    "player trend": f"src=player&player={ALLEN}&season=2026&t=trend", "player stat": f"src=player&player={ALLEN}&t=stat",
    "compare": f"src=compare&p={ALLEN}:2025,{ALLEN}:2026", "compare three": f"src=compare&p={ALLEN}:2025,{ALLEN}:2026,QB1:2026",
    "leaders": "src=leaders&pos=QB&season=2026&by=epa_per_dropback", "leaders scatter": "src=leaders&pos=WR&t=scatter",
    "leaders all": "src=leaders&pos=ALL&by=receiving_yards", "leaders trend": "src=leaders&pos=ALL&by=total_epa&t=trend",
    "risers": "src=risers", "career": f"src=career&player={ALLEN}&by=passing_yards", "similar": f"src=similar&player={ALLEN}&season=2026",
    "situations": f"src=situations&player={ALLEN}&season=2026", "situations team": "src=situations&team=KC&season=2026&role=defence",
    "game": f"src=game&game={GAME}", "game box": f"src=game&game={GAME}&t=versus",
    "teams": "src=teams&season=2026", "teams board": "src=teams&season=2026&t=leaderboard", "team": "src=teams&team=KC&season=2026",
    "awards": "src=awards&award=MVP", "projections": "src=projections&pos=QB&by=YARDS",
    "search leaders": "src=search&q=most receiving yards 2026", "search split": "src=search&q=josh allen third down 2026",
    "search seasons": "src=search&q=josh allen epa by season", "search teams": "src=search&q=worst defense 2026",
    "search usage": "src=search&q=top target share 2026",
    "defenders": "src=defenders&season=2026&group=LB&by=tackles", "defender": f"src=defender&player={RUSHER}&season=2026",
    "kickers": "src=kickers&season=2026&by=points", "kicker": f"src=kicker&player={KICKER}&season=2026",
    "punters": "src=punters&season=2026", "punter": f"src=punter&player={PUNTER}&season=2026",
    "returners": "src=returners&season=2026", "returner": f"src=returner&player={RETURNER}&season=2026",
    "season": "src=season&season=2025", "matchup": "src=matchup&game=2026_15_KC_BUF",
    "draft": "src=draft&season=2018", "draft team": "src=draft&team=KC&from=1985", "draft teams": "src=draft&view=teams",
}


PATHS = {"./", *re.findall(r'_page\("\w+", "[^"]+", "([\w-]+)"\)', Path(APP).read_text())}


class Studio:
    """The Studio's modules bound to the app's fake warehouse."""

    def __init__(self, at=None):
        assert at is None or not _errors(at), _errors(at)
        self.w = sys.modules["warehouse"]
        from studio import model, sources, templates
        self.model, self.sources, self.templates = model, sources, templates

    def spec(self, query: str):
        return self.model.parse(dict(parse_qsl(query)))

    def make(self, query: str):
        return self.sources.make(self.spec(query), self.w)

    def content(self, query: str):
        return self.make(query).content

    def refused(self, query: str) -> str:
        with pytest.raises(self.sources.NoGraphic) as err:
            self.make(query)
        return str(err.value)


used_app = False  # whether a test has run the app since the shared warehouse was last loaded


@pytest.fixture(autouse=True)
def _notice_the_app(request):
    global used_app
    used_app |= "run_app" in request.fixturenames
    yield


@pytest.fixture
def studio(bound):
    global used_app
    if used_app:  # Streamlit's caches are shared by both copies of the modules
        st.cache_data.clear()
        st.cache_resource.clear()
        used_app = False
    return bound


@pytest.fixture(scope="module")
def bound():
    """One warehouse for every test that only reads it. A test that runs the app swaps the modules, and puts these back."""
    with pytest.MonkeyPatch.context() as m:
        m.delenv("GRIDIRON_DATA_SOURCE", raising=False)
        m.setitem(sys.modules, "db", _fake_db(predictions_exist=True))
        for name in DASHBOARD_MODULES:
            m.delitem(sys.modules, name, raising=False)
        st.cache_data.clear()
        st.cache_resource.clear()
        importlib.import_module("warehouse")
        yield Studio()


def raw(name: str) -> pd.DataFrame:
    return RAW[name].rename(columns=str.lower).copy()


def number(text: str) -> float:
    return float(text.replace(",", "").rstrip("%"))


def check_ranking(c, want: dict[str, float], fmt: str, up: bool = True) -> None:
    """Every row, its printed number, its place and the counts of what was left out, from {name: value}."""
    text = {n: format(v, fmt) for n, v in want.items()}
    assert len(c.rows) + c.more_rows == len(want)
    for r in c.rows:
        assert r.text == text[r.name], r
        better = sum((number(t) > number(r.text)) if up else (number(t) < number(r.text)) for t in text.values())
        assert r.rank == better + 1, r
        assert r.value == pytest.approx(want[r.name])
    assert len({r.name for r in c.rows}) == len(c.rows)
    last = c.rows[-1].text
    assert c.more_tied == sum(t == last for t in text.values()) - sum(r.text == last for r in c.rows)
    assert c.rows_lower_better is not up


# --- every source, and every template at every size ----------------------------------------------

@pytest.mark.parametrize("name", QUERIES)
def test_every_source_builds_and_draws(studio, name):
    built = studio.make(QUERIES[name])
    c = built.content
    spec = replace(studio.spec(QUERIES[name]), template=studio.sources.first_template(studio.spec(QUERIES[name]), built))
    assert spec.template in c.templates()
    assert c.title and c.scope and c.updated == "Data through week 14 of 2026"
    assert re.fullmatch(r"[a-z0-9-]{3,70}", c.file)
    assert built.page and built.href.partition("?")[0] in PATHS  # the way back is a page there is; Home's own is the root
    for r in c.rows:
        assert r.name and r.name.lower() not in ("nan", "none") and "nan" not in r.detail.lower(), r
    im, drawn = studio.templates.render(c, spec)
    assert im.size == (1080, 1080)
    everything = " ".join(t for t, _ in drawn.texts)
    assert all(word in everything for word in c.scope.split())  # the filters are always on the graphic


def test_every_template_and_size_from_real_sources(studio):
    seen = set()
    for query in ("player", "game", "compare", "leaders", "leaders scatter", "leaders trend"):
        c = studio.content(QUERIES[query])
        for template, size in itertools.product(c.templates(), studio.model.SIZES):
            _, w, h = studio.model.SIZES[size]
            with Image.open(io.BytesIO(studio.templates.png(c, replace(studio.spec(QUERIES[query]), template=template, size=size)))) as im:
                assert im.format == "PNG" and im.size == (w, h)
            seen.add((template, size))
    assert seen == set(itertools.product(studio.model.TEMPLATES, studio.model.SIZES))


@pytest.mark.parametrize("source", ["player", "awards", "teams", "finder", "game", "defenders", "kickers", "season", "matchup", "draft",
                                    "projections", "leaders", "search&q=most passing yards 2024", "situations&team=KC", "risers"])
def test_an_empty_warehouse_gives_a_sentence(run_app, source):  # noqa: F811
    s = Studio(run_app("views/methods.py", empty=True, predictions_exist=False))
    said = s.refused(f"src={source}")
    assert said[0].isupper() and said.endswith(".") and len(said) > 20


# --- the numbers, worked out again from the raw rows ----------------------------------------------

RATES = {  # metric -> (group, value from a raw season row)
    "epa_per_dropback": ("QB", lambda r: r["passing_epa"] / r["dropbacks"], "+.3f", True),
    "yards_per_attempt": ("QB", lambda r: r["passing_yards"] / (r["dropbacks"] - r["sacks"]), ".2f", True),
    "completion_pct": ("QB", lambda r: 100 * r["completions"] / (r["dropbacks"] - r["sacks"]), ".1f", True),
    "int_rate": ("QB", lambda r: 100 * r["interceptions"] / (r["dropbacks"] - r["sacks"]), ".1f", False),
    "sack_rate": ("QB", lambda r: 100 * r["sacks"] / r["dropbacks"], ".1f", False),
    "yards_per_carry": ("RB", lambda r: r["rushing_yards"] / r["carries"], ".2f", True),
    "rush_yds_pg": ("RB", lambda r: r["rushing_yards"] / r["games"], ".1f", True),
    "catch_rate": ("WR", lambda r: 100 * r["receptions"] / r["targets"], ".1f", True),
    "rec_epa_per_target": ("WR", lambda r: r["receiving_epa"] / r["targets"], "+.3f", True),
}


@pytest.mark.parametrize("by", RATES)
def test_leaders_match_the_raw_rows(studio, by):
    group, value, fmt, up = RATES[by]
    volume, least = {"QB": (lambda r: r["dropbacks"] - r["sacks"], 14), "RB": (lambda r: r["carries"], 6.25),
                     "WR": (lambda r: r["receptions"], 1.875)}[group]
    d = raw("season_totals")
    d = d[(d["season"] == 2026) & (d["position"] == group)]
    # two receivers share a name, so names alone can't be the key here
    d["player_name"] = [f"{n} {t}" if n == "Mike Williams" else n for n, t in zip(d["player_name"], d["team"])]
    want = {r["player_name"]: value(r) for r in d.to_dict("records") if volume(r) >= least * r["team_games"]}
    c = studio.content(f"src=leaders&pos={group}&season=2026&by={by}")
    c = replace(c, rows=tuple(replace(r, name=f"{r.name} {r.detail[:3]}") if r.name == "Mike Williams" else r for r in c.rows))
    check_ranking(c, want, fmt, up)
    assert "2026 regular season through week 14" in c.scope and f"minimum {least:g}" in c.scope


def test_filters_on_the_explorer_carry_over(studio):
    d = raw("season_totals")
    d = d[(d["season"] == 2026) & (d["position"] == "WR") & d["teams"].isin(["GB/BAL", "NYJ"])]
    c = studio.content("src=leaders&pos=WR&season=2026&by=targets_pg&team=BAL,NYJ&min=0")
    check_ranking(c, {r["player_name"]: r["targets"] / r["games"] for r in d.to_dict("records")}, ".1f")
    assert "no minimum" in c.scope and "Ravens" in c.scope and "Jets" in c.scope
    assert "minimum 2.5 receptions" in studio.content("src=leaders&pos=WR&min=2.5").scope
    assert studio.refused("src=leaders&pos=WR&min=999") == "No WRs match these filters, so there is nothing to draw."


def test_scatter_plots_the_raw_rows(studio):
    d = raw("season_totals")
    d = d[(d["season"] == 2026) & (d["position"] == "QB")]
    want = {r["player_name"]: (r["passing_epa"] / r["dropbacks"], 100 * r["sacks"] / r["dropbacks"]) for r in d.to_dict("records")}
    s = studio.content("src=leaders&pos=QB&season=2026&x=epa_per_dropback&y=sack_rate&t=scatter").scatter
    assert {p.name: (p.x, p.y) for p in s.points} == {k: pytest.approx(v) for k, v in want.items()}
    assert s.x_up and not s.y_up


@pytest.mark.parametrize("column", ["passing_yards", "rushing_yards", "receiving_yards", "total_epa"])
def test_boards_rank_everyone(studio, column):
    d = raw("season_totals")
    d = d[d["season"] == 2026].assign(total_epa=lambda x: x["passing_epa"] + x["rushing_epa"] + x["receiving_epa"])
    d["player_name"] = [f"{n} {t}" if n == "Mike Williams" else n for n, t in zip(d["player_name"], d["team"])]
    c = studio.content(f"src=leaders&pos=ALL&season=2026&by={column}")
    c = replace(c, rows=tuple(replace(r, name=f"{r.name} {r.detail[5:8]}") if r.name == "Mike Williams" else r for r in c.rows))
    check_ranking(c, dict(zip(d["player_name"], d[column])), ".1f" if column == "total_epa" else ",.0f")


def test_running_totals(studio):
    g = raw("player_games")
    g = g[(g["player_id"] == ALLEN) & (g["season"] == 2026)].sort_values("week")
    for query in (QUERIES["player trend"], QUERIES["leaders trend"]):
        line = next(x for x in studio.content(query).trend.lines if x.name == "Josh Allen")
        assert [x for x, _ in line.points] == list(range(1, 15))
        assert [y for _, y in line.points] == pytest.approx(g["epa"].cumsum().tolist())


def test_player_card(studio):
    d = raw("season_totals")
    qbs = d[(d["season"] == 2026) & (d["position"] == "QB")].assign(total=lambda x: x["passing_epa"] + x["rushing_epa"])
    r = qbs[qbs["player_id"] == ALLEN].iloc[0]
    c = studio.content(QUERIES["player"])
    got = {f.label: f for f in c.card.figures}
    assert got["Pass yards"].text == f"{r['passing_yards']:,.0f}" == "3,400"
    assert got["Completion %"].text == f"{100 * r['completions'] / (r['dropbacks'] - r['sacks']):.1f}%"
    for label, column in (("Pass yards", qbs["passing_yards"]), ("Pass TDs", qbs["passing_tds"]), ("Total EPA", qbs["total"]),
                          ("EPA / dropback", qbs["passing_epa"] / qbs["dropbacks"])):
        mine = column[qbs["player_id"] == ALLEN].iloc[0]
        place = 1 + int((column > mine).sum())
        assert got[label].note == f"{place}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(place, 'th') } of 7 QBs"
        assert got[label].percentile == pytest.approx(100 * ((column < mine).sum() + 0.5) / 7)
        assert got[label].value == pytest.approx(mine)
    assert c.card.number == "17" and "14 games" in c.card.detail and "Buffalo Bills" in c.card.detail


def test_below_the_qualifier_has_no_rank(studio):
    c = studio.content(f"src=player&player={ONE_GAME}")
    assert "Below the qualifier" in c.notes[0] and "ranks among" not in c.scope
    assert all(f.percentile is None and " of " not in f.note for f in c.card.figures)


def test_a_player_who_moved(studio):
    c = studio.content(f"src=player&player={TRADED}&t=card")
    assert "Baltimore Ravens" in c.card.detail and "played for GB, then BAL" in c.card.detail


def test_compare(studio):
    c = studio.content(QUERIES["compare"])
    d = raw("season_totals").set_index(["player_id", "season"])
    for card, season in zip(c.versus, (2025, 2026)):
        r, got = d.loc[(ALLEN, season)], {f.label: f.text for f in card.figures}
        assert got["Games"] == f"{r['games']}" and got["Pass yards"] == f"{r['passing_yards']:,.0f}"
        assert got["Interceptions"] == f"{r['interceptions']:.0f}"
        assert got["Sack %"] == f"{100 * r['sacks'] / r['dropbacks']:.1f}"
        assert got["Total EPA"] == f"{r['passing_epa'] + r['rushing_epa'] + r['receiving_epa']:.1f}"
        assert next(f for f in card.figures if f.label == "Games").neutral
    assert [f.label for f in c.versus[0].figures] == [f.label for f in c.versus[1].figures]
    assert c.lower_better == {"Interceptions", "INT %", "Sack %"}
    g = raw("player_games")
    g = g[(g["player_id"] == ALLEN) & (g["season"] == 2025)].sort_values("week")["epa"].to_numpy()
    assert [y for _, y in c.trend.lines[0].points] == pytest.approx([g[max(0, i - 3):i + 1].mean() for i in range(len(g))])
    three = studio.make(QUERIES["compare three"])
    assert not three.content.versus and three.opens == "trend" and len(three.content.trend.lines) == 3 and "last 4 games" in three.content.subtitle


def test_passing_map(studio):
    z = raw("passing_zones")
    z = z[(z["season"] == 2026) & (z["role"] == "passer")]
    c = studio.content(QUERIES["player map"])
    assert len(c.passmap.zones) == 12
    for zone in c.passmap.zones:
        at = z[(z["depth"] == zone.depth) & (z["direction"] == zone.direction)].set_index("player_id")
        mine, league = at.loc[ALLEN], at.loc["LEAGUE"]
        gap = mine["epa"] / mine["attempts"] - league["epa"] / league["attempts"]
        assert zone.gap == pytest.approx(gap) and zone.gap_text == f"{gap:+z.2f}"
        assert zone.lines[0] == f"{mine['attempts']} throws" and zone.lines[1] == f"{100 * mine['completions'] / mine['attempts']:.0f}% complete"
    assert "2 more had no recorded zone" in c.notes[0] and "288 throws" in c.scope
    share = studio.content(QUERIES["player map"] + "&by=share").passmap
    assert all(z.lines[1] == "8.3% of throws" for z in share.zones) and "Share of throws" in share.measure
    small = studio.content(f"src=player&player={TRADED}&t=map")  # six targets a zone
    assert all(z.small for z in small.passmap.zones)


def test_finder_games_and_seasons(studio):
    d = raw("all_player_games")
    q = d[(d["position"] == "QB") & (d["season"] == 2026)]
    c = studio.content(QUERIES["finder game"])
    assert len(c.rows) + c.more_rows == len(q)
    assert [r.value for r in c.rows] == pytest.approx(q["epa"].sort_values(ascending=False).head(25).tolist())
    shown = q["epa"].map("{:.1f}".format)
    assert c.more_tied == (shown == c.rows[-1].text).sum() - sum(r.text == c.rows[-1].text for r in c.rows)
    assert "Quarterbacks" in c.scope and "2026 regular season" in c.scope
    s = raw("defender_games")
    s = s[(s["season_type"] == "REG") & s["position"].isin(["DE", "DT"])].groupby(["player_name", "season"])["sacks"].sum()
    c = studio.content(QUERIES["finder season"])
    assert {(r.name, r.detail[-4:]): r.value for r in c.rows} == {(n, str(y)): v for (n, y), v in s.items()}
    k = raw("kicker_games")
    c = studio.content(QUERIES["finder kicks"])
    assert c.rows[0].text == "9" and c.rows[0].rank == c.rows[-1].rank == 1 and c.more_tied == (k["points"] == 9).sum() - 25


def test_finder_says_how_far_a_running_season_has_got(studio):
    one = studio.content("src=finder&who=QB&level=season&sort=passing_yards&from=2026&to=2026")
    assert "2026 regular season through week 14" in one.scope and one.subtitle == "2026 regular season through week 14"
    many = studio.content("src=finder&who=QB&level=season&sort=passing_yards")
    assert many.scope.endswith("2026 through week 14") and "1999–2026 regular season" in many.scope
    assert "week" not in studio.content("src=finder&who=QB&level=season&sort=passing_yards&to=2025").scope


def test_a_search_answer_runs_its_query_once(studio, monkeypatch):
    import finder
    ran = []
    real = finder.run
    st.cache_resource.clear()
    monkeypatch.setattr(finder, "run", lambda q, *a, **k: ran.append(q) or real(q, *a, **k))
    c = studio.content("src=search&q=qb games with 200+ passing yards")
    assert c.rows and len(ran) == len(set(ran)), ran


def test_finder_states_its_filters_and_gaps(studio):
    c = studio.content("src=finder&who=LB&level=season&sort=tackles&f=tackles.gte.20&from=2004&to=2026")
    assert "20+ tackles" in c.scope and "2004–2026 regular season" in c.scope and "20+ tackles" in c.title
    assert not c.notes  # tackles were always recorded; the gaps of stats beside them aren't this graphic's business
    # and those stats aren't printed, since a dash would need explaining
    assert all("TFL" not in label and "loss" not in label for r in c.rows for label, _ in r.extra)
    c = studio.content("src=finder&who=LB&level=season&sort=tackles_for_loss")
    assert any("not recorded 2003–2011" in n for n in c.notes)
    assert "minimum 200 attempts" in studio.content("src=finder&who=QB&level=season&sort=completion_pct").scope
    assert "Nothing matches" in studio.refused("src=finder&who=QB&f=passing_yards.gte.900")


def test_teams(studio):
    g = raw("team_games")
    g = g[g["season"] == 2026]
    off = g.groupby("team")["total_epa"].sum() / g.groupby("team")["plays"].sum()
    dfn = g.groupby("opponent")["total_epa"].sum() / g.groupby("opponent")["plays"].sum()
    names = raw("team_colors").set_index("team")["team_name"]
    c = studio.content(QUERIES["teams board"])
    check_ranking(c, {names[t]: off[t] - dfn[t] for t in off.index}, "+.3f")
    check_ranking(studio.content("src=teams&season=2026&by=def&t=leaderboard"), {names[t]: dfn[t] for t in dfn.index}, "+.3f", up=False)
    assert np.array(sorted((p.x, p.y) for p in c.scatter.points)) == pytest.approx(np.array(sorted((off[t], dfn[t]) for t in off.index)))
    assert not c.scatter.y_up
    card = studio.content(QUERIES["team"]).card
    got = {f.label: f for f in card.figures}
    assert got["Offence EPA per play"].text == f"{off['KC']:+.3f}"
    assert got["Offence EPA per play"].note.startswith(str(1 + int((off > off["KC"]).sum())))
    assert got["Defence EPA allowed"].note.startswith(str(1 + int((dfn < dfn["KC"]).sum())))
    r = raw("games")
    home, away = ((r["season"] == 2026) & (r[f"{x}_team"] == "KC") for x in ("home", "away"))
    assert got["Record"].text == f"{home.sum()}–{away.sum()}"  # the fakes' home side always wins 24–20
    worst = studio.content(QUERIES["search teams"])
    assert [x.value for x in worst.rows] == pytest.approx(sorted(dfn, reverse=True)) and worst.title.startswith("Worst")


def test_a_team_has_the_name_and_code_of_its_season(studio, monkeypatch):
    then, now = (studio.content(f"src=teams&season={y}&t=leaderboard") for y in (2025, 2026))
    assert "San Diego Chargers" in [r.name for r in then.rows] and "Los Angeles Chargers" in [r.name for r in now.rows]
    # the codes themselves come from the game ids, through the helper the pages use
    monkeypatch.setattr(studio.w, "codes_then", lambda: {("LAC", 2025): "SD"})
    t = studio.sources._Teams(studio.w)
    assert t.code("LAC", 2025) == "SD" and t.code("KC/LAC", 2025) == "KC/SD" and t.code("LAC", 2026) == "LAC"
    rows = studio.content("src=finder&who=WR&level=game&from=2025").rows + studio.content("src=finder&who=WR&level=career").rows
    assert not any(re.search(r"\bLAC\b", r.detail) and "2025" in r.detail for r in rows)


def test_awards_and_projections_say_they_are_estimates(studio):
    p = RAW["AWARD_PROBABILITIES"]
    p = p[p["AWARD"] == "MVP"]
    c = studio.content(QUERIES["awards"])
    check_ranking(c, dict(zip(p["PLAYER_NAME"], p["PROB"])), ".1%")
    assert c.notes[0].startswith("Model estimate, not odds") and "Model estimate" in c.subtitle
    d = RAW["PLAYER_PROJECTIONS"]
    for pos, by, fmt in (("QB", "YARDS", ",.0f"), ("WRTE", "TDS", ".1f")):
        c = studio.content(f"src=projections&pos={pos}&by={by}")
        mine = d[d["POSITION_GROUP"] == pos]
        assert [r.text for r in c.rows] == [format(v, fmt) for v in mine[f"PROJ_{by}_TOTAL"]]
        assert c.notes[0].startswith("Model estimate, not odds") and "80% range" in c.rows[0].detail
        assert f"held {RAW['PROJECTION_BACKTEST_TOTALS'].iloc[0]['COVERAGE_80']:.0%}" in c.notes[1] or pos != "QB"


def test_game(studio):
    c = studio.content(QUERIES["game"])
    p = raw("game_plays")
    p = p[p["game_id"] == GAME].sort_values("play_number")
    line = c.game.line
    assert c.game.home_score == "24" and c.game.away_score == "20" and not c.game.neutral and c.game.status == "Final"
    # from each snap on, the line stands at what the play made of the chance
    assert line[0] == (0.0, 0.5)
    after = p["home_wp"].tolist()[1:]
    assert [v for _, v in line[1:40]] == pytest.approx(after) and [x for x, _ in line[1:40]] == p["elapsed_seconds"].tolist()[:39]
    big = p.nsmallest(6, "swing_rank")
    assert [(x, y) for x, y, _, _ in c.game.moments] == [(e, a) for e, a in zip(big["elapsed_seconds"], big["home_wp_after"])]
    assert all(f"+{100 * s:.0f}: J.Allen pass" in m[3] for s, m in zip(big["swing"], c.game.moments))
    assert [q for _, q in c.game.quarters] == ["Q1", "Q2", "Q3", "Q4"]
    box = {f.label: f for f in c.versus[1].figures}
    t = raw("team_games").set_index(["game_id", "team"]).loc[(GAME, GAME.split("_")[3])]
    assert box["Total yards"].text == "330" and box["Points"].text == "24"
    assert box["EPA per play"].text == f"{t['total_epa'] / 60:+z.3f}" and box["Plays"].neutral


def test_defenders_and_kickers(studio):
    d = raw("defender_seasons")
    lbs = d[(d["season"] == 2026) & (d["position_group"] == "LB") & d["is_qualified"]]
    check_ranking(studio.content(QUERIES["defenders"]), dict(zip(lbs["player_name"], lbs["tackles"])), ",.0f")
    row = d[(d["player_id"] == RUSHER) & (d["season"] == 2026)].iloc[0]
    got = {f.label: f for f in studio.content(QUERIES["defender"]).card.figures}
    assert got["Sacks"].text == f"{row['sacks']:.1f}" == "14.0" and got["Snaps"].text == "700"
    line = studio.content(QUERIES["defender"] + "&t=trend").trend.lines[0]
    assert [y for _, y in line.points] == list(range(1, 15))
    k = raw("kicker_seasons")
    now = k[k["season"] == 2026]
    check_ranking(studio.content(QUERIES["kickers"]), dict(zip(now["player_name"], now["points"])), ",.0f")
    got = {f.label: f.text for f in studio.content(QUERIES["kicker"]).card.figures}
    r = now.iloc[0]
    assert got["Field goal %"] == f"{100 * r['fg_made'] / r['fg_att']:.1f}" and got["50+ yards"] == f"{r['fg_made_50']}/{r['fg_att_50']}"


def test_punters_and_returners(studio):
    c = studio.content(QUERIES["punters"])
    assert [(r.name, r.text) for r in c.rows] == [("Al Coffin", "42.0"), ("Boomer Legg", "41.4")] and "2.5 punts per team game" in c.scope
    got = {f.label: f.text for f in studio.content(QUERIES["punter"]).card.figures}
    assert got["Net punt average"] == "41.4" and got["Punts"] == "70" and got["Touchback %"] == "20.0"
    got = {f.label: f.text for f in studio.content(QUERIES["returner"]).card.figures}
    assert got["Punt return average"] == "12.5" and got["Punt returns"] == "28"
    low = studio.content(QUERIES["returner"] + "&group=KR")
    assert {f.label: f.text for f in low.card.figures}["Kickoff returns"] == "3" and "Below the qualifier" in low.notes[0]
    assert [y for _, y in studio.content(QUERIES["punter"] + "&t=trend").trend.lines[0].points] == list(range(1, 15))


def test_unrecorded_defence_is_said_and_never_zero(studio):
    c = studio.content(f"src=defender&player={OLD_LB}&season=2004")
    assert "Not recorded in 2004: " in c.notes[0] and "tackles for loss" in c.notes[0]
    assert not {"Tackles for loss", "Pressures", "Snaps"} & {f.label for f in c.card.figures}
    assert "recorded since 2018" in studio.refused("src=defenders&season=2004&group=LB&by=pressures")


def test_season_records(studio):
    t = raw("team_seasons")
    t = t[t["season"] == 2025]
    c = studio.content(QUERIES["season"])
    names = {"LAC": "San Diego Chargers", **{k: v for k, v in raw("team_colors").set_index("team")["team_name"].items() if k != "LAC"}}
    want = {names[r["team"]]: (f"{r['wins']}–{r['losses']}", r["win_pct"], r["points_for"] - r["points_against"]) for r in t.to_dict("records")}
    assert {r.name: r.text for r in c.rows} == {k: v[0] for k, v in want.items()}
    assert [r.name for r in c.rows] == sorted(want, key=lambda k: (-want[k][1], -want[k][2]))
    assert all(f"{want[r.name][2]:+.0f} points" in r.detail for r in c.rows)


@pytest.mark.parametrize("scored", [True, False])
def test_records_are_final_once_the_playoffs_start(studio, scored):
    """The 2026 season isn't complete, but its regular season is over: one wild card game is played, or only scheduled."""
    before = studio.content("src=season&season=2026")
    assert before.subtitle.startswith("Through week 14") and "so far" in before.scope
    games, ahead = studio.w.games(), studio.w.upcoming_games()
    if scored:
        card = games[games["season"] == 2026].iloc[:1].assign(game_id="2026_19_KC_BUF", week=19, season_type="POST", game_type="WC")
        w = Changed(studio.w, games=pd.concat([games, card], ignore_index=True), upcoming_games=ahead.iloc[:0])
    else:
        w = Changed(studio.w, upcoming_games=ahead.iloc[:1].assign(game_id="2026_19_KC_BUF", week=19, game_type="WC"))
    c = studio.sources.make(studio.spec("src=season&season=2026"), w).content
    assert c.subtitle == "Regular season" and "so far" not in c.scope
    assert [(r.name, r.text) for r in c.rows] == [(r.name, r.text) for r in before.rows]


def test_matchup(studio):
    c = studio.content(QUERIES["matchup"])
    assert [k.name for k in c.versus] == ["Chiefs", "Bills"]
    g = raw("team_games")
    g = g[g["season"] == 2026]
    net = {t: g[g["team"] == t]["total_epa"].sum() / 60 / (g["team"] == t).sum() - g[g["opponent"] == t]["total_epa"].sum() / 60 / (g["team"] == t).sum()
           for t in ("KC", "BUF")}
    assert [next(f.text for f in k.figures if f.label == "Net EPA/play") for k in c.versus] == [f"{net['KC']:+.3f}", f"{net['BUF']:+.3f}"]
    t = raw("team_seasons").set_index(["season", "team"])
    assert next(f.text for f in c.versus[1].figures if f.label == "Record") == f"{t.at[(2026, 'BUF'), 'wins']}–{t.at[(2026, 'BUF'), 'losses']}"
    assert "aren't a forecast" in c.notes[0]
    # a link made before kick-off still works after it
    assert studio.content(f"src=matchup&game={GAME}").game is not None


def test_draft(studio):
    d = raw("draft_picks")
    d["over"] = d["career_value"].fillna(0) - d["slot_value"]  # a player who never played counts as 0
    c, now = studio.content(QUERIES["draft"]), d[d["season"] == 2018]
    check_ranking(c, dict(zip(now["player_name"], now["over"])), "+.0f")
    assert {(p.x, p.y) for p in c.scatter.points} == set(zip(now["pick"], now["career_value"].fillna(0)))
    assert "career value yet" in studio.refused("src=draft&season=2026")
    worst = studio.content("src=search&q=worst draft picks 2018")
    check_ranking(worst, dict(zip(now["player_name"], now["over"])), "+.0f", up=False)
    assert f"{now['career_value'].isna().sum()} never played, counted as 0" in worst.scope
    for q in (QUERIES["draft"], "src=draft&team=KC&from=1985&to=2026", "src=draft&view=teams&from=1985&to=2026", "src=search&q=worst draft picks 2018"):
        k = studio.content(q)
        assert k.credit == "Data: Pro Football Reference, via nflverse (CC BY 4.0)" and "Approximate Value, via nflverse" in k.notes[0]
    assert "Pro Football" not in studio.content(QUERIES["leaders"]).credit
    assert any(n.startswith("Career value =") for n in worst.notes) and any(n.startswith("Expected =") for n in worst.notes)
    old = d[d["slot_value"].notna()]
    built = studio.make("src=draft&team=KC&from=1985&to=2026")
    kc = old[old["team"] == "KC"]
    check_ranking(built.content, dict(zip(kc["player_name"], kc["over"])), "+.0f")
    assert built.opens == "trend" and built.content.trend.lines[0].points == tuple(kc.groupby("season")["over"].sum().items())
    assert "2025 and 2026" in " ".join(built.content.notes)
    names = raw("team_colors").set_index("team")["team_name"]
    c = studio.content("src=draft&view=teams&from=1985&to=2018")
    check_ranking(c, {names[k]: v for k, v in old.groupby("team")["over"].mean().items()}, "+.1f")


def test_situations(studio):
    s = raw("splits")
    c = studio.content(QUERIES["situations"])
    assert len(c.rows) == 17 and all(r.text == "+0.000" and "40 dropbacks" in r.detail for r in c.rows)  # the league's rows are the same
    s = s[(s["entity"] == "player") & (s["entity_id"] == ALLEN) & (s["season"] == 2026) & (s["split"] == "down") & (s["value"] == "3")].iloc[0]
    card = studio.content(QUERIES["search split"]).card
    got = {f.label: f.text for f in card.figures}
    assert got["EPA per play"] == f"{s['epa'] / s['plays']:+.3f}" and got["Dropbacks"] == "40" and got["Yards per play"] == "5.8"
    assert "3rd down" in card.detail


def test_search_answers(studio):
    d = raw("season_totals")
    now = d[d["season"] == 2026]
    c = studio.content(QUERIES["search leaders"])
    assert [r.value for r in c.rows] == sorted(now["receiving_yards"], reverse=True)[:25]
    line = studio.content(QUERIES["search seasons"]).trend.lines[0]
    mine = d[d["player_id"] == ALLEN].sort_values("season")
    assert line.points == tuple(zip(mine["season"], mine["passing_epa"] + mine["rushing_epa"]))
    u = raw("receiver_usage").merge(now[["player_id", "season", "position", "team_games"]], on=["player_id", "season"])
    u = u[(u["position"] == "WR") & (u["receptions"] >= 1.875 * u["team_games"])]
    c = studio.content(QUERIES["search usage"])
    assert [r.text for r in c.rows] == [f"{v:.1%}" for v in sorted(u["target_share"], reverse=True)]
    assert "matches" in studio.refused("src=search&q=mike williams 2026")
    assert studio.refused("src=search&q=asdf qwer zxcv").endswith((".", "'"))
    assert "Search page first" in studio.refused("src=search&q=  ")


def test_one_place_is_one_number(studio):
    """Ties share a place and are counted when the cut falls among them."""
    d = pd.DataFrame({"n": list("abcdefgh"), "v": [5.0, 4.04, 3.96, 3.0, 3.0, 3.0, 3.0, np.nan]})
    keep, studio.sources.KEEP = studio.sources.KEEP, 5
    try:
        got = studio.sources._ranked(d, "v", ".1f", True, lambda r: r["n"], lambda r: "", lambda r: "")
    finally:
        studio.sources.KEEP = keep
    assert [(r.name, r.rank, r.text) for r in got["rows"]] == [("a", 1, "5.0"), ("b", 2, "4.0"), ("c", 2, "4.0"), ("d", 4, "3.0"), ("e", 4, "3.0")]
    assert (got["more_rows"], got["more_tied"], got["rows_lower_better"]) == (2, 2, False)


class Changed:
    """The warehouse with some frames swapped."""

    def __init__(self, w, **frames):
        self._w, self._frames = w, frames

    def __getattr__(self, name):
        return (lambda *_: self._frames[name]) if name in self._frames else getattr(self._w, name)


def test_teams_that_print_alike_share_a_place(studio):
    g = studio.w.team_games().copy()
    # a hair apart: +0.0500 and +0.0499 a play, +0.0571 and +0.0570 a pass
    g["total_epa"], g["def_epa"] = g["team"].map({"KC": 3.0, "BUF": 2.998}).fillna(1.0), 0.6
    g["pass_epa"] = g["team"].map({"KC": 2.0, "BUF": 1.999}).fillna(1.0)
    w = Changed(studio.w, team_games=g)
    for code in ("KC", "BUF"):
        got = {f.label: f for f in studio.sources.make(studio.spec(f"src=teams&team={code}&season=2026"), w).content.card.figures}
        assert (got["Net EPA per play"].text, got["Net EPA per play"].note) == ("+0.040", "1st of 8 teams")
        assert (got["Offence EPA per play"].text, got["Offence EPA per play"].note) == ("+0.050", "1st of 8")
        assert got["Defence EPA allowed"].note == "1st of 8"
    sides = studio.sources.make(studio.spec(QUERIES["matchup"]), w).content.versus
    got = [next(f for f in s.figures if f.label == "Passing EPA/play") for s in sides]
    assert [(f.text, f.note) for f in got] == [("+0.057", "1st of 8")] * 2
    # the player side: two passers who both print 8.1 are level in a comparison
    s = studio.w.season_table().copy()
    pair = [("QB1", 8.149), ("QB2", 8.051)]
    s.loc[(s["group"] == "QB") & (s["season"] == 2026), "sack_rate"] = 9.0
    for pid, v in pair:
        s.loc[(s["player_id"] == pid) & (s["season"] == 2026), "sack_rate"] = v
    c = studio.sources.make(studio.spec("src=compare&p=QB1:2026,QB2:2026"), Changed(studio.w, season_table=s)).content
    assert [(f.text, f.note) for k in c.versus for f in k.figures if f.label == "Sack %"] == [("8.1", "1st of 7")] * 2


def test_every_card_leads_with_a_number(studio):
    seen = 0
    for query in [*QUERIES.values(), "src=search&q=mike williams lac target share 2026", "src=search&q=sammy moves target share 2026",
                  "src=search&q=sammy moves depth of target 2026"]:
        try:
            card = studio.content(query).card
        except studio.sources.NoGraphic:
            continue
        for k in filter(None, [card]):
            seen += 1
            assert re.fullmatch(r"[+-]?[\d,.]+%?", k.figures[0].text), (query, k.figures[0])
            assert not any(re.search(r"^[A-Z]{2,3}(/|$)", f.text) for f in k.figures), query  # a team isn't a figure
    assert seen >= 10
    usage = studio.content("src=search&q=sammy moves target share 2026").card.figures[0]
    assert (usage.label, usage.text) == ("Target share", "14.0%")
    assert studio.content("src=search&q=sammy moves depth of target 2026").card.figures[0].text == "9.0"


# --- the address ----------------------------------------------------------------------------------

def test_the_address_holds_everything(studio):
    m = studio.model
    for query in QUERIES.values():
        spec = replace(studio.spec(query), size="story", mode="light", accent="teal", rows=7, title="Mine & yours? 100% #1", subtitle="a=b")
        again = m.parse(dict(parse_qsl(urlsplit(spec.url()).query)))
        assert again == spec


@pytest.mark.parametrize("query,said", [
    ("src=nope", "doesn't name a stat"), ("src=player", "No player with that id"), ("src=player&player=<b>x</b>", "No player with that id"),
    (f"src=player&player={ALLEN}&season=1950", "in that season"), (f"src=player&player={ALLEN}&season=²", "in that season"),
    ("src=game&game=2026_99_X_Y", "No played game"), ("src=teams&team=XX", "No team"), ("src=teams&season=1901", "no data for that season"),
    ("src=compare&p=a,b,c", "needs two"), (f"src=compare&p={ALLEN}:2026", "needs two"), (f"src=compare&p={ALLEN}:2026,RB1:2026", "needs two"),
    ("src=matchup&game=zz", "No game to come"), ("src=draft&team=ZZ", "No drafts"), ("src=career&player=x", "No player"),
    (f"src=similar&player={ONE_GAME}", "below the volume"), ("src=situations&team=ZZ", "No team"), ("src=season&season=20x6", "no data for that season")])
def test_bad_addresses_say_so(studio, query, said):
    text = studio.refused(query)
    assert said in text and "<" not in text


@pytest.mark.parametrize("junk", ["by=__class__", "by=player_name", "pos=ZZ", "min=nan", "min=-1e99", "min=1e999", "x=drop&y=table", "t=nope", "rows=999",
                                  "team=ZZ,<script>", "group=ZZ", "award=ZZ", "conf=ZZ", "role=ZZ", "who=ZZ"])
def test_unknown_choices_fall_back(studio, junk):
    plain = {s: studio.content(f"src={s}") for s in ("leaders", "awards", "projections", "defenders", "season")}
    for source, c in plain.items():
        got = studio.content(f"src={source}&{junk}")
        assert "nan" not in got.scope and "ZZ" not in repr(got) and "script" not in repr(got)
        if not junk.startswith("min") and source != "defenders":
            assert got == c


# --- the page -------------------------------------------------------------------------------------

def open_studio(run_app, query, **kw):  # noqa: F811
    at = run_app("views/studio.py", params=dict(parse_qsl(query)), **kw)
    assert not _errors(at), _errors(at)
    return at


def widget(at, kind, label):
    return next(w for w in at.get(kind) if w.label == label)


def test_starting_points_all_draw(run_app):  # noqa: F811
    at = open_studio(run_app, "")
    hrefs = [unescape(h) for h in re.findall(r'<li><a href="(studio\?[^"]+)"', _html(at))]
    assert len(hrefs) >= 14
    s = Studio(at)
    for h in hrefs:
        assert s.content(urlsplit(h).query).templates(), h


def test_opens_with_the_stat_and_links_back(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["leaders"])
    assert widget(at, "text_input", "Title").value == "Top QBs by EPA per dropback, 2026"
    assert 'href="explorer?season=2026&amp;pos=QB"' in _html(at)
    assert dict(at.query_params) == {k: [v] for k, v in parse_qsl(QUERIES["leaders"])}  # arriving adds no step for Back
    assert at.code[0].value.endswith("&t=leaderboard")  # the link to copy names the template all the same
    offered = widget(at, "button_group", "Template").options
    assert [o.content if hasattr(o, "content") else o for o in offered] == ["Leaderboard", "Big stat", "Scatter"]


def test_settings_go_into_the_link_and_come_back(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["leaders"])
    widget(at, "text_input", "Title").set_value("My <b>own</b> title")
    widget(at, "slider", "Rows").set_value(5)
    widget(at, "button_group", "Size").set_value("story")
    at.run()
    assert not _errors(at)
    held = {k: v[0] for k, v in at.query_params.items()}
    assert held == {"src": "leaders", "pos": "QB", "season": "2026", "by": "epa_per_dropback", "t": "leaderboard", "size": "story", "rows": "5",
                    "title": "My <b>own</b> title"}
    assert at.code[0].value.endswith("size=story&rows=5&title=My+%3Cb%3Eown%3C%2Fb%3E+title")
    assert "<b>own" not in _html(at)  # drawn as pixels, never put into the page as markup
    again = open_studio(run_app, "&".join(f"{k}={v}" for k, v in held.items()))
    assert widget(again, "text_input", "Title").value == "My <b>own</b> title" and widget(again, "slider", "Rows").value == 5
    widget(again, "button", "Reset title and subtitle").click().run()
    assert widget(again, "text_input", "Title").value == "Top QBs by EPA per dropback, 2026" and "title" not in again.query_params
    assert again.query_params["size"] == ["story"]


def test_another_address_resets_the_controls(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["leaders"])
    first = dict(at.query_params)

    def shows():
        address = Studio(at).spec("&".join(f"{k}={v[0]}" for k, v in at.query_params.items()))
        drawn = Studio(at).spec(urlsplit(at.code[0].value).query)
        assert replace(drawn, template="") == replace(address, template="") and address.template in ("", drawn.template)
        assert widget(at, "button_group", "Size").value == drawn.size and widget(at, "button_group", "Background").value == drawn.mode
        assert widget(at, "text_input", "Title").value == (drawn.title or "Top QBs by EPA per dropback, 2026")
        return drawn
    widget(at, "button_group", "Size").set_value("wide").run()
    widget(at, "text_input", "Title").set_value("Mine").run()
    assert (shows().size, shows().title) == ("wide", "Mine")

    def go_to(to):
        for k in list(at.query_params):
            del at.query_params[k]
        for k, v in to.items():
            at.query_params[k] = v
    changed = dict(at.query_params)
    go_to(first)
    at.run()
    assert (shows().size, shows().title) == ("square", "")
    go_to(changed)
    at.run()
    assert (shows().size, shows().title) == ("wide", "Mine")
    # and another graphic's address opens that graphic
    go_to(dict(parse_qsl(QUERIES["awards"])))
    at.run()
    assert widget(at, "text_input", "Title").value == "MVP race, 2026" and widget(at, "button_group", "Size").value == "square"


def test_a_new_template_brings_its_own_title_unless_edited(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["player"])
    widget(at, "button_group", "Template").set_value("trend").run()
    assert widget(at, "text_input", "Title").value == "Josh Allen's 2026, week by week" and at.query_params["t"] == ["trend"]
    widget(at, "text_input", "Title").set_value("Kept").run()
    widget(at, "button_group", "Template").set_value("card").run()
    assert widget(at, "text_input", "Title").value == "Kept" and at.query_params["title"] == ["Kept"]


HOSTILE = ["<script>alert(1)</script>", "999 yards", "a‮b\x00", "x" * 500, "](javascript:alert(1))"]


@pytest.mark.parametrize("title", HOSTILE)
def test_a_typed_title_changes_no_number(run_app, title):  # noqa: F811
    s = Studio(run_app("views/methods.py"))
    plain, edited = s.spec(QUERIES["leaders"]), replace(s.spec(QUERIES["leaders"]), title=title, subtitle=title)
    assert s.sources.build(plain, s.w) == s.sources.build(edited, s.w)
    at = open_studio(run_app, f"{QUERIES['leaders']}&title={title}&sub={title}")
    assert "<script" not in _html(at) and "javascript:" not in _html(at)


@pytest.mark.parametrize("query", ["src=<script>alert(1)</script>", "src=player&player=<img src=x>", "src=search&q=<b>smith</b>",
                                   f"src=player&player={ALLEN}&season=1950", "src=leaders&pos=<b>&size=huge&mode=x&accent=%&rows=²"])
def test_bad_links_on_the_page(run_app, query):  # noqa: F811
    at = open_studio(run_app, query)
    page = _html(at)
    assert "<script" not in page and "<img" not in page and "<b>smith" not in page
    assert "can't be drawn" in _words(at).lower() or widget(at, "text_input", "Title").value


def test_a_template_the_stat_cannot_fill_is_replaced(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["leaders"] + "&t=map")
    assert at.code[0].value.endswith("&t=leaderboard") and widget(at, "text_input", "Title").value.startswith("Top QBs")


def test_the_download_is_the_graphic(run_app):  # noqa: F811
    at = open_studio(run_app, QUERIES["leaders"] + "&size=wide")
    s = Studio(at)
    d = at.get("download_button")[0]
    assert d.label == "Download PNG"
    spec = replace(s.spec(QUERIES["leaders"]), template="leaderboard", size="wide")
    data = s.templates.png(s.sources.build(spec, s.w), spec)
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "PNG" and im.size == (1600, 900)
        im.load()


def test_from_the_published_snapshot(run_app, published):  # noqa: F811
    at = open_studio(run_app, QUERIES["compare"], snapshot_from=published)
    assert widget(at, "text_input", "Title").value == "Josh Allen 2025 vs Josh Allen 2026"
    s = Studio(at)
    for name, query in QUERIES.items():
        assert s.content(query).templates(), name


# --- the buttons that lead here -------------------------------------------------------------------

PAGES = [("home", {}), ("explorer", {}), ("qb", {}), ("awards", {}), ("projections", {}), ("teams", {}), ("teams", {"team": "KC"}),
         ("teams", {"team": "KC", "view": "situations"}), ("player", {"player": ALLEN}), ("player", {"player": ALLEN, "view": "situations"}),
         ("player", {"player": ALLEN, "view": "similar"}), ("player", {"player": WILLIAMS_LAC, "view": "usage"}), ("player", {"player": ONE_GAME}),
         ("compare", {"p": f"{ALLEN}:2025,{ALLEN}:2026"}), ("compare", {"p": f"{ALLEN}:2025,{ALLEN}:2026,QB1:2026"}), ("games", {"game": GAME}),
         ("search", {"q": "most passing yards 2026"}), ("search", {"q": "josh allen 2026"}), ("search", {"q": "best offense 2026"}),
         ("search", {"q": "josh allen third down 2026"}), ("search", {"q": "allen vs passer 1 2026"}),
         ("defenders", {}), ("defenders", {"player": RUSHER}), ("defenders", {"player": CORNER}), ("kickers", {}), ("kickers", {"player": KICKER}),
         ("punters", {}), ("punters", {"player": PUNTER}), ("returners", {}), ("returners", {"player": RETURNER}), ("returners", {"player": RETURNER, "group": "KR"}),
         ("season", {}), ("season", {"season": "2025"}), ("matchup", {"game": "2026_15_KC_BUF"}), ("finder", {"who": "DL", "level": "season"}), ("records", {}), ("draft", {}),
         ("draft", {"view": "teams", "from": "1985"}), ("defenders", {"group": "DB", "by": "tackles", "who": "everyone", "team": "KC"})]


@pytest.mark.parametrize("page,params", PAGES)
def test_buttons_draw_what_their_page_shows(run_app, page, params):  # noqa: F811
    at = run_app(f"views/{page}.py", params=params)
    assert not _errors(at), _errors(at)
    links = [unescape(h) for h in re.findall(r'class="gw-make" href="(studio\?[^"]+)"', _html(at))]
    if page != "draft":  # its classes are new here
        assert links, "no Make graphic button"
    s, words = Studio(at), _words(at)
    for href in dict.fromkeys(links):
        built = s.make(urlsplit(href).query)
        c, asked = built.content, s.spec(urlsplit(href).query)
        shown = s.sources.first_template(asked, built)
        assert not asked.template or shown == asked.template, href
        if shown == "leaderboard" and page in ("home", "explorer", "awards", "projections", "teams", "compare"):
            # the best of the graphic is on the page, printed the same way. Home's team board has codes, not names
            code = asked.source == "teams" and page == "home"
            assert code or c.rows[0].name in words, (href, c.rows[0])
            assert c.rows[0].text.lstrip("+") in words, (href, c.rows[0])
        if shown == "leaderboard" and page in ("season", "defenders", "kickers", "punters", "returners", "records", "draft") and "player" not in params:
            same_rows(page, c, _html(at), href)
        if shown == "card":
            assert all(f.text in words for f in c.card.figures[:1]), href


def same_rows(page, c, html, href):
    """Every row of the page's table is a row of the graphic, and no row between them is missing."""
    tables = []
    for t in re.findall(r"<table.*?</table>", html, re.S):
        t = re.sub(r'<span class="(?:p|gw-tip)".*?</span>', "", t, flags=re.S)
        tables.append([" ".join(unescape(re.sub(r"<[^>]+>", " ", r)).split()) for r in re.findall(r"<tr.*?</tr>", t.partition("<tbody>")[2], re.S)])

    def finds(row, line):
        return row.name in line and row.text.lstrip("+") in [w.lstrip("+") for w in line.split()]
    best = max(tables, key=lambda t: sum(any(finds(r, x) for r in c.rows) for x in t))
    # a record's holders are printed above its table, and the standings have a line for each division
    lines = [x for x in best if any(ch.isdigit() for ch in x)][:len(c.rows)]
    assert lines, href
    for x in lines:
        assert any(finds(r, x) for r in c.rows), (href, x)
    if page not in ("season", "records"):  # those two show a different part of the list, or another order
        assert [next(i for i, r in enumerate(c.rows) if finds(r, x)) for x in lines] == list(range(len(lines))), href


def test_a_filtered_leaderboard_stays_filtered(studio):
    everyone, mine = (studio.content(f"src=defenders&season=2026&group=DB&by=tackles{f}") for f in ("&who=everyone", "&who=everyone&team=KC"))
    assert {r.name for r in mine.rows} == {"Lee Corner"} < {r.name for r in everyone.rows}
    assert "no minimum" in mine.scope and "Chiefs" in mine.scope


def test_no_button_where_there_is_nothing_to_draw(run_app):  # noqa: F811
    for q in ("mike williams 2026", "asdf qwer"):
        assert 'class="gw-make"' not in _html(run_app("views/search.py", params={"q": q}))


# --- the defensive award races ----------------------------------------------------------------------------------------

def test_a_defensive_race_draws_its_own_race_with_paced_stats(studio, monkeypatch):
    races = pd.DataFrame([{**SNAP, "AWARD": aw, "PLAYER_ID": f"{aw}{i}", "PLAYER_NAME": f"{aw} {i}", "POSITION": "DE", "POSITION_GROUP": "DL",
                           "TEAM": "BUF", "PROB": [0.7, 0.3][i], "WIN_PCT": 0.5, "SACKS": 14.0 - i, "TACKLES": 61.0, "INTERCEPTIONS": 1.2}
                          for aw in ("DPOY", "DROY") for i in range(2)])
    tests = pd.DataFrame([{**SNAP, "AWARD": aw, "SEASONS": 12, "TOP1_MODEL": 2, "TOP1_SACKS": s} for aw, s in (("DPOY", 5), ("DROY", 2))])
    snaps = {"AWARD_PROBABILITIES": pd.concat([RAW["AWARD_PROBABILITIES"], races]), "AWARD_BACKTEST": tests}
    monkeypatch.setattr(studio.w, "latest_snapshot", snaps.get)
    c = studio.content("src=awards&award=DPOY")
    assert c.title == "Defensive Player of the Year race, 2026" and [(r.name, r.text) for r in c.rows] == [("DPOY 0", "70.0%"), ("DPOY 1", "30.0%")]
    assert "Ranking by sacks picked more past winners than this model: 5 of 12 against 2." in c.notes
    assert "Pace is the total so far" in c.notes[0] and "rojected" not in repr(c) and "Proj." not in repr(c)
    assert dict(c.rows[0].extra) == {"Pace sacks": "14.0", "Pace tackles": "61", "Pace INT": "1.2", "Team win %": "50%"}
    rookie = studio.content("src=awards&award=DROY")  # not beaten by sacks, so it doesn't say so
    assert rookie.title.startswith("Defensive Rookie") and not any("picked more" in n for n in rookie.notes)


@pytest.mark.parametrize("award", ["DPOY", "DROY"])
def test_a_defensive_race_the_data_lacks_is_refused_not_swapped(studio, award):
    said = studio.refused(f"src=awards&award={award}")
    assert "isn't in the data loaded here yet" in said and "Defensive" in said
