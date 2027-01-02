"""Search: plain questions answered from the loaded tables, with the interpretation shown.

The answer sentence is the page's focal point: how the question was read sits just above
it, the numbers and links to the matching page below. The question travels in the URL
(?q=...), so an answer can be shared. Parsing and answering live in search.py; nothing
here builds SQL. With a Gemini key set, ai.py gets a try at what the rules couldn't read.
"""

import os
import re
from dataclasses import replace
from html import escape
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

import ai
import awardnotes
import components as ui
import defence
import finder
import finderui as fu
import search
import theme
import warehouse
from components import Col
from studio.sources import drawable, search_context
from warehouse import season_table, team_games, teams

# what can be asked, by kind: (title, what it gives, examples). An answer offers its own kind again
EXAMPLES = {
    "leaders": ("Leaders", "who had the most, or the fewest, in a season",
                ["most passing yards 2024", "top 5 rushing tds 2002", "best quarterback 2024"]),
    "finder": ("Any span of games", "single games, seasons and careers since 1999",
               ["QB games with 300+ yards and 3+ TDs since 2010", "most rushing yards since 2015", "20 sack seasons"]),
    "player": ("One player", "a season, or season by season",
               ["Peyton Manning 2004", "Lamar Jackson EPA by season", "stats where Josh Allen is top 10 since 2023"]),
    "defence": ("Defence and special teams", "leaders, or one player",
                ["most sacks 2021", "best kicker 2024", "best punter 2022", "Ed Reed interceptions", "most punt return yards 2007"]),
    "season": ("Seasons and awards", "champions, records, winners",
               ["2019 season", "DPOY 2023", "who will win MVP"]),
    "draft": ("Drafts", "how the picks turned out, since 1980",
              ["best draft picks 2017", "Chiefs draft"]),
    "compare": ("Compare", "two players, side by side",
                ["Allen vs Mahomes 2025", "Marshall Faulk vs Priest Holmes 2002"]),
    "teams": ("Teams", "offence, defence or both",
              ["best offense 2001", "Eagles 2024"]),
    "games": ("Games", "results, and who the model expects to win",
              ["when do the Bills play next", "Bills vs Chiefs 2021", "super bowl 2016", "who wins tonight"]),
    "throws": ("Throws and targets", "where the ball went, and to whom",
               ["Mahomes deep passing 2023", "top target share 2024"]),
    "situations": ("Situations", "down, distance, red zone, quarter, score",
                   ["Josh Allen third down 2024", "Eagles defense red zone 2024"]),
    "similar": ("Similar seasons", "whose year looked like this one",
                ["seasons like Randy Moss 2003", "seasons like Peyton Manning 2004"]),
}
KIND = {"player_season": "player", "player_seasons": "player", "career": "player", "team_rank": "teams", "team_season": "teams",
        "passing_map": "throws", "usage": "throws", "split": "situations", "award": "season", "specialists": "defence",
        "rostered": "player", "ranks": "player", "specialist": "defence", "specialist_seasons": "defence"}

top = st.container()  # shorter once a question is asked, so the answer sits higher
games = team_games()
seasons = season_table()
if games.empty or seasons.empty:
    ui.page("Search", "Ask about a player, a team, a season or a game in plain words.")
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()


ctx = search_context(warehouse.data_version(), warehouse)


def gemini_key() -> str:
    """From the environment or Streamlit's secrets. Without one the page is the rules alone."""
    try:
        return (os.environ.get(ai.KEY) or str(st.secrets.get(ai.KEY, ""))).strip()
    except (OSError, ValueError):  # no secrets file, or one that can't be read
        return ""


@st.cache_resource(show_spinner=False)
def ai_reader(_key: str) -> ai.Reader:
    return ai.Reader(_key)


reader = ai_reader(key) if (key := gemini_key()) and ai.allowed(st.context.timezone) else None

with ui.controls():
    q = st.text_input("Question", value=st.query_params.get("q", ""), max_chars=search.MAX_LEN,
                      placeholder="most sacks 2021 / Chiefs draft", icon=":material/chevron_right:", key="search_q")
    if reader:
        st.caption(ai.PRIVACY)
if q != st.query_params.get("q", ""):  # rewriting the same question would add a step to the back button
    st.query_params["q"] = q
with top:
    if q.strip():
        ui.page("Search", "Ask about a player, a team, a season or a game in plain words.")
    else:
        ui.page("Search", "Ask about a player, a team, a season or a game in plain words. Each answer says how the "
                "question was read, so you can check it understood you.",
                "Regular season unless you ask about games · "
                + ("fixed rules first, then an AI model to read what they can't · either way the numbers come from this site's data"
                   if reader else "fixed rules, not a chatbot: if it can't read a question, it says so"))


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

a, ai_note = search.parse(q, ctx), ""
if reader and ai.wanted(q, a):
    def read():
        # other visitors' pages needn't wait while this one waits for Google
        warehouse.PAGES_AT_ONCE.release()
        try:
            with st.spinner("Reading the question…"):
                return reader.read(q, ctx, st.session_state)
        finally:
            warehouse.PAGES_AT_ONCE.acquire()
    a, ai_note = ai.answer(q, a, ctx, read)

# how the question was read, always shown, then the answer
if a.interpretation:
    read = "Read as: " + " · ".join(escape(x) for x in a.interpretation)
else:
    read = "Not a question this page can answer"
if a.read_by_ai:
    read = f"Read by AI · {read}"
# a score or a record stays on one line
headline = re.sub(r"(?<=\d)–(?=\d)", "\u2060–\u2060", a.headline)
st.markdown(f'<div class="gw-kicker">{read}</div><div class="gw-answer">{escape(headline)}</div>', unsafe_allow_html=True)
if ai_note:
    ui.note(ai_note)
if a.read_by_ai and a.query:
    st.markdown('<div class="gw-note">An AI model (Google Gemini) turned the question into this search and wrote none of the numbers. Not what you meant? '
                + anchor(ui.link("stat-finder", **a.query.params()), "Correct it in the Stat Finder") + "</div>", unsafe_allow_html=True)

if a.links.get("award") in awardnotes.DEFENCE_NAMES and (beaten := awardnotes.sack_note(warehouse.latest_snapshot("AWARD_BACKTEST"), a.links["award"])):
    ui.note(beaten)

if (pid := a.links.get("player")) in ctx.blockers and a.kind != "rostered":
    st.markdown(f'<div class="gw-note">{escape(ctx.name(pid))} is a {ctx.blockers[pid]}, and blocking has no stats. '
                + anchor(ui.link("roster", player=pid), "Games, snaps, teams and draft") + "</div>", unsafe_allow_html=True)

if drawable(a):
    # the Studio reads questions by the rules alone, so an AI reading goes there as the search it became
    ui.graphic_link(ui.graphic("finder", **a.query.params()) if a.read_by_ai else ui.graphic("search", q=q))

if a.readings:
    st.markdown(f'<div class="gw-note">{"Pick one" if a.kind == "ambiguous" else "Ask instead"}: '
                f'{" · ".join(ask(question, says) for question, says in a.readings)}</div>', unsafe_allow_html=True)
    if a.kind == "ambiguous":
        st.stop()

if a.kind in ("ambiguous", "unknown_name"):
    # a question about something needs that question asked again; a bare name wants the player
    def same(x, y):
        return search.normalize(x.replace("-", " ")) == search.normalize(y.replace("-", " "))
    again = {pid: a.followups[pid] for pid, label in a.options
             if pid in a.followups and not same(a.followups[pid], label.split(" · ")[0])}

    def option(pid, label):
        page = ui.link(a.pages.get(pid) or "player", player=pid)
        if pid not in again:
            return anchor(page, label)
        return f'{ask(again[pid], label)} <span class="gw-dim">· or {anchor(page, "player page")}</span>'
    ui.section("Pick one", "position, team and season")
    word = a.links.get("word", "")
    listing([*(option(pid, label) for pid, label in a.options),
             *[anchor(ui.link("roster", name=word), f"Everyone called {word}, blockers and backups included")] * (word in ctx.rostered.full or word in ctx.rostered.last)])
    ui.note("A name asks your question again for that player." if again
            else "A name opens that player's page. Or ask again with the full name.")
    st.stop()

if a.kind == "unsupported":
    show_examples()
    st.stop()

season = a.links.get("season")


def returns() -> list[str]:
    return [anchor(ui.link("returners", player=a.links["player"], season=season), "Punt and kickoff returns")] * bool(a.links.get("returns"))


def page_links() -> list[str]:
    """The full pages behind this answer."""
    if a.kind == "ranks":
        return [anchor(ui.link("ranks", **a.links["ranks"]), "Who leads, the minimums and a graphic, in Where They Rank")]
    if a.kind == "rostered":
        return [anchor(ui.link("roster", player=a.links["player"]), "Every season, with games and snaps")]
    out = []
    side = a.links.get("side")
    if a.kind == "finder":
        if a.query:
            out.append(anchor(ui.link("stat-finder", **a.query.params()), "Change any of it in the Stat Finder"))
            if not (a.query.filters or a.query.player or a.query.team or a.query.opponent) and a.query.descending \
                    and (a.query.first, a.query.last) == (1999, 9999) and a.query.season_type in ("REG", "POST"):
                out.append(anchor(ui.link("records", side=a.query.subject.table, level=a.query.level, type=a.query.season_type), "Open Records since 1999"))
            if a.query.player:
                page = search.PAGES[a.query.subject.table]
                out.append(anchor(ui.link(page, player=a.query.player), "Open the player's page"))
        return out
    if side:
        page = search.PAGES[side]
        if a.kind != "specialists":
            return [anchor(ui.link(page, player=a.links["player"], season=season, group=a.links.get("group")), "Open the player's page"),
                    *returns(),
                    anchor(ui.link(page, season=season, group=a.links.get("group")), f"Every {page.removesuffix('s')}{f' of {season}' if season else ''}")]
        group, by = a.links["group"], a.links["by"]
        listed = by in [x.key for x in defence.group_metrics(group, season)] if by else False
        out.append(anchor(ui.link(page, season=season, group=group if side in ("defence", "return") else None, by=by if listed else None, team=a.links["team_code"]),
                          f"Open the {page.capitalize()} page"))
        who = finder.WHO[defence.FINDER_WHO[group]]
        if by in who.stats and not a.links["team_code"]:
            q_ = finder.Query(who=who.key, level="season", first=season, last=season, sort=by)
            out.append(anchor(ui.link("stat-finder", **q_.params()), "Every player, no minimum, in the Stat Finder" if who.stats[by].is_rate else "The whole ranking in the Stat Finder"))
        return out
    if a.kind == "season" or a.kind == "award" and season:
        return [*[anchor(ui.link(a.pages[pid], player=pid, season=season), name) for pid, name in a.options if pid in a.pages],
                anchor(ui.link("season", season=season), f"Open the {season} season"),
                *([anchor(ui.link("games", season=season), "Every game")] if a.kind == "season" else [])]
    if a.kind == "draft":
        return [anchor(ui.link("draft", **a.links), "Open the Draft page")]
    if a.links.get("matchup"):
        out.append(anchor(ui.link("matchups", game=a.links["matchup"]), "Open the game's preview"))
    if a.links.get("week"):
        out.append(anchor(ui.link("matchups", week=a.links["week"]), "Every game that week"))
    if a.links.get("player"):
        out += [anchor(ui.link("player", player=a.links["player"], season=season), "Open the player page"), *returns()]
    if a.links.get("career"):
        return [anchor(ui.link("player", player=p), f"{ctx.name(p)}, every season") for p in a.links["players"]]
    if a.kind == "compare" and a.links.get("pos"):
        p = a.links.get("p") or ",".join(f"{pid}:{season}" for pid in a.links["players"])
        out.append(anchor(ui.link("compare", pos=a.links["pos"], p=p), "Open in Compare"))
    if a.kind == "similar" and a.links.get("closest"):
        p = f'{a.links["player"]}:{season},{a.links["closest"]}'
        out.append(anchor(ui.link("compare", pos=a.links["pos"], p=p), "Compare with the closest season"))
    if a.links.get("team"):
        out.append(anchor(ui.link("teams", team=a.links["team"], season=season), "Open the team page"))
    if a.links.get("game"):
        out.append(anchor(ui.link("games", game=a.links["game"]), "Open the game page"))
    if a.kind == "games" and a.links.get("teams"):
        info = teams()
        out += [anchor(ui.link("teams", team=c, season=season), f"{info.at[c, 'team_nick']} {season}")
                for c in a.links.get("teams", [])]
        if (played := a.table) is not None and "stage" in played and (played["stage"] == "Super Bowl").any():
            out.append(anchor(ui.link("season", season=season), f"The whole {season} season"))
    if a.kind == "team_rank":
        out.append(anchor(ui.link("teams", season=season), "Open the Teams page"))
    if a.links.get("award"):
        out.append(anchor(ui.link("awards", award=a.links["award"]), "Open Award Races"))
    if a.kind == "leaders":
        out.append(anchor("explorer", "Open the Explorer"))
    return out


def rostered() -> list[str]:
    """The player's own roster page, and others with the name who have no stats, so no question finds them."""
    pid = a.links.get("player")
    name = ctx.name(pid) if pid and a.kind != "rostered" else ""
    if not name or ctx.load("roster_players") is None:
        return []
    return [anchor(ui.link("roster", player=pid), "Teams, games, snaps and draft"),
            *[anchor(ui.link("roster", name=name), f"Others called {name}")] * (search._name_key(name) in ctx.rostered.full)]


def where_next(beside: bool = False) -> None:
    """The matching pages, then more of the same kind: stacked in a side pane, or side by side."""
    pages_box, asks_box = [st.container()] * 2 if beside else st.columns(2)
    if pages := page_links() + rostered():
        with pages_box:
            ui.section("See more")
            listing(pages)
    group = "throws" if a.kind == "leaders" and "games_with_target" in (a.table if a.table is not None else ()) \
        else KIND.get(a.kind, a.kind)
    if more := [e for e in loaded(EXAMPLES[group][2]) if search.normalize(e) != search.normalize(q)]:
        with asks_box:
            ui.section("Ask another")
            listing([ask(e) for e in more])


t = a.table
if t is None or t.empty:
    where_next()
    st.stop()

if a.kind in ("player_season", "career", "team_season", "specialist"):
    ui.stat_tiles([(r["stat"], r["value"], r.get("note", "")) for _, r in t.iterrows()])
    where_next()
    st.stop()

# --- the numbers behind the sentence ----------------------------------------------------
TEXT_COLUMNS = {"player_name", "teams_then", "name", "stat", "role_label", "matchup", "result", "date", "position", "team_name", "exit"}
DIM = {"teams_then", "games", "games_with_target", "date", "position", "made", "pick"}
TERMS = {"distance": "gap", "depth_of_target": "depth", "lg_epa_att": "epa", "epa_att": "epa",
         "rec_epa_per_target": "epa", "rush_epa_per_carry": "epa", "off_epa_play": "epa_play",
         "def_epa_play": "epa_defence", "value_text": "career_value", "slot_value": "slot_value", "over": "over_slot", "win_pct": "win_pct",
         "diff": "point_diff"}
PHONE = {"passing_map": {"attempts", "epa_att", "lg_epa_att"}, "similar": {"season", "distance"},
         "games": {"matchup", "score"}, "team_rank": {"off_epa_play", "def_epa_play", "net_epa_play"},
         "season": {"record", "diff"}, "draft": {"value_text", "over"}, "award": {"season", "player_name"}}
asked = a.chart["x" if a.chart["kind"] == "bar" else "y"] if a.chart else None
title = a.chart["title"][0].upper() + a.chart["title"][1:] if a.chart else ""
phone = PHONE.get(a.kind, {asked, "teams_then"} if asked else set())
# the team board's short labels, as on Home, so all three fit a phone
SHORT = {"off_epa_play": ("Off", "+.3f"), "def_epa_play": ("Def", "+.3f")} if a.kind == "team_rank" else {}
columns = [(k, *SHORT.get(k, (title if k == asked else label, fmt))) for k, label, fmt in a.columns]
cols = [Col(k, label, fmt, left=i == 0 or k in TEXT_COLUMNS, term=TERMS.get(k),
            kind="sign" if k in ("net_epa_play", "over", "diff") else "dim" if k in DIM and i else "", phone=bool(phone) and (i == 0 or k in phone))
        for i, (k, label, fmt) in enumerate(columns)]
if a.kind in ("leaders", "specialists"):  # the ranking drawn in the row it belongs to
    cols.append(Col(asked, "", kind="div" if t[asked].min() < 0 else "bar", phone=True))

links = None
if a.kind == "leaders":
    links = pd.Series({pid: ui.link("player", player=pid, season=season) for pid in t.index})
elif a.kind == "specialists":
    links = pd.Series({pid: ui.link(search.PAGES[a.links["side"]], player=pid, season=season) for pid in t.index})
elif a.kind == "specialist_seasons":
    links = pd.Series({y: ui.link(search.PAGES[a.links["side"]], player=a.links["player"], season=y) for y in t.index})
elif a.kind == "draft":
    links = pd.Series([ui.link(a.pages[pid], player=pid) if pid in a.pages else None for pid in t["player_id"]], index=t.index, dtype=object)
elif a.kind in ("team_rank", "season"):
    links = pd.Series({code: ui.link("teams", team=code, season=season) for code in t.index})
elif a.kind == "player_seasons":
    links = pd.Series({y: ui.link("player", player=a.links["player"], season=y) for y in t.index})
elif a.kind == "similar":
    links = pd.Series({k: ui.link("player", player=r["player_id"], season=r["season"]) for k, r in t.iterrows()})
elif a.kind == "games":
    links = pd.Series({gid: ui.link("games", game=gid) for gid in t.index})
elif a.kind == "award":
    t = t.assign(who_url=[ui.link(a.pages[pid], player=pid, season=y) if pid in a.pages else None for pid, y in zip(t["player_id"], t["season"])])
    links = pd.Series([ui.link("season", season=y) for y in t["season"]], index=t.index)
    cols = [replace(c, href="who_url") if c.key == "player_name" else c for c in cols]
SECTIONS = {"leaders": ("Leaders", "names open the player"), "team_rank": ("Teams", "names open the team"),
            "specialists": ("Leaders", "names open the player"), "specialist_seasons": ("Every season", "a year opens that season"),
            "ranks": ("The ranks", "rarest first"), "season": ("Best records", "names open the team"), "draft": ("Picks", "names open the player"), "award": ("Every winner", "a year opens that season"),
            "player_seasons": ("Every season", "a year opens that season"), "compare": ("Side by side", ""),
            "passing_map": ("By zone", "beside the league's figures for the same throws"),
            "split": ("By situation", "the row you asked about is highlighted"),
            "similar": ("Closest seasons", "distance: lower is more alike"),
            "games": ("Games", "open one for its win probability chart")}


def numbers() -> None:
    if a.kind == "finder":
        # the Stat Finder's own table, so the two can't differ
        total, n = a.query and fu.answer(a.query).result.total, len(t)
        ui.section("Matches" if a.query.filters else "Ranking", f"the first {n} of {total:,}" if total > n else "all of them")
        fu.table(a.query, fu.answer(a.query), n, teams())
        return
    ui.section(*SECTIONS.get(a.kind, (title or "Numbers", "")))
    ui.table(t, cols, links=links, rank=t["rank"] if "rank" in t else {"similar": "distance"}.get(a.kind, a.ranked[1] if a.kind in ("leaders", "team_rank") else None),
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


if a.kind in ("player_seasons", "specialist_seasons") and a.chart:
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
