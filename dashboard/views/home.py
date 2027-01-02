"""Home: who the model favours for MVP, who leads, how every team ranks, who is rising, and the
week's graphics."""

from base64 import b64encode
from html import escape

import pandas as pd
import streamlit as st

import charts
import components as ui
import metrics
import teamstats
import warehouse
from components import Col
from warehouse import defenders_of, latest_snapshot, player_index, player_weeks, season_table, team_games, teams, week_words

RISER_WINDOW = 4
BOARDS = [("passing_yards", "Passing yards", ",.0f"), ("rushing_yards", "Rushing yards", ",.0f"),
          ("receiving_yards", "Receiving yards", ",.0f"), ("total_epa", "Total EPA", ".1f")]
DEFENCE = [("sacks", "Sacks", ".1f"), ("interceptions", "Interceptions", ".0f")]
NAMED = 5

games = team_games()
if games.empty:
    st.title("Gridiron Warehouse")
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
season, week = teamstats.current_week(games)
ui.page("NFL analytics since 1999",
        "Every team, player and game, from passing to punting. Offence is measured by how much each play helped a team score "
        "([[EPA]]). Ask a question, find a player, or start with the leaders below.",
        "A portfolio project by Ayush Nair: nflverse play-by-play → Snowflake, now DuckDB → dbt → this app. "
        f'<a href="methods" target="_self">How it\'s built</a> · <a href="{ui.REPO_URL}" target="_blank">Code</a><br>'
        f"Now showing: the <b>{season}</b> regular season through <b>{week_words()}</b>")

seasons = season_table()
names = player_index()["label"].to_dict()  # looked up once per player in the box, so a dict and not a frame
with ui.controls():
    ask, find = st.columns([3, 2])
    with ask:
        question = st.text_input("Ask a question", key="home_q", max_chars=160,
                                 placeholder="most sacks 2021 / Allen vs Mahomes 2025")
    with find:
        pid = st.selectbox("Find a player", list(names), index=None, format_func=names.get,
                           key="home_player", placeholder="type a name")
if question.strip():
    st.switch_page("views/search.py", query_params={"q": question})
if pid:
    st.switch_page("views/player.py", query_params={"player": pid})

info = teams()
now = seasons[seasons["season"] == season].set_index("player_id", drop=False)
try:
    defenders = defenders_of(season)
except warehouse.DataUnavailable:  # two lists aren't worth losing the page for
    defenders = pd.DataFrame()
if not defenders.empty:
    defenders = defenders.set_index("player_id", drop=False)


def swatches(rows):
    return pd.Series({p: ui.team_swatch(t, info) for p, t in rows["team"].items()})


def player_links(ids, page="player"):
    return pd.Series({p: ui.link(page, player=p, season=season) for p in ids})


def leader_table(d, key, label, fmt, n, graphic, page="player"):
    """A short list of who has the most of one stat."""
    top = d[d[key] > 0].nlargest(n, key) if not d.empty else d
    tied = (d[key] == top[key].iloc[-1]).sum() - (top[key] == top[key].iloc[-1]).sum() if len(top) else 0
    ui.section(label, f"{season}, top {n}" + (f" · {tied} more on {top[key].iloc[-1]:{fmt}}" if tied else ""), graphic=graphic)
    if top.empty:
        ui.note("No games yet.")
        return
    ui.table(top, [Col("player_name", "Player", left=True), Col("teams", "Team", left=True, kind="dim"),
                   Col("games", "G", ".0f", kind="dim"), Col(key, "Total", fmt)],
             rank=key, links=player_links(top.index, page), swatches=swatches(top), phone_rows=5)


# --- focal point: the race -------------------------------------------------------------
races = latest_snapshot("AWARD_PROBABILITIES")
if races.empty:
    ui.section("MVP race")
    ui.note("No award estimates published yet.")
else:
    as_of = int(races["AS_OF_WEEK"].iloc[0])

    def leaders(award, n):
        return races[races["AWARD"] == award].sort_values("PROB", ascending=False).head(n)
    ui.section("MVP race", f"[[model estimates|estimate]] as of week {as_of} · bars run from 0 to 100%",
               graphic=ui.graphic("awards", award="MVP"))
    ui.race([(r.PLAYER_NAME, f"{r.POSITION} {r.TEAM}", r.PROB, ui.link("player", player=r.PLAYER_ID, season=season))
             for r in leaders("MVP", 4).itertuples()])

left, right = st.columns([64, 36])

# --- who leads ---------------------------------------------------------------------------
with left:
    for pair in (BOARDS[:2], BOARDS[2:]):
        for box, (key, label, fmt) in zip(st.columns(2), pair):
            with box:
                leader_table(now, key, label, fmt, 10, ui.graphic("leaders", pos="ALL", season=season, by=key))
    if not defenders.empty:
        for box, (key, label, fmt) in zip(st.columns(2), DEFENCE):
            with box:
                leader_table(defenders, key, label, fmt, 5, ui.graphic("defenders", group="ALL", season=season, by=key), "defenders")
    if not races.empty:
        for box, (award, name) in zip(st.columns(2), [("OPOY", "Offensive player"), ("OROY", "Offensive rookie")]):
            with box:
                ui.section(name, "of the year · bars run from 0 to 100%", graphic=ui.graphic("awards", award=award))
                r = leaders(award, 5).set_index("PLAYER_ID", drop=False)
                ui.table(r, [Col("PLAYER_NAME", "Player", left=True), Col("TEAM", "Team", left=True, kind="dim"),
                             Col("PROB", "Model est.", ".1%"), Col("PROB", "", kind="bar", full=1)], links=player_links(r.index))

with right:
    ui.section("Team board", "[[EPA per play|epa_play]], offence minus defence",
               graphic=ui.graphic("teams", season=season, t="leaderboard"))
    t = teamstats.team_seasons(games)
    t = t[t["season"] == season].sort_values("net_epa_play", ascending=False).set_index("team", drop=False)
    ui.table(t, [Col("team", "Team", left=True), Col("off_epa_play", "Off", "+.3f", term="epa_play"),
                 Col("def_epa_play", "Def", "+.3f", term="epa_defence"), Col("net_epa_play", "Net", "+.3f", kind="sign"),
                 Col("net_epa_play", "", kind="div")],
             rank="net_epa_play", links=pd.Series({c: ui.link("teams", team=c, season=season) for c in t.index}),
             swatches=pd.Series({c: ui.team_swatch(c, info) for c in t.index}), phone_rows=10)
    ui.note("Def is what opponents gained per play, so lower is better. Net = off minus def.")

# --- how the season built up, and who is rising --------------------------------------------
groups = now["group"] if not now.empty else pd.Series(dtype=object)
weeks = player_weeks(season)
a, b = st.columns([42, 58])
with a:
    ui.section("Season so far", f"running [[total EPA|epa]], top {NAMED} named",
               graphic=ui.graphic("leaders", pos="ALL", season=season, by="total_epa", t="trend"))
    top = now.nlargest(40, "total_epa") if not now.empty else now
    if weeks.empty or top.empty:
        ui.note("No games yet.")
    else:
        run = teamstats.running_epa(weeks, top.index.tolist(), week)
        run["name"] = run["id"].map(top["player_name"])
        st.altair_chart(charts.cumulative(run, top.index[:NAMED].tolist(), week, "EPA", 330), theme=None, width="stretch")
with b:
    ui.section("Rising", f"[[percentile]] of EPA per play: last {RISER_WINDOW} weeks against weeks 1–{week - RISER_WINDOW}",
               graphic=ui.graphic("risers"))
    rise = teamstats.risers(weeks, groups, week, RISER_WINDOW)
    if rise.empty:
        ui.note("Not enough games yet to compare two spans.")
    else:
        top = rise.head(8).join(now[["player_name", "teams", "team"]], how="inner")
        top["pct"] = [f"{b:.0f} → {r:.0f}" for b, r in zip(top["pct_before"], top["pct_recent"])]
        top["vs"] = [f"{nb}/{nr} {metrics.GROUP_NAMES[g]}" for nb, nr, g in
                     zip(top["group_n_before"], top["group_n_recent"], top["group"])]
        top["epa"] = [f"{b:+.3f} → {r:+.3f}" for b, r in zip(top["epa_play_before"], top["epa_play_recent"])]
        top["plays"] = [f"{b:.0f}/{r:.0f}" for b, r in zip(top["plays_before"], top["plays_recent"])]
        ui.table(top, [Col("player_name", "Player", left=True, phone=True), Col("group", "Pos", left=True, kind="dim"),
                       Col("teams", "Team", left=True, kind="dim"), Col("pct", "Percentile", phone=True),
                       Col("change", "Change", "+.0f", kind="sign", phone=True), Col("epa", "EPA/play"),
                       Col("plays", "Plays", kind="dim"), Col("vs", "Peers", kind="dim")],
                 links=player_links(top.index), swatches=swatches(top))
        floors = ", ".join(f"{g} {n}" for g, n in teamstats.RISER_MIN_PER_WEEK.items())
        r = top.iloc[0]
        ui.note(f"**For example:** in weeks 1–{week - RISER_WINDOW}, {r['player_name']} was at percentile {r['pct_before']:.0f} for EPA per "
                f"play among the {r['group_n_before']:.0f} {metrics.GROUP_NAMES[r['group']]} with a regular role; in the last "
                f"{RISER_WINDOW} weeks, at {r['pct_recent']:.0f} among {r['group_n_recent']:.0f}. That is a change of {r['change']:+.0f}. Only players with a regular role in both spans are listed "
                f"(plays per week: {floors}). Plays and peers read before/recently.")

# --- the week's graphics -------------------------------------------------------------------
# drawn and checked by the weekly pipeline (snapshot/weekly.py); nothing is worked out here


def weekly_graphics() -> pd.DataFrame:
    """Empty without a snapshot that has them: an older one, or local development on Snowflake."""
    if warehouse.SOURCE != "snapshot":
        return pd.DataFrame()
    try:
        d = warehouse.dataset("weekly_graphics")
    except warehouse.DataUnavailable:  # the last thing on the page isn't worth losing the page for
        return pd.DataFrame()
    return pd.DataFrame() if d is None else d


picks = weekly_graphics()
if not picks.empty:
    ui.section("Graphics of the week", f"{picks['label'].iloc[0]} · up to five standouts, rarest first, picked by fixed rules")
    ui.note("A best that more than half of weeks since 1999 matched is left out, so an ordinary week shows fewer than five. "
            "A season total is compared with past seasons at the same week instead.")
    for i, (box, r) in enumerate(zip(st.columns(max(len(picks), 3)), picks.itertuples())):
        with box:
            studio = escape(f"studio?{r.query}")
            # st.image can't carry alt text
            st.markdown(f'<a class="gw-shot" href="{studio}" target="_self"><img src="data:image/webp;base64,{b64encode(r.preview).decode()}" alt="{escape(r.alt)}" '
                        'width="720" height="720"></a>',
                        unsafe_allow_html=True)
            ui.note(f"**{r.title.replace('EPA per play', '[[EPA per play|epa_play]]')}.** {r.subtitle}.")
            ui.note(f"**How rare:** {r.rarity} **Filters:** {r.filters}. **Minimum:** {r.minimum}.")
            st.download_button("Download PNG", r.png, r.file, "image/png", on_click="ignore", width="stretch", key=f"week_png_{i}")
            st.markdown(f'<div class="gw-note"><a href="{studio}" target="_self">Open in Studio</a> to change it</div>', unsafe_allow_html=True)
