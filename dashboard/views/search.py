"""Search: plain questions answered from the loaded tables, with the interpretation shown.

The question travels in the URL (?q=...), so an answer can be shared. Parsing and
answering live in search.py; nothing here builds SQL.
"""

import re
from html import escape
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

import components as ui
import search
import teamstats
import theme
import warehouse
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


# the name lookups cover 28 seasons of players: built once per data version, not per question
@st.cache_resource(ttl=warehouse.TTL, max_entries=2, show_spinner=False)
def context(version: str) -> search.Context:
    return search.Context(season_table(), teams(), teamstats.team_seasons(games), teamstats.current_week(games),
                          # large or rarely needed: search.py calls one only when a question needs it
                          search.Loaders(splits=warehouse.splits, passing_zones=warehouse.passing_zones,
                                         receiver_usage=warehouse.receiver_usage,
                                         similar_seasons=warehouse.similar_seasons, games=warehouse.games))


ctx = context(warehouse.data_version())

q = st.text_input("Question", value=st.query_params.get("q", ""), max_chars=search.MAX_LEN,
                  placeholder="e.g. most passing yards 2024 · Lamar Jackson EPA by season · best offense 2023",
                  key="search_q")
st.query_params["q"] = q


def example_links(items: list[str]) -> str:
    # an older snapshot may not reach back to an example's season
    items = [e for e in items if not (y := re.search(r"\b(?:19|20)\d\d\b", e)) or int(y[0]) >= ctx.first_season]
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
    def ask_again(pid):
        q2 = a.followups.get(pid)
        return f' · <a href="search?q={quote(q2)}" target="_self">ask “{escape(q2)}”</a>' if q2 else ""
    links = "".join(f'<li><a href="{ui.link("player", player=pid)}" target="_self">{escape(label)}</a>{ask_again(pid)}</li>'
                    for pid, label in a.options)
    st.markdown(f'<ul class="gw-options">{links}</ul>', unsafe_allow_html=True)
    st.caption("Pick a name to open that player, or ask again with the full name.")
    st.stop()

if a.kind == "unsupported":
    st.markdown(f'<div class="gw-legend">Try: {example_links(a.suggestions)}</div>', unsafe_allow_html=True)
    st.stop()

season = a.links.get("season")
if a.table is not None and not a.table.empty:
    TEXT_COLUMNS = {"player_name", "teams", "name", "stat", "role_label", "matchup", "result"}
    cols = [Col(k, lab, f, left=(i == 0 or k in TEXT_COLUMNS)) for i, (k, lab, f) in enumerate(a.columns)]
    t = a.table
    links = None
    if a.kind == "leaders":
        links = pd.Series({pid: ui.link("player", player=pid, season=season) for pid in t.index})
    elif a.kind == "team_rank":
        links = pd.Series({code: ui.link("teams", team=code, season=season) for code in t.index})
    elif a.kind == "player_seasons":
        links = pd.Series({y: ui.link("player", player=a.links["player"], season=y) for y in t.index})
    elif a.kind == "similar":
        links = pd.Series({k: ui.link("player", player=r["player_id"], season=r["season"]) for k, r in t.iterrows()})
    elif a.kind == "games":
        links = pd.Series({gid: ui.link("games", game=gid) for gid in t.index})

    if a.chart:
        x, y = a.chart["x"], a.chart["y"]
        fmt = a.chart.get("format", "")
        if a.chart["kind"] == "bar":
            order = t[y].tolist()
            chart = alt.Chart(t).mark_bar(color=theme.ACCENT, height={"band": 0.6}).encode(
                x=alt.X(f"{x}:Q", title=a.chart["title"].capitalize(), **({"axis": alt.Axis(format=fmt)} if fmt else {})),
                y=alt.Y(f"{y}:N", sort=order, title=None, axis=alt.Axis(labelLimit=220)),
                tooltip=[alt.Tooltip(f"{y}:N", title="Player"), alt.Tooltip(f"{x}:Q", title=a.chart["title"], format=fmt)])
            st.altair_chart(chart.properties(height=28 * len(t) + 30), theme=None, width="stretch")
        else:
            chart = alt.Chart(t).mark_bar(color=theme.ACCENT, width={"band": 0.6}).encode(
                x=alt.X(f"{x}:O", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y(f"{y}:Q", title=a.chart["title"].capitalize(), **({"axis": alt.Axis(format=fmt)} if fmt else {})),
                tooltip=[alt.Tooltip(f"{x}:O", title="Season"), alt.Tooltip(f"{y}:Q", title=a.chart["title"], format=fmt)])
            st.altair_chart(chart.properties(height=240), theme=None, width="stretch")

    ui.table(t, cols, links=links, rank=a.kind in ("leaders", "team_rank", "similar"),
             highlight=t["asked"] if "asked" in t else None)


def page_link(href: str, text: str) -> str:
    return f'<a href="{escape(href)}" target="_self">{escape(text)}</a>'


more = []
if a.links.get("player"):
    more.append(page_link(ui.link("player", player=a.links["player"], season=season), "Open the player page"))
if a.kind == "compare" and a.links.get("pos"):
    p = ",".join(f"{pid}:{season}" for pid in a.links["players"])
    more.append(page_link(ui.link("compare", pos=a.links["pos"], p=p), "Open in Compare"))
if a.kind == "similar" and a.links.get("closest"):
    p = f'{a.links["player"]}:{season},{a.links["closest"]}'
    more.append(page_link(ui.link("compare", pos=a.links["pos"], p=p), "Compare with the closest season"))
if a.links.get("team"):
    more.append(page_link(ui.link("teams", team=a.links["team"], season=season), "Open the team page"))
if a.links.get("game"):
    more.append(page_link(ui.link("games", game=a.links["game"]), "Open the game page"))
if a.kind == "games":
    info = teams()
    more += [page_link(ui.link("teams", team=c, season=season), f"{info.at[c, 'team_nick']} {season}")
             for c in a.links.get("teams", [])]
if a.kind == "team_rank":
    more.append(page_link(ui.link("teams", season=season), "Open the Teams page"))
if a.kind == "leaders":
    more.append(page_link("explorer", "Open the Explorer"))
if more:
    st.markdown(f'<div class="gw-legend">{" · ".join(more)}</div>', unsafe_allow_html=True)
