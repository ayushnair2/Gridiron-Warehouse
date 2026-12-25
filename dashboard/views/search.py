"""Search: plain questions answered from the loaded tables, with the interpretation shown.

The answer sentence is the page's focal point: how the question was read sits just above
it, the numbers and links to the matching page below. The question travels in the URL
(?q=...), so an answer can be shared. Parsing and answering live in search.py; nothing
here builds SQL.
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

# what can be asked, by kind: (title, what it gives, examples). An answer offers its own kind again
EXAMPLES = {
    "leaders": ("Leaders", "who had the most, or the fewest",
                ["most passing yards 2024", "top 5 rushing tds 2002", "best quarterback 2024"]),
    "player": ("One player", "a season, or a whole career",
               ["Peyton Manning 2004", "Lamar Jackson EPA by season", "Saquon Barkley 2024"]),
    "compare": ("Compare", "two players, side by side",
                ["Allen vs Mahomes 2025", "Marshall Faulk vs Priest Holmes 2002"]),
    "teams": ("Teams", "offence, defence or both",
              ["best offense 2001", "worst defense 2024", "Eagles 2024"]),
    "throws": ("Throws", "by depth and direction, since 2006",
               ["Mahomes deep passing 2023", "Josh Allen passes over the middle 2024"]),
    "situations": ("Situations", "down, distance, red zone, quarter, score",
                   ["Josh Allen third down 2024", "Eagles defense red zone 2024", "Saquon Barkley when trailing 2024"]),
    "usage": ("Receiver usage", "who the passes went to",
              ["top target share 2024", "Ja'Marr Chase target share 2024"]),
    "similar": ("Similar seasons", "whose year looked like this one",
                ["seasons like Randy Moss 2003", "seasons like Peyton Manning 2004"]),
    "award": ("Awards", "who the model favours this season",
              ["who will win MVP", "offensive rookie of the year"]),
    "games": ("Games", "results, playoffs included",
              ["Bills vs Chiefs 2021", "Chiefs Eagles 2022", "super bowl 2016"]),
}
KIND = {"player_season": "player", "player_seasons": "player", "team_rank": "teams", "team_season": "teams",
        "passing_map": "throws", "split": "situations"}

top = st.container()  # shorter once a question is asked, so the answer sits higher
games = team_games()
seasons = season_table()
if games.empty or seasons.empty:
    ui.page("Search", "Ask about a player, a team, a season or a game in plain words.")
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

with ui.controls():
    q = st.text_input("Question", value=st.query_params.get("q", ""), max_chars=search.MAX_LEN,
                      placeholder="type a question and press Enter", icon=":material/chevron_right:", key="search_q")
if q != st.query_params.get("q", ""):  # rewriting the same question would add a step to the back button
    st.query_params["q"] = q
with top:
    if q.strip():
        ui.page("Search", "Ask about a player, a team, a season or a game in plain words.")
    else:
        ui.page("Search", "Ask about a player, a team, a season or a game in plain words. Each answer says how the "
                "question was read, so you can check it understood you.",
                "Regular season unless you ask about games · fixed rules, not a chatbot: if it can't read a question, "
                "it says so")


def anchor(href: str, text: str) -> str:
    return f'<a href="{escape(href)}" target="_self">{escape(text)}</a>'


def ask(question: str, text: str | None = None) -> str:
    return anchor(f"search?q={quote(question)}", text or question)


def listing(items: list[str]) -> None:
    st.markdown(f'<ul class="gw-options">{"".join(f"<li>{i}</li>" for i in items)}</ul>', unsafe_allow_html=True)


def loaded(examples: list[str]) -> list[str]:
    # an older snapshot may not reach back to an example's season
    return [e for e in examples if not (y := re.search(r"\b(?:19|20)\d\d\b", e)) or int(y[0]) >= ctx.first_season]


def show_examples() -> None:
    """Every kind of question, three to a row, each example a link that asks it."""
    groups = [(title, what, found) for title, what, examples in EXAMPLES.values() if (found := loaded(examples))]
    for i in range(0, len(groups), 3):
        for box, (title, what, examples) in zip(st.columns(3), groups[i:i + 3]):
            with box:
                ui.section(title, what)
                listing([ask(e) for e in examples])


if not q.strip():
    show_examples()
    ui.note("Pick an example to see its answer, or change the name, stat or season in it. A last name is enough when "
            "only one player fits; otherwise you get a list to choose from.")
    st.stop()

a = search.parse(q, ctx)

# how the question was read, always shown, then the answer
if a.interpretation:
    read = "Read as: " + " · ".join(escape(x) for x in a.interpretation)
else:
    read = "Not a question this page can answer"
st.markdown(f'<div class="gw-kicker">{read}</div><div class="gw-answer">{escape(a.headline)}</div>', unsafe_allow_html=True)

if a.kind in ("ambiguous", "unknown_name"):
    # a question about something needs that question asked again; a bare name wants the player
    def same(x, y):
        return search.normalize(x.replace("-", " ")) == search.normalize(y.replace("-", " "))
    again = {pid: a.followups[pid] for pid, label in a.options
             if pid in a.followups and not same(a.followups[pid], label.split(" · ")[0])}

    def option(pid, label):
        page = ui.link("player", player=pid)
        if pid not in again:
            return anchor(page, label)
        return f'{ask(again[pid], label)} <span class="gw-dim">· or {anchor(page, "player page")}</span>'
    ui.section("Pick one", "position, team and season")
    listing([option(pid, label) for pid, label in a.options])
    ui.note("A name asks your question again for that player." if again
            else "A name opens that player's page. Or ask again with the full name.")
    st.stop()

if a.kind == "unsupported":
    show_examples()
    st.stop()

season = a.links.get("season")


def page_links() -> list[str]:
    """The full pages behind this answer."""
    out = []
    if a.links.get("player"):
        out.append(anchor(ui.link("player", player=a.links["player"], season=season), "Open the player page"))
    if a.kind == "compare" and a.links.get("pos"):
        p = ",".join(f"{pid}:{season}" for pid in a.links["players"])
        out.append(anchor(ui.link("compare", pos=a.links["pos"], p=p), "Open in Compare"))
    if a.kind == "similar" and a.links.get("closest"):
        p = f'{a.links["player"]}:{season},{a.links["closest"]}'
        out.append(anchor(ui.link("compare", pos=a.links["pos"], p=p), "Compare with the closest season"))
    if a.links.get("team"):
        out.append(anchor(ui.link("teams", team=a.links["team"], season=season), "Open the team page"))
    if a.links.get("game"):
        out.append(anchor(ui.link("games", game=a.links["game"]), "Open the game page"))
    if a.kind == "games":
        info = teams()
        out += [anchor(ui.link("teams", team=c, season=season), f"{info.at[c, 'team_nick']} {season}")
                for c in a.links.get("teams", [])]
    if a.kind == "team_rank":
        out.append(anchor(ui.link("teams", season=season), "Open the Teams page"))
    if a.links.get("award"):
        out.append(anchor(ui.link("awards", award=a.links["award"]), "Open Award Races"))
    if a.kind == "leaders":
        out.append(anchor("explorer", "Open the Explorer"))
    return out


def where_next(beside: bool = False) -> None:
    """The matching pages, then more of the same kind: stacked in a side pane, or side by side."""
    pages_box, asks_box = [st.container()] * 2 if beside else st.columns(2)
    if pages := page_links():
        with pages_box:
            ui.section("See more")
            listing(pages)
    group = "usage" if a.kind == "leaders" and "games_with_target" in (a.table if a.table is not None else ()) \
        else KIND.get(a.kind, a.kind)
    if more := [e for e in loaded(EXAMPLES[group][2]) if search.normalize(e) != search.normalize(q)]:
        with asks_box:
            ui.section("Ask another")
            listing([ask(e) for e in more])


t = a.table
if t is None or t.empty:
    where_next()
    st.stop()

if a.kind in ("player_season", "team_season"):
    ui.stat_tiles([(r["stat"], r["value"], "") for _, r in t.iterrows()])
    where_next()
    st.stop()

# --- the numbers behind the sentence ----------------------------------------------------
TEXT_COLUMNS = {"player_name", "teams_then", "name", "stat", "role_label", "matchup", "result", "date"}
DIM = {"teams_then", "games", "games_with_target", "date"}
TERMS = {"distance": "gap", "depth_of_target": "depth", "lg_epa_att": "epa", "epa_att": "epa",
         "rec_epa_per_target": "epa", "rush_epa_per_carry": "epa", "off_epa_play": "epa_play",
         "def_epa_play": "epa_defence"}
PHONE = {"passing_map": {"attempts", "epa_att", "lg_epa_att"}, "similar": {"season", "distance"},
         "games": {"matchup", "score"}, "team_rank": {"off_epa_play", "def_epa_play", "net_epa_play"}}
asked = a.chart["x" if a.chart["kind"] == "bar" else "y"] if a.chart else None
title = a.chart["title"][0].upper() + a.chart["title"][1:] if a.chart else ""
phone = PHONE.get(a.kind, {asked, "teams_then"} if asked else set())
# the team board's short labels, as on Home, so all three fit a phone
SHORT = {"off_epa_play": ("Off", "+.3f"), "def_epa_play": ("Def", "+.3f")} if a.kind == "team_rank" else {}
columns = [(k, *SHORT.get(k, (title if k == asked else label, fmt))) for k, label, fmt in a.columns]
cols = [Col(k, label, fmt, left=i == 0 or k in TEXT_COLUMNS, term=TERMS.get(k),
            kind="sign" if k == "net_epa_play" else "dim" if k in DIM and i else "", phone=bool(phone) and (i == 0 or k in phone))
        for i, (k, label, fmt) in enumerate(columns)]
if a.kind == "leaders":  # the ranking drawn in the row it belongs to
    cols.append(Col(asked, "", kind="div" if t[asked].min() < 0 else "bar", phone=True))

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
SECTIONS = {"leaders": ("Leaders", "names open the player"), "team_rank": ("Teams", "names open the team"),
            "player_seasons": ("Every season", "a year opens that season"), "compare": ("Side by side", ""),
            "passing_map": ("By zone", "beside the league's figures for the same throws"),
            "split": ("By situation", "the row you asked about is highlighted"),
            "similar": ("Closest seasons", "distance: lower is more alike"),
            "games": ("Games", "open one for its win probability chart")}


def numbers() -> None:
    ui.section(*SECTIONS.get(a.kind, (title or "Numbers", "")))
    ui.table(t, cols, links=links, rank=a.kind in ("leaders", "team_rank", "similar"),
             highlight=t["asked"] if "asked" in t else None)
    if a.kind == "compare":
        flipped = " Lower is better for [[INT %]] and [[Sack %]]." if a.links["pos"] == "QB" else ""
        ui.note("[[EPA]] counts the points each play added. Higher is better." + flipped)
    elif a.kind == "team_rank":
        ui.note("All three are [[EPA per play]]. Def is what opponents gained, so lower is better. Net = off minus def.")
    elif a.kind in ("split", "passing_map"):
        ui.note("[[EPA per play]] is what each play added to the points a team could expect. Above zero is good for the "
                "offence, below zero for the defence.")


def season_bars() -> None:
    fmt = {"axis": alt.Axis(format=a.chart["format"])} if a.chart.get("format") else {}
    base = alt.Chart(t).encode(x=alt.X(f"{a.chart['x']}:O", title=None, axis=alt.Axis(labelAngle=0, labelOverlap="greedy")))
    bars = base.mark_bar(color=theme.ACCENT, width={"band": 0.6}).encode(
        y=alt.Y(f"{asked}:Q", title=title, **fmt),
        tooltip=[alt.Tooltip(f"{a.chart['x']}:O", title="Season"),
                 alt.Tooltip(f"{asked}:Q", title=title, format=a.chart.get("format") or next(f for k, _, f in a.columns if k == asked))])
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=theme.AXIS).encode(y="y:Q")
    ui.section(title, "season by season")
    # as tall as the table beside it
    st.altair_chart((bars + zero).properties(height=min(max(25 * len(t), 220), 420)), theme=None, width="stretch")


if a.kind == "player_seasons" and a.chart:
    left, right = st.columns([56, 44])
    with left:
        season_bars()
    with right:
        numbers()
    where_next()
elif len(t) <= 16:
    left, right = st.columns([70, 30])
    with left:
        numbers()
    with right:
        where_next(beside=True)
else:
    numbers()
    where_next()
