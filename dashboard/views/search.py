"""Search: plain questions answered from the loaded tables, with the interpretation shown.

The question travels in the URL (?q=...), so an answer can be shared. Parsing and
answering live in search.py; nothing here builds SQL.
"""

from html import escape
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

import components as ui
import search
import teamstats
import theme
from components import Col
from warehouse import season_table, team_games, teams

st.title("Search")
st.markdown('<div class="gw-kicker">Ask about players, teams and seasons · regular season · '
            'rule-based, so the interpretation is always shown</div>', unsafe_allow_html=True)

games = team_games()
seasons = season_table()
if games.empty or seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
ctx = search.Context(seasons, teams(), teamstats.team_seasons(games), teamstats.current_week(games))

q = st.text_input("Question", value=st.query_params.get("q", ""), max_chars=search.MAX_LEN,
                  placeholder="e.g. most passing yards 2024 · Lamar Jackson EPA by season · best offense 2023",
                  key="search_q")
st.query_params["q"] = q


def example_links(items: list[str]) -> str:
    return " · ".join(f'<a href="search?q={quote(e)}" target="_self">{escape(e)}</a>' for e in items)


if not q.strip():
    st.markdown(f'<div class="gw-legend">Try: {example_links(search.EXAMPLES)}</div>', unsafe_allow_html=True)
    st.stop()

a = search.parse(q, ctx)

# what the question was read as, always shown first
read = " · ".join(escape(x) for x in a.interpretation) or "nothing I can answer"
st.markdown(f'<div class="gw-kicker">Interpreted as: <b>{read}</b></div>', unsafe_allow_html=True)
st.markdown(f'<div class="gw-answer">{escape(a.headline)}</div>', unsafe_allow_html=True)

if a.kind in ("ambiguous", "unknown_name"):
    links = "".join(f'<li><a href="{ui.link("player", player=pid)}" target="_self">{escape(label)}</a></li>'
                    for pid, label in a.options)
    st.markdown(f'<ul class="gw-options">{links}</ul>', unsafe_allow_html=True)
    st.caption("Pick one to open that player, or ask again with the full name.")
    st.stop()

if a.kind == "unsupported":
    st.markdown(f'<div class="gw-legend">Try: {example_links(a.suggestions)}</div>', unsafe_allow_html=True)
    st.stop()

if a.table is None or a.table.empty:
    st.stop()

TEXT_COLUMNS = {"player_name", "teams", "name", "stat"}
cols = [Col(k, lab, f, left=(i == 0 or k in TEXT_COLUMNS)) for i, (k, lab, f) in enumerate(a.columns)]
season = a.links.get("season")
t = a.table
links = None
if a.kind == "leaders":
    links = pd.Series({pid: ui.link("player", player=pid, season=season) for pid in t.index})
elif a.kind == "team_rank":
    links = pd.Series({code: ui.link("teams", team=code, season=season) for code in t.index})
elif a.kind == "player_seasons":
    links = pd.Series({y: ui.link("player", player=a.links["player"], season=y) for y in t.index})

if a.chart:
    x, y = a.chart["x"], a.chart["y"]
    if a.chart["kind"] == "bar":
        order = t[y].tolist()
        chart = alt.Chart(t).mark_bar(color=theme.ACCENT, height={"band": 0.6}).encode(
            x=alt.X(f"{x}:Q", title=a.chart["title"].capitalize()),
            y=alt.Y(f"{y}:N", sort=order, title=None, axis=alt.Axis(labelLimit=220)),
            tooltip=[alt.Tooltip(f"{y}:N", title="Player"), alt.Tooltip(f"{x}:Q", title=a.chart["title"])])
        st.altair_chart(chart.properties(height=28 * len(t) + 30), theme=None, width="stretch")
    else:
        chart = alt.Chart(t).mark_bar(color=theme.ACCENT, width={"band": 0.6}).encode(
            x=alt.X(f"{x}:O", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(f"{y}:Q", title=a.chart["title"].capitalize()),
            tooltip=[alt.Tooltip(f"{x}:O", title="Season"), alt.Tooltip(f"{y}:Q", title=a.chart["title"])])
        st.altair_chart(chart.properties(height=240), theme=None, width="stretch")

ui.table(t, cols, links=links, rank=a.kind in ("leaders", "team_rank"))

more = []
if a.kind in ("player_season", "player_seasons"):
    more.append(f'<a href="{ui.link("player", player=a.links["player"], season=season)}" target="_self">Open the player page</a>')
if a.kind == "compare" and a.links.get("pos"):
    p = ",".join(f"{pid}:{season}" for pid in a.links["players"])
    more.append(f'<a href="{ui.link("compare", pos=a.links["pos"], p=p)}" target="_self">Open in Compare</a>')
if a.kind == "team_season":
    more.append(f'<a href="{ui.link("teams", team=a.links["team"], season=season)}" target="_self">Open the team page</a>')
if more:
    st.markdown(f'<div class="gw-legend">{" · ".join(more)}</div>', unsafe_allow_html=True)
