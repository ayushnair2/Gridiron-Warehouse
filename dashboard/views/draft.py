"""Draft: how each class turned out against its slots (?season=2000), and how each franchise has
drafted over any span since 1980 (?view=teams, ?team=KC)."""

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import seasonhub as hub
import theme
from components import Col
from warehouse import defender_seasons, draft_picks, kicker_seasons, season_table, teams, teams_in

LEAD = ("Which picks turned out better or worse than their place in the draft promised? Each pick's [[career value]] is set "
        "against what that spot usually returns.")
VALUE_NOTE = ("**Career value** is Pro Football Reference's Approximate Value, via nflverse: one number for how much a player contributed, built from "
              "playing time, the team's results and honours, so a lineman and a quarterback can be compared. It is an estimate, it "
              "favours long careers and good teams, and it counts the whole career, wherever it was played.")
EXPECTED_NOTE = ("**Expected** is what players taken at that spot usually return, scaled to how much the class has produced so far, so a "
                 "young class isn't marked down for its age. A player who never appeared in a game counts as 0.")
VIEWS = {"class": "One class", "teams": "By team"}

picks = draft_picks()
if picks.empty:
    ui.page("Draft", LEAD)
    st.info("Draft picks aren't in the data loaded here yet.")
    st.stop()
d = hub.draft_table(picks)
years = sorted((int(y) for y in d["season"].unique()), reverse=True)
judged_years = sorted((int(y) for y in d.loc[d["judged"], "season"].unique()), reverse=True)
too_early = [y for y in years if y not in judged_years]
info = teams()
by_text = {str(y): y for y in years}
params = st.query_params
asked_team = (params.get("team") or "").upper()
if asked_team and asked_team not in info.index:
    st.warning("No team with that code. Pick one below.")
    asked_team = ""
start = "teams" if asked_team or params.get("view") == "teams" else "class"

known = {"player": set(season_table()["player_id"])}
for page, frame in (("defenders", defender_seasons()), ("kickers", kicker_seasons())):
    known[page] = set(frame["player_id"]) if len(frame) else set()


def player_links(rows: pd.DataFrame) -> pd.Series:
    out = []
    for pid, pos in zip(rows["player_id"], rows["position"]):
        page = hub.player_page(pid, pos, known)
        out.append(ui.link(page, player=pid) if page else None)
    return pd.Series(out, index=rows.index, dtype=object)


def team_names(rows: pd.DataFrame) -> list[str]:
    """Each pick's team as it was called that year."""
    by_year = {y: teams_in(int(y))["team_name"] for y in rows["season"].unique()}
    return [by_year[y].get(t, t) for y, t in zip(rows["season"], rows["team"])]


def signed(v: float) -> str:
    return "–" if pd.isna(v) else "0" if round(v) == 0 else f"{v:+.0f}"


def pick_table(rows: pd.DataFrame, with_season: bool = False, phone_rows: int | None = None, short: bool = False) -> None:
    rows = rows.assign(team_name=team_names(rows), hof=rows["hall_of_fame"].map({True: "yes", False: ""}))
    judged = rows["judged"].any()
    cols = [Col("player_name", "Player", left=True, phone=True)]
    if with_season:
        cols.append(Col("season", "Class", phone=True))
    cols += [Col("pick", "Pick", kind="dim", phone=not with_season), Col("position", "Pos", left=True, kind="dim"),
             Col("team_name", "Team", left=True)]
    if not short:
        cols.append(Col("college", "College", left=True, kind="dim"))
    valued = rows["valued"].any()
    if valued:
        cols.append(Col("value_text", "Career value", phone=True))
    else:  # a class in its first season: no value, and no honours to count, only games
        rows["played"] = ["no games yet" if n else f"{g:.0f}" for n, g in zip(rows["never"], rows["games"])]
        cols.append(Col("played", "Games", phone=True))
    if judged:
        cols += [Col("slot_value", "Expected", ".0f"), Col("over", "Vs expected", signed, kind="sign", phone=True)]
    if valued and not short:
        cols += [Col("seasons_started", "Years starting"), Col("pro_bowls", "Pro Bowls"), Col("all_pros", "All-Pro")]
        if rows["hall_of_fame"].any():
            cols.append(Col("hof", "Hall of Fame"))
    ui.table(rows, cols, links=player_links(rows), phone_rows=phone_rows)


def class_chart(c: pd.DataFrame) -> alt.LayerChart:
    """Every pick by where it was taken and what it returned, over the line of what the slot promises."""
    c = c.assign(value=c["career_value"].fillna(0), team_name=team_names(c),
                 side=["above" if v >= 0 else "below" for v in c["over"]],
                 result=[f"{v}, {signed(o)} against expected" for v, o in zip(c["value_text"], c["over"])])
    x = alt.X("pick:Q", title="Pick", scale=alt.Scale(domain=[0, int(c["pick"].max()) + 2], nice=False),
              axis=alt.Axis(labelOverlap="greedy", tickCount=alt.expr("ceil(width/110)")))
    y = alt.Y("value:Q", title="Career value")
    tip = [alt.Tooltip("player_name:N", title="Player"), alt.Tooltip("position:N", title="Position"),
           alt.Tooltip("team_name:N", title="Team"), alt.Tooltip("pick:Q", title="Pick"),
           alt.Tooltip("result:N", title="Career value"), alt.Tooltip("slot_value:Q", title="Expected", format=".0f")]
    dots = alt.Chart(c).mark_circle(size=60, opacity=1, stroke=theme.BG, strokeWidth=1).encode(
        x=x, y=y, tooltip=tip, color=alt.Color("side:N", legend=None, scale=alt.Scale(
            domain=["above", "below"], range=[theme.POS, theme.NEG])))
    line = alt.Chart(c).mark_line(color=theme.TEXT, strokeWidth=2).encode(x="pick:Q", y="slot_value:Q")
    # names for the furthest from the line, best first, where there is room and no dot under the name
    px, py = c["pick"] / c["pick"].max() * 1300, c["value"] / (c["value"].max() or 1) * 360
    order = [*c.nlargest(12, "over").index, *c.nsmallest(3, "over").index]
    boxes, named = [], []
    for i in order:
        w = 8 * len(c.at[i, "player_name"])
        left = px[i] + 8 if px[i] < 700 else px[i] - 8 - w
        covers = (px.between(left - 4, left + w + 4) & ((py - py[i]).abs() < 16)).drop(i).any()
        if (not covers or len(named) < 3) and all(left > b or left + w < a or abs(py[i] - v) > 15 for a, b, v in boxes):
            boxes.append((left, left + w, py[i]))
            named.append(i)
    layers = [dots, line]
    for part, show in ((named[:3], 1), (named[3:], alt.expr("width > 900 ? 1 : 0"))):
        n = c.loc[part]
        for rows, align, dx in ((n[px[part] < 700], "left", 8), (n[px[part] >= 700], "right", -8)):
            if len(rows):
                layers.append(alt.Chart(rows).mark_text(align=align, dx=dx, fontSize=13, color=theme.TEXT, opacity=show).encode(
                    x="pick:Q", y="value:Q", text="player_name:N"))
    return alt.layer(*layers).properties(height=400)


top = st.container()
with ui.controls():
    boxes = st.columns([1.2, 1.4, 1, 1])
view = boxes[0].segmented_control("Look at", list(VIEWS), default=start, format_func=VIEWS.get, required=True, key="dr_view")

# --- one class --------------------------------------------------------------------
if view == "class":
    season = by_text.get(params.get("season"), hub.default_class(d))
    with boxes[1]:
        season = st.selectbox("Class", years, index=years.index(season), key="dr_season")
    c = d[d["season"] == season]
    rounds = sorted(int(r) for r in c["round"].unique())
    asked_round = {str(r): r for r in rounds}.get(params.get("round"), 1)
    with boxes[2]:
        round_ = st.selectbox("Round", rounds, index=rounds.index(asked_round), key=f"dr_round_{season}")
    for k in ("view", "team", "from", "to"):
        params.pop(k, None)
    params.update({"season": str(season), "round": str(round_)})
    judged = season in judged_years
    never = int(c["never"].sum())
    with top:
        ui.page("Draft", LEAD, f"class of <b>{season}</b> · {len(c)} picks in {len(rounds)} rounds"
                + ("" if judged else " · <b>too early</b> to judge against expectation"))

    studio = ui.graphic("draft", season=season)
    if judged:
        best, worst, value = c.loc[c["over"].idxmax()], c.loc[c["over"].idxmin()], c.loc[c["career_value"].idxmax()]
        ui.hero([
            ("Best pick for its place", best["player_name"],
             f"{theme.ordinal(int(best['pick']))} pick, {team_names(best.to_frame().T)[0]}: value {best['value_text']}, {best['slot_value']:.0f} expected"),
            ("Most career value", value["value_text"], f"{value['player_name']}, {theme.ordinal(int(value['pick']))} pick"),
            ("Furthest below", worst["player_name"], f"{theme.ordinal(int(worst['pick']))} pick: value {worst['value_text']}, {worst['slot_value']:.0f} expected"),
            ("Never played", str(never), f"of {len(c)} picks")])
        ui.section("Every pick", "above the line did better than the spot usually does", graphic=ui.graphic("draft", season=season, t="scatter"))
        st.altair_chart(class_chart(c), theme=None, width="stretch", key=f"dr_chart_{season}")
        st.markdown(charts.legend_html([(theme.POS, "above expected"), (theme.NEG, "below expected"), (theme.TEXT, "expected at that pick")]),
                    unsafe_allow_html=True)
        good, bad = st.columns(2)
        with good:
            ui.section("Hits", "most value above expected")
            pick_table(c.nlargest(10, "over"), short=True)
        with bad:
            ui.section("Misses", "furthest below expected")
            pick_table(c.nsmallest(10, "over"), short=True)
    else:
        first = c.loc[c["pick"].idxmin()]
        ui.hero([("First pick", first["player_name"], f"{first['position']}, {team_names(first.to_frame().T)[0]}"),
                 ("Verdict", "Too early", "no expectation for the last two classes"),
                 ("Have played", str(len(c) - never), f"of {len(c)} picks, at least one game")])

    ui.section(f"Round {round_}", "in draft order · names with a page here are links", graphic="" if judged else studio)
    r = c[c["round"] == round_].sort_values("pick")
    pick_table(r, phone_rows=32)
    if judged:
        young = season > judged_years[0] - 5
        ui.note(VALUE_NOTE)
        ui.note(EXPECTED_NOTE + (" This class is still young, so its order will change." if young else ""))
    else:
        ui.note(VALUE_NOTE)
        ui.note(f"**Too early:** the classes of {' and '.join(map(str, sorted(too_early)))} haven't played enough for value to say how they turned out, so they have "
                "no expected figure." + ("" if c["valued"].any() else " Career value is worked out after a season ends, so this class has none yet."))
    ui.note("The team is the one that made the pick, under its name that year, even when it traded the player the same day. "
            "Players link to their page when they have played since 1999.")
    st.stop()

# --- by team ----------------------------------------------------------------------
latest = judged_years[0] if judged_years else years[0]
last_default = by_text.get(params.get("to"), latest)
first_default = by_text.get(params.get("from"), min(y for y in years if y >= last_default - 9))
if first_default > last_default:
    first_default, last_default = last_default, first_default
codes = sorted(info.index, key=lambda t: info.at[t, "team_name"])
with boxes[1]:
    team = st.selectbox("Team", codes, index=codes.index(asked_team) if asked_team else None, placeholder="All teams",
                        format_func=lambda t: info.at[t, "team_name"], key="dr_team")
with boxes[2]:
    first = st.selectbox("From class", years, index=years.index(first_default), key="dr_from")
with boxes[3]:
    last = st.selectbox("To class", years, index=years.index(last_default), key="dr_to")
first, last = min(first, last), max(first, last)
for k in ("season", "round", "team"):
    params.pop(k, None)
params.update({"view": "teams", "from": str(first), "to": str(last)} | ({"team": team} if team else {}))
span = str(first) if first == last else f"{first}–{last}"
early = [y for y in too_early if first <= y <= last]
early_note = (f"The class{'es' if len(early) > 1 else ''} of {' and '.join(map(str, sorted(early)))} count{'' if len(early) > 1 else 's'} as picks "
              "but not in any value: it is too early to judge.") if early else ""
table = hub.franchises(d, first, last)
ranked = len(table) and table["over_pick"].notna().any()
swatches = pd.Series({t: ui.team_swatch(t, info) for t in info.index})
lead = "How well has each team drafted? Every pick's [[career value]] is set against what its spot usually returns."


def per_pick(v) -> str:
    return ui._fmt(v, "+.1f")


if not team:
    with top:
        ui.page("Draft", lead, f"classes of <b>{span}</b> · {int(table['picks'].sum()):,} picks by {len(table)} teams")
    if not ranked:
        st.info(f"It is too early to judge the class{'es' if len(early) > 1 else ''} of {span}. Start from an earlier class.")
        st.stop()
    good, poor = table.iloc[0], table.iloc[-1]
    star = d.loc[d.loc[d["season"].between(first, last), "over"].idxmax()]
    ui.hero([("Best drafting for its picks", info.at[good.name, "team_name"], f"{per_pick(good['over_pick'])} career value a pick above expected"),
             ("Best single pick", star["player_name"], f"{info.at[star['team'], 'team_nick']}, {theme.ordinal(int(star['pick']))} in {star['season']}"),
             ("Furthest below", info.at[poor.name, "team_nick"], f"{per_pick(poor['over_pick'])} a pick")])
    ui.section("Every team's drafting", "career value above or below expected, per pick · a name opens the team's drafts",
               graphic=ui.graphic("draft", view="teams", **{"from": first, "to": last}))
    t = table.assign(name=info["team_name"].reindex(table.index))
    ui.table(t, [Col("name", "Team", left=True, phone=True), Col("over_pick", "Per pick", "+.1f", kind="sign", phone=True, term="over_slot"),
                 Col("over_pick", "", kind="div", phone=True), Col("over", "Vs expected", signed), Col("value", "Career value", ",.0f"),
                 Col("expected", "Expected", ",.0f"), Col("picks", "Picks", ".0f", kind="dim"), Col("never", "Never played", ".0f", kind="dim"),
                 Col("best", "Best pick", left=True)],
             rank=True, swatches=swatches,
             links=pd.Series({c: ui.link("draft", team=c, **{"from": first, "to": last}) for c in t.index}))
else:
    old = sorted({teams_in(y)["team_name"][team] for y in range(first, last + 1)} - {info.at[team, "team_name"]})
    with top:
        ui.page("Draft", lead, f'<b>{escape(info.at[team, "team_name"])}</b>' + (f" (also {escape(' and '.join(old))} in these years)" if old else "")
                + f' · classes of <b>{span}</b> · <a href="{escape(ui.link("draft", view="teams", **{"from": first, "to": last}))}" target="_self">all teams</a>')
    mine = d[(d["team"] == team) & d["season"].between(first, last)]
    if mine.empty:
        st.info(f"The {info.at[team, 'team_name']} made no picks in {span}.")
        st.stop()
    own = table.loc[team] if team in table.index else None
    known_value = own is not None and pd.notna(own["over_pick"])
    if known_value:
        top_pick = mine.loc[mine["over"].idxmax()]
        ui.hero([("Per pick against expected", per_pick(own["over_pick"]), f"{theme.ordinal(int(own['rank']))} of {int(table['over_pick'].notna().sum())} teams"),
                 ("Best pick", top_pick["player_name"], f"{theme.ordinal(int(top_pick['pick']))} in {top_pick['season']}: value {top_pick['value_text']}, {top_pick['slot_value']:.0f} expected"),
                 ("Career value", f"{own['value']:,.0f}", f"{own['expected']:,.0f} expected"),
                 ("Never played", f"{own['never']:.0f}", f"of {own['judged']:.0f} picks")])
    else:
        ui.hero([("Verdict", "Too early", "no expectation for the last two classes"), ("Picks", str(len(mine)), span)])
    left, right = st.columns(2)
    with left:
        ui.section("Class by class", "a year opens the whole class", graphic=ui.graphic("draft", team=team, **{"from": first, "to": last}))
        k = hub.classes(d, team, first, last).reset_index(drop=True)
        ui.table(k, [Col("season", "Class", left=True, phone=True), Col("picks", "Picks", ".0f", kind="dim", phone=True),
                     Col("value", "Career value", ",.0f", phone=True), Col("over", "Vs expected", signed, kind="sign", phone=True), Col("over", "", kind="div"), Col("best", "Best pick (number)", left=True)],
                 links=pd.Series({i: ui.link("draft", season=y) for i, y in k["season"].items()}))
    with right:
        order = "over" if known_value else "career_value"
        n = max(6, (len(k) - 2) // 2)  # as long as the list of classes beside it
        ui.section("Best picks", "most value above expected" if known_value else "too early for an expectation")
        pick_table(mine.nlargest(2 * n if not known_value else n, order), with_season=True, short=True)
        if known_value and len(mine) > 2 * n:
            ui.section("Misses", "furthest below expected")
            pick_table(mine.nsmallest(n, "over"), with_season=True, short=True)
if early_note:
    ui.note(early_note)
ui.note(VALUE_NOTE)
ui.note(EXPECTED_NOTE + " The average pick is close to 0 by construction, so a team at +2 a pick has done well.")
ui.note("Moved and renamed franchises count under today's name. A pick belongs to the team that made it, even when it traded the player the same day.")
