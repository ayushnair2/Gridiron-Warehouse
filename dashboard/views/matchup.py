"""Matchups: the games to come by day, and a preview of one (?game=<game_id>): each team's strengths
against the other's weaknesses, and a model's estimate of who wins where one is published."""

from html import escape

import pandas as pd
import streamlit as st

import components as ui
import gamepage as gp
import seasonhub as hub
import theme
from components import Col
from warehouse import (data_version, defender_seasons, games, injuries, kicker_seasons, latest_snapshot, player_games,
                       season_table, team_games, team_seasons, teams_in, upcoming_games, week_words)

LEAD = "The games still to come. Open one to see where each team is strong and the other is weak."


@st.cache_resource(max_entries=2, show_spinner=False)
def profiles(version: str, season: int) -> pd.DataFrame:
    return hub.team_profile(team_games(), player_games(season), games(), season)


ahead, played = upcoming_games(), games()
if ahead.empty:
    ui.page("Matchups", LEAD)
    if len(played):
        last = int(played["season"].max())
        st.info("No games to preview. The season is over, or the next schedule isn't in the data yet.")
        ui.note(f"Look back at the [{last} season](season?season={last}), or at [every game](games?season={last}).")
    else:
        st.info("The schedule isn't in the data loaded here yet.")
    st.stop()

season = int(ahead["season"].max())
info = teams_in(season)
name, nick = info["team_name"].to_dict(), info["team_nick"].to_dict()
swatches = {t: ui.team_swatch(t, info) for t in info.index}
records = team_seasons()
records = records[records["season"] == season].set_index("team") if len(records) else records
won_lost = {t: hub.record(r["wins"], r["losses"], r["ties"]) for t, r in records.iterrows()}
profile = profiles(data_version(), season)
teams_ranked = len(profile)
by_id = ahead.set_index("game_id", drop=False)
estimates = latest_snapshot("GAME_PREDICTIONS")
if len(estimates):
    estimates = estimates.set_index("GAME_ID")
requested = (st.query_params.get("game") or "").strip().upper()


def averages_through() -> str:
    g = team_games()
    g = g[(g["season"] == season) & (g["season_type"] == "REG")]
    return week_words() if len(g) else ""


def day_name(day) -> str:
    return f"{pd.Timestamp(day):%A %-d %B}"


def place(r: int) -> str:
    return f"{theme.ordinal(int(r))} of {teams_ranked}"


if requested not in by_id.index:
    if requested and len(played) and requested in set(played["game_id"]):
        ui.page("Matchups", LEAD)
        ui.note(f"That game has been played. [See what happened](games?game={requested}), or pick a game to come from "
                "[Matchups](matchups).")
        st.stop()
    if requested:
        st.warning("No game to come with that id. Pick one from the list below.")
    top = st.container()
    weeks = {int(r.week): gp.round_name(r.week, r.game_type) for r in ahead.drop_duplicates("week").itertuples()}
    asked = {str(w): w for w in weeks}.get(st.query_params.get("week"), min(weeks))
    with ui.controls():
        week = st.selectbox("Week or round", sorted(weeks), index=sorted(weeks).index(asked), key="mu_week",
                            format_func=weeks.get)
    st.query_params["week"] = str(week)
    d = ahead[ahead["week"] == week]
    with top:
        ui.page("Matchups", LEAD, f"<b>{season}</b> season · <b>{weeks[week]}</b> · {len(d)} game{'' if len(d) == 1 else 's'} to come")
    net = profile["net_rank"].to_dict() if teams_ranked else {}
    rated = d[d["home_team"].isin(net) & d["away_team"].isin(net)]
    if len(rated):
        total = rated["home_team"].map(net) + rated["away_team"].map(net)
        g = rated.loc[total.idxmin()]
        a, h = g["away_team"], g["home_team"]
        st.markdown(f'<div class="gw-kicker">Two best teams meeting</div><div class="gw-answer"><a href="'
                    f'{escape(ui.link("matchups", game=g["game_id"]))}" target="_self">{escape(name[a])} at {escape(name[h])}</a></div>',
                    unsafe_allow_html=True)
        ui.note(f"By [[net EPA per play|net]] this season: the {nick[a]} are {place(net[a])}, the {nick[h]} {place(net[h])}. "
                "No other game this week has a better pair of ranks.")
    untimed = hub.placeholder_times(d)
    st.markdown(gp.CSS, unsafe_allow_html=True)
    said = {i: hub.estimate_words(estimates.at[i, "HOME_WIN_PROB"], *by_id.loc[i, ["away_team", "home_team"]].map(nick))
            for i in estimates.index.intersection(d["game_id"])}
    for i, (day, rows) in enumerate(d.groupby("gameday", sort=True)):
        ui.section(day_name(day), "" if i else "records so far · open a game for its preview")
        cells = [{"away_team": g.away_team, "home_team": g.home_team, "href": ui.link("matchups", game=g.game_id),
                  "meta": " · ".join(["time to be set" if untimed else hub.kickoff(g.gametime)]
                                     + ([g.stadium] if isinstance(g.stadium, str) else [])
                                     + ["neutral field"] * bool(g.neutral)
                                     + ([f"estimate: {said[g.game_id]}".replace(" ", "\u00a0")] if g.game_id in said else []))}
                 for g in rows.itertuples()]
        st.markdown(hub.slate_html(cells, nick, swatches, won_lost), unsafe_allow_html=True)
    ui.note("The second team is at home. Kick-offs are US Eastern time." + (
        " The NFL hasn't set days and times for this week yet." if untimed else "")
            + (" The percentage is a [[model estimate|estimate]] of that team's chance of winning; open a game for what is behind it."
               if said else ""))
    st.stop()

# --- one game ---------------------------------------------------------------------
g = by_id.loc[requested]
away, home, week = g["away_team"], g["home_team"], int(g["week"])
through = averages_through()
untimed = hub.placeholder_times(ahead[ahead["week"] == week])
estimate = estimates.loc[requested] if requested in estimates.index else None
where = [g["stadium"]] if isinstance(g["stadium"], str) else []
ui.page(f"{nick.get(away, away)} at {nick.get(home, home)}",
        "Where each team is strong and the other is weak, from their averages this season" + (
            ". It compares what has happened and doesn't predict who wins." if estimate is None else
            ", and a [[model estimate|estimate]] of each team's chance of winning."),
        " · ".join([f"<b>{gp.round_name(week, g['game_type'])}, {season}</b>",
                    escape(day_name(g["gameday"])) + ("" if untimed else f", {hub.kickoff(g['gametime'])}"),
                    *map(escape, where), *(["neutral field"] if g["neutral"] else []),
                    f'<a href="{escape(ui.link("matchups", week=week))}" target="_self">all games this week</a>'])
        + (" · the NFL hasn't confirmed the day and time" if untimed else ""))

if estimate is not None:
    p = estimate["HOME_WIN_PROB"]
    ui.section("Chance of winning", f"model estimate · made {pd.Timestamp(estimate['RUN_TS']):%-d %b %Y}")
    st.markdown(hub.chance_html(nick[away], nick[home], p, (swatches[away], swatches[home])), unsafe_allow_html=True)
    why = hub.drivers(estimate, nick[away], nick[home])
    if len(why):
        ui.table(why, [Col("why", "What drives it", left=True, phone=True), Col("team", "Favours", left=True, phone=True),
                       Col("worth", "Worth", lambda v: f"{v:.0f} pts", phone=True)])
        ui.note("**Worth** is how many percentage points lower that team's chance would be without it. The parts overlap, so they don't add up. "
                "Each team is rated allowing for the opponents it has faced, and points difference takes in offence and "
                "defence, so defence isn't listed by itself. Last season's games count too, for less as this season's add up.")
    ui.note(" ".join(filter(None, [
        hub.track_record(latest_snapshot("GAME_CALIBRATION"), p), hub.against_the_line(latest_snapshot("GAME_BACKTEST"))])))
    late = int(estimate["EARLIER_UNPLAYED"])
    ui.note("The model doesn't know who is injured, who starts at quarterback or the weather, and in past seasons it gave home teams a "
            "little too much, most of all in close games. It is a way to read the matchup and "
            "not a basis for betting. " + (f"It was made with {late} earlier game{'' if late == 1 else 's'} still to be played, so expect it "
                                           "to move. " if late else "") + "[How it was tested](methods).")

ready = teams_ranked and {away, home} <= set(profile.index)
if not ready:
    st.info("One of these teams has no games in the data this season yet, so there are no averages to compare.")
else:
    def words(e):
        best, worst = e["best"], e["worst"]
        return (f"{nick[best['team']]} {best['what']}",
                f"{place(best['rank'])}, against {nick[worst['team']]} {worst['what']} ranked {theme.ordinal(worst['rank'])}")
    found = hub.edges(profile, away, home)
    if found:
        ui.hero([("Clearest edge" if i == 0 else "Next", *words(e)) for i, e in enumerate(found[:3])])
    else:
        ui.hero([("Clearest edge", "None stands out", f"no strength meets a weakness {hub.CLEAR} or more places below it")])
    ui.graphic_link(ui.graphic("matchup", game=requested))

    ui.section("The two teams", f"regular season through {through}" if through else "regular season")
    rows = []
    for t, rest, at in ((away, g["away_rest"], "away"), (home, g["home_rest"], "home")):
        p = profile.loc[t]
        r = records.loc[t] if t in records.index else None
        split = "–"
        if r is not None:
            split = r[["home_wins", "home_losses", "home_ties"]].to_numpy()
            if at == "away":
                split = r[["wins", "losses", "ties"]].to_numpy() - split
            split = hub.record(*split)
        rows.append({"team": name[t], "record": won_lost.get(t, "–"), "net": p["net"], "net_rank": theme.ordinal(int(p["net_rank"])),
                     "for": p["off_points"], "against": p["def_points"], "split": f"{split} {at}", "rest": rest})
    both = pd.DataFrame(rows, index=[away, home])
    ui.table(both, [Col("team", "Team", left=True, phone=True), Col("record", "W–L", phone=True),
                    Col("net", "Net EPA/play", "+.3f", kind="sign", phone=True), Col("net_rank", "Rank", kind="dim"),
                    Col("for", "Points a game", ".1f"), Col("against", "Allowed a game", ".1f"),
                    Col("split", "Away or home"), Col("rest", "Rest", lambda v: f"{int(v)} days", phone=True)],
             links=pd.Series({t: ui.link("teams", team=t, season=season) for t in (away, home)}),
             swatches=pd.Series({t: swatches[t] for t in (away, home)}))

    for box, (o, d) in zip(st.columns(2), ((away, home), (home, away))):
        with box:
            ui.section(f"{nick[o]} with the ball", f"ranks of {teams_ranked}, 1st is best for that side")
            f = hub.facing(profile, o, d)
            for c in ("off_rank", "def_rank"):
                f[c] = [("–" if pd.isna(v) else theme.ordinal(int(v))) for v in f[c]]
            ui.table(f, [Col("measure", "", left=True, phone=True, define=True), Col("off", f"{o} gains"),
                         Col("off_rank", f"{o} rank", phone=True), Col("def", f"{d} allows"),
                         Col("def_rank", f"{d} rank", phone=True), Col("edge", "Edge", "+.0f", kind="sign", phone=True),
                         Col("edge", "", kind="div")],
                     bold=pd.DataFrame({c: f["key"].isin([k for k, *_ in hub.EDGES]) for c in ("measure",)}))
    behind = [nick[t] for t in (away, home) if t in records.index and records.at[t, "games"] > profile.at[t, "off_games"]]
    ui.note("**Edge** is the places between the two ranks: above zero (blue) the team with the ball is ranked better, below zero (orange) "
            "the defence is. Passing and rushing are in [[EPA per play|epa_play]]. A defence's figures are what it allowed, "
            "and for sacks and turnovers what it forced.")
    ui.note(f"The edges named at the top come from passing, rushing and sacks only (in bold). One is named when a team in the better half "
            f"of the league is at least {hub.CLEAR} places above the side it faces. Averages don't adjust for who a team has "
            "played or who is hurt, so read them as a starting point, not as a chance of winning."
            + (" The estimate above does adjust for opponents, not for injuries." if estimate is not None else ""))
    if behind:
        ui.note(f"The {' and '.join(behind)} have played since these averages were made. That game counts in the record and points, "
                "not yet in the other figures.")

# --- injuries ---------------------------------------------------------------------
report = injuries()
known = {"player": set(season_table()["player_id"])}
for page, frame in (("defenders", defender_seasons()), ("kickers", kicker_seasons())):
    known[page] = set(frame["player_id"]) if len(frame) else set()


def player_link(pid, position):
    page = hub.player_page(pid, position, known)
    return ui.link(page, player=pid) if page else None


def injury_pane(t: str) -> None:
    state, d = hub.injury_list(report, season, week, t)
    ui.section(f"{nick.get(t, t)} injuries", "" if state == "none" else f"report for {gp.round_name(week, g['game_type']).lower()}")
    if state == "none":
        ui.note("The injury report for this game isn't out yet, or isn't in the data loaded here. Teams start reporting a few days before a game.")
        return
    if state == "practice":
        ui.note("Who is out, doubtful or questionable isn't in the data yet. " + (
            "So far these players missed the latest practice listed:" if len(d) else "Nobody is listed as missing practice through injury."))
    if d.empty:
        return
    d = d.reset_index(drop=True)
    d["said"] = d["status"] if state == "statuses" else "missed practice"
    ui.table(d, [Col("player_name", "Player", left=True), Col("position", "Pos", left=True, kind="dim"),
                 Col("said", "Status", left=True), Col("injury", "Injury", left=True)],
             links=pd.Series([player_link(p, pos) for p, pos in zip(d["player_id"], d["position"])], dtype=object))


for box, t in zip(st.columns(2), (away, home)):
    with box:
        injury_pane(t)

# --- form and history -------------------------------------------------------------


def results_table(d: pd.DataFrame, opponents: bool) -> None:
    d = d.reset_index(drop=True)
    d["when"] = [gp.short_round(w, t) if opponents else f"{y} {gp.short_round(w, t).lower()}"
                 for w, t, y in zip(d["week"], d["game_type"], d["season"])]
    d["versus"] = [f"{'vs' if h or t == 'SB' else 'at'} {nick.get(o, o)}" for h, o, t in zip(d["at_home"], d["opponent"], d["game_type"])]
    where = Col("versus", "Opponent", left=True) if opponents else Col("place", "Where", left=True)
    if not opponents:
        d["place"] = ["neutral field" if t == "SB" else f"at {teams_in(int(y))['team_nick'].get(home if h else away)}"
                      for h, y, t in zip(d["home_side"], d["season"], d["game_type"])]
        d["score"] = [f"{max(a, b):.0f}–{min(a, b):.0f}{' OT' if ot else ''}" for a, b, ot in zip(d["us"], d["them"], d["overtime"])]
        d["result"] = ["Tie" if r == "T" else nick[home if r == "W" else away] for r in d["result"]]
    ui.table(d, [Col("when", "Game", left=True), where, Col("result", "Result" if opponents else "Winner", left=True), Col("score", "Score")],
             links=pd.Series({i: ui.link("games", game=x) for i, x in d["game_id"].items()}))


for box, t in zip(st.columns(2), (away, home)):
    with box:
        now = hub.team_results(played[played["season"] == season], t).head(5)
        ui.section(f"{nick.get(t, t)} lately", f"last {len(now)} games: {hub.tally(now['result'])}" if len(now) else "")
        if now.empty:
            ui.note("No games this season yet.")
        else:
            results_table(now, True)

past = hub.meetings(played, home, away)
ui.section("Previous meetings", "since 1999, playoffs included · the winner's score is first")
if past.empty:
    ui.note(f"The {nick.get(away, away)} and the {nick.get(home, home)} haven't met since 1999.")
else:
    w, l, t = ((past["result"] == r).sum() for r in "WLT")
    lead = (f"The {nick[home if w > l else away]} have won {max(w, l)} of {len(past)}" if w != l
            else f"{w} wins each in {len(past)} meetings")
    ui.note(f"**{lead}**" + (f", with {t} tie{'' if t == 1 else 's'}" if t else "")
            + (". The latest ten:" if len(past) > 10 else "."))
    results_table(past.head(10).assign(home_side=past["at_home"].head(10)), False)
