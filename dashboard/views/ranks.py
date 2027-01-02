"""Where They Rank: pick a player, and every stat held is checked for the ones they stand out in.

The rules (who is compared, the minimums, what a top 10% is) are in standout.py. This page reads the question from the
address, shows the answer, and says what was left out and why.
"""

import datetime as dt
from html import escape

import pandas as pd
import streamlit as st

import components as ui
import finder
import rosters
import standout
import standoutui as su
import warehouse
from components import Col
from standout import Ask

LEAD = ("Pick a player to see where they stand out. Every stat this site holds is checked against everyone else over the same "
        "games, and only the standings worth a mention are listed.")
EXAMPLES = ["Puka Nacua", "Josh Allen", "Myles Garrett", "Derrick Henry", "Brandon Aubrey", "Sauce Gardner"]
MATCHES = 12
TYPES = {"REG": "Regular season", "POST": "Playoffs", "ALL": "Both"}

if warehouse.all_games("offence").empty:
    ui.page("Where They Rank", LEAD)
    st.info("The all-seasons tables aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()

latest, people = su.latest(), su.people()
a = standout.parse(st.query_params.to_dict(), latest)
days = warehouse.games()["gameday"].astype(str).str[:10]
first_day, last_day = dt.date.fromisoformat(days.min()), dt.date.fromisoformat(days.max())
named = people.at[a.player, "player_name"] if a.player in people.index else ""
top = st.container()  # the answer reads above the inputs that make it


# --- the chips ----------------------------------------------------------------------------

def pick(box, label: str, options: dict, chosen, key: str):
    return box.selectbox(label, list(options), index=list(options).index(chosen), format_func=options.get, key=f"rk_{key}")


def spanned(key: str) -> str:
    """A key that changes with the window in the address, so a pair given back to front shows the right way round."""
    return f"{key}_{a.first}_{a.last}_{a.start}_{a.end}"


seasons = {y: str(y) for y in range(latest, finder.FIRST_SEASON - 1, -1)}
with ui.controls():
    c = st.columns([2.2, 1.2, 1.8, 1.4, 1.3], vertical_alignment="bottom")
    typed = c[0].text_input("Player", value=named, max_chars=40, placeholder="type a name", key="rk_player")
    asked_top = pick(c[1], "Standing", standout.WEAK if a.weak else standout.STANDINGS, a.top, "top_weak" if a.weak else "top")
    versus = pick(c[2], "Compared with", standout.VERSUS, a.versus, "vs")
    kind = pick(c[3], "Games", TYPES, a.season_type, "type")
    weak = c[4].toggle("Show weaknesses", value=a.weak, key="rk_weak")
with ui.controls("when"):
    c = st.columns([2.2, 1.2, 1.2, 3.3], vertical_alignment="bottom")
    when = pick(c[0], "When", standout.WHEN, a.when, "when")
    first, last, n, start, end = a.first or latest, a.last or latest, a.games, a.start, a.end
    if when == "season":
        first = last = pick(c[1], "Season", seasons, first, "season")
    elif when == "range":
        first, last = pick(c[1], "From", seasons, a.first or latest - 2, spanned("from")), pick(c[2], "To", seasons, last, spanned("to"))
    elif when == "last":
        n = c[1].number_input("How many", *standout.LAST, value=a.games, key="rk_n")
    elif when == "dates":
        begin = dt.date.fromisoformat(start) if start else max(first_day, last_day - dt.timedelta(days=60))
        finish = dt.date.fromisoformat(end) if end else last_day
        start = str(c[1].date_input("From", min(max(begin, first_day), last_day), first_day, last_day, key=spanned("rk_start"), format="DD/MM/YYYY"))
        end = str(c[2].date_input("To", min(max(finish, first_day), last_day), first_day, last_day, key=spanned("rk_end"), format="DD/MM/YYYY"))

# --- whose name was typed ------------------------------------------------------------------
found_names = pd.DataFrame()
pid = a.player
if typed != named:
    want = rosters.key(typed)
    found_names = rosters.find(people, typed) if want else people.head(0)
    exact = found_names[found_names["exact"]] if want else found_names
    only = exact if len(exact) else found_names
    pid = only.index[0] if len(only) == 1 else ""

picked = standout.parse({**Ask(pid, asked_top, versus, when, first, last, int(n), start, end, kind, weak).params()}, latest)
if picked != a and (pid or typed != named):
    if pid or not len(found_names):
        st.query_params.from_dict(picked.params())
        st.rerun()  # so the chips show the question as the address now has it
a = picked


def listing(items: list[str]) -> None:
    st.markdown(f'<ul class="gw-options">{"".join(f"<li>{i}</li>" for i in items)}</ul>', unsafe_allow_html=True)


def anchor(href: str, text: str, after: str = "") -> str:
    return f'<a href="{escape(href)}" target="_self">{escape(text)}</a>' + (f' <span class="gw-dim">{escape(after)}</span>' if after else "")


def person(p: str) -> str:
    r = people.loc[p]
    return f"{rosters.position(r)} · last with {warehouse.team_then(r['last_team'], int(r['last_season']))}, {r['last_season']}"


if a.player not in people.index:
    with top:
        ui.page("Where They Rank", LEAD)
    if len(found_names):
        ui.section("Pick one", f"{len(found_names):,} players match" + (f", the first {MATCHES}" if len(found_names) > MATCHES else ""))
        listing([anchor(ui.link("ranks", **{**a.params(), "player": p}), people.at[p, "player_name"], person(p)) for p in found_names.index[:MATCHES]])
    elif typed or st.query_params.get("player"):
        ui.section("Nobody matches")
        ui.note("No player on a roster since 1999 has that name. Try the last name only: capitals and punctuation don't matter.")
    if not len(found_names):
        ui.section("Start with one of these", "this season, top 10 at the position")
        known = people.sort_values("last_season", ascending=False).drop_duplicates("player_name").set_index("player_name")["player_id"]
        listing([anchor(ui.link("ranks", player=known[name]), name) for name in EXAMPLES if name in known.index])
    st.stop()

# --- the answer -----------------------------------------------------------------------------
found = su.find(a)
lines = found.lines or found.closest
with top:
    ui.page("Where They Rank", LEAD)
    facts = [f"{found.checked} stats checked"] * bool(found.checked) + [su.games_text(found) or f"a recorded stat in {su.count_text(found.games, 'games')}"] * bool(found.games)
    st.markdown(f'<div class="gw-kicker">{escape(su.question(found))}</div><div class="gw-answer">{escape(su.headline(found))}</div>'
                + (f'<div class="gw-kicker">{escape(" · ".join(facts))}</div>' if facts else ""), unsafe_allow_html=True)


if a.when == "dates" and (a.start < str(first_day) or a.end > str(last_day)):
    ui.note(f"Games here run from {first_day:%-d %B %Y} to {last_day:%-d %B %Y}, so dates outside that add nothing.")


def table(rows: list[standout.Line]) -> None:
    d = pd.DataFrame([{"stat": x.name, "value": su.value_text(x), "place": x.place, "pct": su.percentile_text(x), "first": su.first_text(x),
                       "also": "; ".join(f"{y.name} {y.place.partition(' of ')[0]}" for y in x.also) or "–", "least": su.least_text(x),
                       "graphic": "Make graphic", "draw": su.graphic(x, a), "list": None if (q := standout.query(x, a, latest)) is None else ui.link("stat-finder", **q.params())}
                      for x in rows])
    ui.table(d, [Col("stat", "Stat", left=True, phone=True), Col("value", "Figure", phone=True), Col("place", "Rank", left=True, phone=True),
                 Col("pct", "Pctile"), Col("first", "First" if not a.weak else "Worst", left=True), Col("also", "And with it", left=True, kind="dim"),
                 Col("least", "Minimum", left=True, kind="dim"), Col("graphic", "", left=True, href="draw")],
             links=d["list"], bold=pd.DataFrame({"place": True}, index=d.index))


def tries(title: str, note: str) -> None:
    if others := su.others(a, found.both_ways):
        ui.section(title, note)
        listing([anchor(su.page_link(x), su.try_text(x, a), su.stats_text(count)) for x, count in others])


if found.status:
    ui.note(su.why_not(found))
    if found.status not in ("blocker", "never", "unknown"):
        tries("Try instead", "each of these has a result")
    links = [anchor(ui.link("roster", player=a.player), "Teams, games, snaps and draft")] if len(warehouse.roster_players()) else []
    if links:
        ui.section("See more")
        listing(links)
    st.stop()

if found.lines:
    ui.section("Where they stand out" if not a.weak else "Where they struggle", "rarest first" + (" · a stat opens its list" if any(standout.query(x, a, latest) for x in lines) else ""))
    table(lines)
else:
    if found.too_few:
        ui.note("These ranks say more about time on the field than about standing.")
    if lines:
        ui.section("The closest", "the three best ranks here" if not a.weak else "the three nearest the bottom")
        table(lines)
    else:
        ui.note("Nothing could be ranked: " + su.why_not(found))
    tries("What does give a result", "each one checked")

ui.section("How to read these")
notes = su.fine_print(found)
ui.note(" ".join(notes))
for text in su.left_out(found):
    ui.note(text)
pages = [anchor(ui.link(p, player=a.player), label) for p, label in su.player_pages(a)]
if pages:
    ui.section("See more")
    listing(pages)
