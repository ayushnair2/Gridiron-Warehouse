"""Stat Finder: a question built from filters, over every game, season or career since 1999.

The address holds the whole question. It is read into the inputs whenever it changes from
outside (a link, another page), and written back whenever an input changes.
"""

from dataclasses import replace
from html import escape
from urllib.parse import urlencode

import streamlit as st

import components as ui
import finder
import finderui as fu
import warehouse
from finder import WHO, Query

LEAD = ("Every game, season and career since 1999 that fits what you ask for. Choose who and what to count, add filters, and "
        "the question and its answer update together.")
OPENING = Query(filters=(("passing_yards", "gte", 300.0), ("passing_tds", "gte", 3.0)))
EXAMPLES = [
    ("400-yard, 5-touchdown games", Query(filters=(("passing_yards", "gte", 400.0), ("passing_tds", "gte", 5.0)))),
    ("QBs who passed for 250 and ran for 100", Query(filters=(("passing_yards", "gte", 250.0), ("rushing_yards", "gte", 100.0)),
                                                     sort="rushing_yards")),
    ("2,000-yard rushing seasons", Query("RB", "season", filters=(("rushing_yards", "gte", 2000.0),))),
    ("200-yard receiving games in the playoffs", Query("WR", season_type="POST", filters=(("receiving_yards", "gte", 200.0),))),
    ("20-sack seasons", Query("DEF", "season", filters=(("sacks", "gte", 20.0),))),
    ("Careers with 40+ interceptions", Query("DB", "career", filters=(("interceptions", "gte", 40.0),))),
    ("60-yard field goals", Query("K", filters=(("fg_long", "gte", 60.0),), sort="fg_long")),
    ("Punt returns for a touchdown, 3+ in a season", Query("RET", "season", filters=(("punt_return_tds", "gte", 3.0),),
                                                           sort="punt_return_tds")),
    ("Best net punting seasons", Query("P", "season", sort="net_avg")),
    ("Best 200-carry seasons since 2010", Query("RB", "season", first=2010, filters=(("carries", "gte", 200.0),),
                                                             sort="yards_per_carry")),
]
ROWS = (50, 100, finder.MAX_ROWS)
MAX_VALUE = 99_999.0
# asked of anyone but a quarterback, these match nobody
PASSING = {"passing_yards", "passing_tds", "completions", "attempts", "interceptions", "sacks", "completion_pct", "yards_per_attempt", "passer_rating"}

state = st.session_state
info = warehouse.teams()


def options(columns: int) -> None:
    ui.section("Questions to start from", "each opens its answer · change any part of it")
    for i, box in enumerate(st.columns(columns)):
        links = "".join(f'<li><a href="{escape(ui.link("stat-finder", **q.params()))}" target="_self">{escape(text)}</a></li>'
                        for text, q in EXAMPLES[i::columns])
        box.markdown(f'<ul class="gw-options">{links}</ul>', unsafe_allow_html=True)


def on_a_phone() -> bool:
    h = st.context.headers
    return h.get("Sec-CH-UA-Mobile") == "?1" or "Mobi" in (h.get("User-Agent") or "")


# --- the question, from the address -------------------------------------------------------------
address = st.query_params.to_dict()
q = finder.parse(address, info.index) if address else OPENING
rows_shown = next((n for n in ROWS if str(n) == address.get("rows")), ROWS[0])

games = warehouse.all_games(q.subject.table)
if games.empty:
    ui.page("Stat Finder", LEAD)
    st.info(f"The data loaded here has no {q.subject.table} games yet. They arrive with the next weekly load.")
    st.stop()
years = sorted((int(y) for y in games["season"].unique()), reverse=True)


def within(q: Query) -> Query:
    """The season range cut to what is loaded. One that ends now stays open, unless it is this season alone."""
    first, last = min(max(q.first, years[-1]), years[0]), max(min(q.last, years[0]), years[-1])
    return replace(q, first=finder.FIRST_SEASON if first == years[-1] else first, last=9999 if last == years[0] and first != last else last)


q = within(q)
top = st.container()  # the question reads above the inputs that make it


# --- the inputs ---------------------------------------------------------------------------------
def fill(q: Query) -> None:
    state.update(sf_who=q.who, sf_level=q.level, sf_from=max(q.first, years[-1]), sf_to=min(q.last, years[0]), sf_type=q.season_type,
                 sf_team=q.team, sf_opp=q.opponent, sf_sort=q.sort_stat.key, sf_dir=q.descending, sf_filters=list(range(len(q.filters))))
    for i, f in enumerate(q.filters):
        put(i, *f)


def put(i: int, key: str, op: str, value: float) -> None:
    state.update({f"sf_stat{i}": key, f"sf_op{i}": op, f"sf_n{i}": min(max(float(value), -MAX_VALUE), MAX_VALUE)})


def read() -> Query:
    w = WHO[state.sf_who]
    x = within(Query(
        who=w.key, level=state.sf_level, first=state.sf_from, last=state.sf_to, season_type=state.sf_type,
        filters=tuple((state[f"sf_stat{i}"], state[f"sf_op{i}"], float(state[f"sf_n{i}"])) for i in state.sf_filters),
        sort="" if state.sf_sort == w.sort else state.sf_sort, descending=state.sf_dir, team=state.sf_team, opponent=state.sf_opp,
        # a named player's question can't move to another table: they aren't in it
        player=q.player if w.table == q.subject.table else ""))
    # a minimum that came with the link belongs to that stat and those seasons
    same = (x.level, x.first, x.last, x.season_type, x.sort_stat) == (q.level, q.first, q.last, q.season_type, q.sort_stat)
    return replace(x, least=q.least) if same else x


def changed_who() -> None:
    new = WHO[state.sf_who]
    if new.table != q.subject.table:  # the same word can mean another stat there: interceptions thrown, or caught
        gone = set(q.subject.stats)
    else:
        gone = PASSING if new.key in ("RB", "WR", "TE") else set()
    state.sf_filters = [i for i in state.sf_filters if state[f"sf_stat{i}"] not in gone]
    if state.sf_sort in gone or state.sf_sort == q.subject.sort:
        state.sf_sort = new.sort


def changed_level() -> None:
    """300 yards is a question about a game, not a season, so counts move to the new scale."""
    asked, state.sf_filters = state.sf_filters, []
    for i in asked:
        s = q.subject.stats[state[f"sf_stat{i}"]]
        if not (s.is_rate or s.peak):
            put(i, s.key, *fu.suggest(read(), s.key))
        state.sf_filters = [*state.sf_filters, i]


def changed_seasons() -> None:
    if state.sf_from > state.sf_to:
        state.sf_from, state.sf_to = state.sf_to, state.sf_from


def changed_stat(i: int) -> None:
    others, state.sf_filters = state.sf_filters, [j for j in state.sf_filters if j != i]
    put(i, state[f"sf_stat{i}"], *fu.suggest(read(), state[f"sf_stat{i}"]))
    state.sf_filters = others


def add() -> None:
    w = WHO[state.sf_who]
    used = {state[f"sf_stat{i}"] for i in state.sf_filters}
    key = next((k for k in dict.fromkeys([w.sort, *w.show, *w.stats]) if k not in used), w.sort)
    i = max(state.sf_filters, default=-1) + 1
    put(i, key, *fu.suggest(read(), key))
    state.sf_filters = [*state.sf_filters, i]


def remove(i: int) -> None:
    state.sf_filters = [j for j in state.sf_filters if j != i]


def inputs() -> Query:
    if state.get("sf_address") != address or "sf_who" not in state:
        fill(q)
    team_name = lambda t: info["team_name"].get(t, t) if t else "Any team"  # noqa: E731
    codes = ["", *sorted(info.index, key=team_name)]
    with ui.controls():
        c = st.columns([1.5, 1.6, 1, 1, 1.7], vertical_alignment="bottom")
        c[0].selectbox("Who", list(WHO), format_func=lambda k: WHO[k].label, key="sf_who", on_change=changed_who)
        c[1].segmented_control("Count", list(finder.LEVELS), format_func={"game": "Games", "season": "Seasons", "career": "Careers"}.get,
                               key="sf_level", on_change=changed_level, required=True)
        c[2].selectbox("From season", years, key="sf_from", on_change=changed_seasons)
        c[3].selectbox("To season", years, key="sf_to", on_change=changed_seasons)
        c[4].selectbox("Games", list(finder.TYPES), format_func={"REG": "Regular season", "POST": "Playoffs", "ALL": "Both"}.get,
                       key="sf_type")
    stats = WHO[state.sf_who].stats
    name = lambda k: stats[k].label  # noqa: E731
    with ui.controls("sort"):
        c = st.columns([1.6, 1.6, 1.5, 1.7], vertical_alignment="bottom")
        c[0].selectbox("Playing for", codes, format_func=team_name, key="sf_team")
        c[1].selectbox("Against", codes, format_func=team_name, key="sf_opp")
        c[2].selectbox("Ranked by", list(stats), format_func=name, key="sf_sort")
        c[3].segmented_control("First", [True, False], format_func={True: "Highest", False: "Lowest"}.get, key="sf_dir",
                               required=True)
    with ui.controls("filters"):
        for i in state.sf_filters:
            c = st.columns([1.6, 1.2, 1, 2.6], vertical_alignment="bottom")
            s = stats[state[f"sf_stat{i}"]]
            c[0].selectbox("Only with", list(stats), format_func=name, key=f"sf_stat{i}", on_change=changed_stat, args=(i,))
            c[1].selectbox("How many", list(finder.OPS), format_func={"gte": "at least", "lte": "at most"}.get, key=f"sf_op{i}")
            c[2].number_input("Number", -MAX_VALUE, MAX_VALUE, step=0.1 if s.is_rate else 0.5 if s.key == "sacks" and s.fmt == ".1f" else 1.0,
                              format="%g", key=f"sf_n{i}")
            c[3].button("Remove", key=f"sf_x{i}", on_click=remove, args=(i,), help=f"Remove the filter on {s.label}")
        if len(state.sf_filters) < finder.MAX_FILTERS:
            st.button("+ Add a filter", key="sf_add", on_click=add)
    return read()


phone = on_a_phone()  # there the inputs would fill the screen, so they open on a tap
if not phone or state.get("sf_open"):
    asked = inputs()
    if asked != q:
        q, rows_shown = asked, ROWS[0]
        address = q.params()
        st.query_params.from_dict(address)
    state["sf_address"] = address

# --- the answer ---------------------------------------------------------------------------------
a = fu.answer(q)
r, total = a.result, a.result.total
names = warehouse.teams_in(r.seasons[1])["team_name"].to_dict()
detail = finder.scope(q, r, names)
if not q.filters:
    detail += f" · {total:,} {fu.noun(q, total)}"
with top:
    ui.page("Stat Finder", LEAD)
    st.markdown(f'<div class="gw-answer">{escape(fu.question(q, total))}</div><div class="gw-kicker">{escape(detail)}</div>',
                unsafe_allow_html=True)
    with st.container(key="share", horizontal=True, vertical_alignment="center", gap="small"):
        with st.popover("Copy link"):
            st.code(f"{(st.context.url or 'stat-finder').partition('?')[0]}?{urlencode(q.params())}", language=None, wrap_lines=True)
        if total:
            ui.graphic_link(ui.graphic("finder", **q.params()))
        if phone:
            st.button("Done" if state.get("sf_open") else "Change the question", key="sf_toggle",
                      on_click=lambda: state.update(sf_open=not state.get("sf_open")))

if q.player:
    everyone = replace(q, player="")
    ui.note(f"Only one player's games are counted. [Ask it about everyone]({ui.link('stat-finder', **everyone.params())}).")
opening = not address
if opening and not phone:
    options(4)


def without() -> list[tuple[str, Query]]:
    """The same question with one part taken out, for each part that alone rules everything out."""
    out = [(f"without “{text}”", replace(q, filters=q.filters[:i] + q.filters[i + 1:])) for i, text in enumerate(finder.filter_text(q))]
    if q.first != finder.FIRST_SEASON or q.last != 9999:
        out.append(("over every season", replace(q, first=finder.FIRST_SEASON, last=9999)))
    if q.season_type != "ALL":
        out.append(("with the regular season and playoffs", replace(q, season_type="ALL")))
    if q.team:
        out.append(("for any team", replace(q, team="")))
    if q.opponent:
        out.append(("against anyone", replace(q, opponent="")))
    return out


if not total:
    span = [y for y in years if r.seasons[0] <= y <= r.seasons[1]]
    asked = dict.fromkeys([q.sort_stat, *(q.subject.stats[k] for k, _, _ in q.filters)])
    if missing := [s.label for s in asked if not any(finder.recorded(s, y) for y in span)]:
        why = f"Not recorded in {finder.years(min(span), max(span))}, so nothing can match: {', '.join(missing)}."
    elif r.minimum:
        why = f"Nobody matches with the minimum of {r.minimum} that keeps a rate meaningful."
    else:
        why = "Nobody has done all of that at once in the games chosen."
    ui.section("No matches", "the same question with one part changed")
    st.markdown(f'<div class="gw-lead">{escape(why)}</div>', unsafe_allow_html=True)
    found = [(text, x, n) for text, x in without() if (n := fu.answer(x).result.total)]
    st.markdown('<ul class="gw-options">' + "".join(
        f'<li><a href="{escape(ui.link("stat-finder", **x.params()))}" target="_self">{escape(text)}</a> '
        f'<span class="gw-dim">{n:,} {escape(fu.noun(x, n))}</span></li>' for text, x, n in found) + "</ul>", unsafe_allow_html=True)
else:
    shown = min(rows_shown, total)
    order = "highest" if q.descending else "lowest"
    opens = "names open the player" + (" · opponents open the game" if q.level == "game" else "")
    ui.section(f"Ranked by {finder._lower_label(q.sort_stat)}", f"{order} first · = means tied · {opens}")
    fu.table(q, a, shown, warehouse.teams())

    def more() -> None:
        st.query_params.from_dict({**q.params(), "rows": str(next(n for n in ROWS if n > rows_shown))})

    if total > shown < ROWS[-1]:
        st.button(f"Show more · {shown} of {total:,} shown", key="sf_more", on_click=more)
    notes = []
    if total > ROWS[-1] == shown:
        notes.append(f"The first {shown} of {total:,} are listed. A filter or a shorter span of seasons brings up the rest.")
    if r.minimum:
        notes.append(f"A rate needs volume to mean something, so this counts only {fu.noun(q, 2)} with at least {r.minimum}.")
    notes += [f"{g}." for g in r.gaps]
    if q.level == "career":
        notes.append("Careers count from 1999: anything done before then is missing.")
    if q.level != "game" and q.subject.table == "defence":
        notes.append("Before 2012, a defender's games are the ones with a recorded stat.")
    if q.level == "season" and q.last == 9999:
        notes.append(f"The latest season holds only what has been played: {warehouse.data_state()}.")
    ui.note(" ".join(n for n in notes if n))

if not opening or phone:
    options(1 if phone else 4)
