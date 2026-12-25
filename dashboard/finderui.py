"""What the Stat Finder and Records share: cached answers, the words for them, and their rows."""

import math
from dataclasses import dataclass, replace
from html import escape
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

import components as ui
import finder
import gamepage as gp
import warehouse
from components import Col

PLAYER_PAGES = {"offence": "player", "defence": "defenders", "kicking": "kickers"}
# code -> the season it began, and the club its earlier rows belong to
MOVED = {"LA": (2016, "the St. Louis Rams"), "LAC": (2017, "the San Diego Chargers"), "LV": (2020, "the Oakland Raiders")}


@dataclass
class Answer:
    rows: pd.DataFrame  # the first MAX_ROWS, with `tied`: how many share the rank
    result: finder.Result


@st.cache_resource(ttl=warehouse.TTL, max_entries=256, show_spinner=False)
def _answer(key: str, version: str, _q: finder.Query) -> Answer:
    r = finder.run(_q, warehouse.all_games(_q.subject.table))
    tied = r.rows["rank"].map(r.rows["rank"].value_counts())
    # a copy, so the cache keeps these rows and not the table they were cut from
    r.rows = r.rows.assign(tied=tied).head(finder.MAX_ROWS).copy()
    return Answer(r.rows, r)


def answer(q: finder.Query) -> Answer:
    return _answer(urlencode(q.params()), warehouse.data_version(), q)


def suggest(q: finder.Query, key: str) -> tuple[str, float]:
    """A round number that about one in ten of the current matches reaches, so a new filter
    narrows the question and never empties it."""
    return _suggest(urlencode(q.params()), key, warehouse.data_version(), q)


@st.cache_resource(ttl=warehouse.TTL, max_entries=256, show_spinner=False)
def _suggest(url: str, key: str, version: str, _q: finder.Query) -> tuple[str, float]:
    s = _q.subject.stats[key]
    op = "lte" if s.better < 0 else "gte"
    values = finder.run(replace(_q, sort=key), warehouse.all_games(_q.subject.table)).rows[key].astype("float64")
    if values.empty:
        return op, 1.0
    v = float(values.quantile(0.1 if op == "lte" else 0.9, interpolation="lower"))
    places = finder._places(s.fmt)
    step = 0.1 ** min(places, 2) if s.is_rate else 1 if abs(v) < 10 else 10 ** (math.floor(math.log10(abs(v))) - 1)
    v = round((math.ceil if op == "lte" else math.floor)(round(v / step, 6)) * step, 3)
    return op, 1.0 if op == "gte" and v <= 0 and not s.is_rate else v


# --- words -----------------------------------------------------------------------------------

def noun(q: finder.Query, n: int) -> str:
    """ "QB game", "defensive linemen": what one row is."""
    if q.level != "career":
        return f"{q.subject.one} {q.level}{'' if n == 1 else 's'}"
    many = q.subject.label.removeprefix("All ")
    return q.subject.one if n == 1 else many[0].lower() + many[1:]


def question(q: finder.Query, total: int) -> str:
    """The question as the answer's headline: "763 QB games with 300+ pass yards and 3+ pass TDs"."""
    text = finder.title(q)
    if not q.filters:
        return text
    return f"{f'{total:,}' if total else 'No'} {noun(q, total)} with {text.partition(' with ')[2]}"


def moved_note(rows: pd.DataFrame) -> str:
    """Shown when a row's team code belongs to a franchise that played elsewhere at the time."""
    if rows.empty:
        return ""
    year = rows["season"] if "season" in rows else rows["first_season"]
    codes = rows["team"].astype(str).str.split("/")
    old = [f"{code} is also {was}" for code, (began, was) in MOVED.items()
           if (codes.map(lambda t, code=code: code in t) & (year < began)).any()]
    return f"Teams go by today's codes: {', '.join(old)}." if old else ""


# --- rows ------------------------------------------------------------------------------------

def decorate(q: finder.Query, rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with the text and addresses a table needs: when, against, who_url, game_url, place."""
    d = rows.reset_index(drop=True)
    d["place"] = [f"={r}" if t > 1 else str(r) for r, t in zip(d["rank"], d["tied"])]
    d["team"] = d["team"].astype(str)
    if q.level == "career":
        d["when"] = [finder.years(a, b) for a, b in zip(d["first_season"], d["last_season"])]
        season = d["last_season"]
    else:
        season = d["season"]
        d["when"] = season.astype(str)
    if q.level == "game":
        types = {}
        if (d["season_type"] == "POST").any() and not (g := warehouse.games()).empty:
            g = g[g["game_id"].isin(d["game_id"].astype(str))]
            types = dict(zip(g["game_id"], g["game_type"]))
        d["when"] = [f"{y} {gp.short_round(w, types.get(i, 'REG'))}" for y, w, i in zip(season, d["week"], d["game_id"])]
        d["against"] = [f"{'@' if v == '@' else 'v'} {o}" for v, o in zip(d["venue"], d["opponent"])]
        d["game_url"] = [ui.link("games", game=i) for i in d["game_id"]]
    page = PLAYER_PAGES[q.subject.table]
    d["who_url"] = [ui.link(page, player=p, season=s) for p, s in zip(d["player_id"], season)]
    return d


def table(q: finder.Query, a: Answer, limit: int, teams: pd.DataFrame) -> None:
    """The ranked rows: the sorted stat beside the name, then when and where, then the rest."""
    d = decorate(q, a.rows.head(limit))
    stats = a.result.stats
    cols = [Col("player_name", "Player", left=True, phone=True), Col(stats[0].key, stats[0].label, stats[0].fmt, phone=True),
            Col("team", "Team", left=True, kind="dim"),
            Col("when", {"game": "Game", "season": "Season", "career": "Seasons"}[q.level], left=True, phone=True)]
    if q.level == "game":
        cols.append(Col("against", "Opponent", left=True, href="game_url"))
    else:
        cols.append(Col("games", "Games", ",.0f", kind="dim"))
    cols += [Col(s.key, s.label, s.fmt) for s in stats[1:]]
    ui.table(d, cols, rank=d["place"], links=d["who_url"], bold=pd.DataFrame({stats[0].key: True}, index=d.index),
             # several teams have no one colour
             swatches=None if q.level == "career" else d["team"].map(lambda t: ui.team_swatch(t.split("/")[0], teams)),
             phone_rows=15)


def holder_html(q: finder.Query, d: pd.DataFrame, value: str, shared: str) -> str:
    """A record's figure with everyone who holds it, each linked to their page and the game.
    With too many to name, `d` is empty and `shared` says how many."""
    def line(r):
        who = f'<a href="{escape(r["who_url"])}" target="_self">{escape(r["player_name"])}</a>'
        when = escape(r["when"])
        if q.level == "game":
            when = f'<a href="{escape(r["game_url"])}" target="_self">{when} {escape(r["against"])}</a>'
        return f'{who} <span class="gw-dim">{escape(r["team"])} · {when}</span>'
    return (f'<div class="gw-hero gw-bleed"><div><strong>{escape(value)}</strong>'
            f'<em>{"<br>".join(line(r) for _, r in d.iterrows()) or escape(shared)}</em></div></div>')
