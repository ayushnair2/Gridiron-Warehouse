"""Studio: any stat on the site as an image to post. The address holds every setting, so a link
to a graphic opens it exactly as it was left.

The numbers come from studio/sources.py, which reads what the stat's own page reads. Nothing typed
here reaches them: a title is only drawn, and the line of filters under the graphic can't be edited.
"""

from dataclasses import replace
from datetime import timedelta
from html import escape
from threading import BoundedSemaphore
from urllib.parse import parse_qsl, urlsplit

import streamlit as st

import components as ui
import warehouse
from studio import model, sources, templates
from studio.model import Spec

LEAD = ("Turn a stat from this site into an image to share. Pick a shape, change the title and colours, and download it. "
        "The numbers, and the line saying where they come from, always stay as the data has them.")
HOURS = timedelta(hours=6)
EXPLAIN = {"stat": "one number, very large", "leaderboard": "names ranked by one stat", "card": "one season in a grid of figures",
           "versus": "two side by side", "trend": "a line over weeks or seasons", "scatter": "two stats against each other",
           "map": "throws by depth and direction", "winprob": "one game's swings"}


@st.cache_resource(show_spinner=False)
def _turns() -> BoundedSemaphore:
    """Two graphics are drawn at a time, whoever asks, so a crowd can't use up the server's memory."""
    return BoundedSemaphore(2)


@st.cache_resource(ttl=HOURS, max_entries=64, show_spinner=False)
def _content(source: str, args: tuple, template: str, version: str) -> sources.Built:
    return sources.make(Spec(source=source, args=args, template=template), warehouse)


@st.cache_resource(ttl=HOURS, max_entries=24, show_spinner=False)
def _image(params: tuple, version: str) -> tuple[bytes, bool]:
    """The PNG, and whether any text on it had to be cut short."""
    spec = model.parse(dict(params))
    with _turns():
        im, drawn = templates.render(_content(spec.source, spec.args, spec.template, version).content, spec)
        return templates.encode(im), bool(drawn.shortened)


def draw(spec: Spec) -> tuple[bytes, bool]:
    return _image(tuple(sorted(spec.params().items())), warehouse.data_version())


def starting_points() -> list[tuple[str, str, list[tuple[str, str]]]]:
    """(heading, what it holds, [(words, address)]), leaving out what this data can't fill."""
    seasons = warehouse.season_table()
    season = int(seasons["season"].max())
    best = seasons[(seasons["season"] == season) & seasons["qualified"]].sort_values("total_epa", ascending=False)
    qbs = best[best["group"] == "QB"].head(2)
    pair = ",".join(f"{p}:{season}" for p in qbs["player_id"])
    played = warehouse.games()
    played = played[played["has_plays"].astype(bool)].sort_values("gameday") if len(played) else played
    finals = played[played["game_type"] == "SB"] if len(played) else played
    boards = [("Quarterbacks by EPA per dropback", ui.graphic("leaders", pos="QB", season=season)),
              ("Most passing yards", ui.graphic("leaders", pos="ALL", season=season, by="passing_yards")),
              ("Most sacks", ui.graphic("defenders", season=season, group="ALL", by="sacks")),
              ("Best records", ui.graphic("season", season=season))]
    history = [("Most passing yards in a season", ui.graphic("finder", who="QB", level="season", sort="passing_yards")),
               ("Most rushing yards in a game", ui.graphic("finder", who="RB", level="game", sort="rushing_yards")),
               ("Most receiving yards, careers", ui.graphic("finder", who="ANY", level="career", sort="receiving_yards")),
               ("Longest field goals", ui.graphic("finder", who="K", level="game", sort="fg_long"))]
    people = [(f"{r['player_name']}, {season}", ui.graphic("player", player=r["player_id"], season=season, t="card"))
              for _, r in best.groupby("group", sort=False).head(1).head(2).iterrows()]
    if len(qbs) == 2:
        people += [(" vs ".join(qbs["player_name"]), ui.graphic("compare", p=pair)),
                   (f"Where {qbs['player_name'].iloc[0]} threw", ui.graphic("player", player=qbs["player_id"].iloc[0], season=season, t="map"))]
    charts = [("Offence against defence, every team", ui.graphic("teams", season=season, t="scatter")),
              ("The race for most EPA", ui.graphic("leaders", pos="ALL", season=season, by="total_epa", t="trend")),
              ("MVP race, model estimates", ui.graphic("awards", award="MVP"))]
    if len(finals):
        charts.insert(0, (f"The {int(finals['season'].iloc[-1])} season's Super Bowl", ui.graphic("game", game=finals["game_id"].iloc[-1])))
    return [("This season", str(season), boards), ("Since 1999", "every game, season or career", history),
            ("One player, or two", "the leaders in total EPA", people), ("Charts", "teams, games and races", charts)]


def options(items: list[tuple[str, str]]) -> None:
    st.markdown('<ul class="gw-options">' + "".join(
        f'<li><a href="{escape(url)}" target="_self">{escape(words)}</a></li>' for words, url in items) + "</ul>", unsafe_allow_html=True)


def start() -> None:
    ui.page("Studio", LEAD, 'Every "Make graphic" button on the site opens here with its stat loaded.')
    if warehouse.season_table().empty:
        st.info("No games in the warehouse yet. The weekly pipeline loads them.")
        return
    left, right = st.columns([40, 60])
    groups = starting_points()
    with left:
        ui.section("For example")
        try:
            png, _ = draw(_whole(model.parse(dict(parse_qsl(urlsplit(groups[0][2][0][1]).query)))))
            st.image(png, width="stretch")
        except sources.NoGraphic as err:
            ui.note(str(err))
    with right:
        for i in range(0, len(groups), 2):
            for box, (title, what, items) in zip(st.columns(2), groups[i:i + 2]):
                with box:
                    ui.section(title, what)
                    options(items)
        ui.section("Anything else")
        ui.note("Find the stat first, then press Make graphic beside it: a season on the [Player](player), [Defenders](defenders) or "
                "[Kickers](kickers) page, two players in [Compare](compare), a game in [Games](games), any filter in the "
                "[Stat Finder](stat-finder), or an answer in [Search](search).")


def _whole(spec: Spec) -> Spec:
    """The spec with its template named: the one asked for, if this stat can fill it."""
    built = _content(spec.source, spec.args, spec.template, warehouse.data_version())
    return replace(spec, template=sources.first_template(spec, built))


def _reset() -> None:
    st.session_state["gs_words"] = ("", "")  # new inputs, holding the data's own words


def _controls_for(asked: Spec) -> tuple[Spec, int]:
    """What the controls start from, and which set of them to draw.

    A control keeps what was last chosen in it, whatever the address says, so an address this page
    didn't write itself gets a new set. That can't cover the browser's Back button: Streamlit neither
    runs the page then nor tells it the address has changed. The link under the picture is always
    right, and the next change writes the address again."""
    state = st.session_state
    words, n = state.pop("gs_words", None), state.get("gs_set", 0)
    if words is not None:
        asked, n = replace(asked, title=words[0], subtitle=words[1]), n + 1
    elif state.get("gs_drawn") != asked:
        n += 1
    state["gs_set"] = n
    return asked, n


def edit(asked: Spec) -> None:
    ui.page("Studio", "Change how it looks, then download it. The numbers stay as the data has them.")
    try:
        spec = _whole(asked)
        built = _content(spec.source, spec.args, spec.template, warehouse.data_version())
    except sources.NoGraphic as err:
        ui.section("This one can't be drawn")
        ui.note(str(err))
        ui.note("[Start from another stat](studio)")
        return
    can = built.content.templates()
    address = spec
    spec, tag = _controls_for(spec)
    preview, panel = st.columns([64, 36])  # the preview is first, so a phone has it above the controls
    with panel:
        ui.section("Look")
        with ui.controls("_look"):
            template = st.segmented_control("Template", can, default=spec.template, required=True, format_func=model.TEMPLATES.get,
                                            key=f"gs_template_{tag}") if len(can) > 1 else spec.template
            if template != address.template:
                spec = replace(spec, template=template)
                built = _content(spec.source, spec.args, spec.template, warehouse.data_version())
            c = built.content
            size = st.segmented_control("Size", list(model.SIZES), default=spec.size, required=True, key=f"gs_size_{tag}",
                                        format_func=lambda s: f"{model.SIZES[s][0]} {model.SIZES[s][1]}×{model.SIZES[s][2]}")
            mode = st.segmented_control("Background", list(model.MODES), default=spec.mode, required=True, key=f"gs_mode_{tag}",
                                        format_func=model.MODES.get)
            accent = st.segmented_control("Highlight colour", list(model.ACCENTS), default=spec.accent, required=True,
                                          key=f"gs_accent_{tag}", format_func=str.capitalize)
            rows, held = spec.rows, len(c.rows)
            if template == "leaderboard" and held > model.ROWS[0]:
                top = min(model.ROWS[1], held)
                start = min(max(spec.rows, model.ROWS[0]), top)
                picked = st.slider("Rows", model.ROWS[0], top, start, key=f"gs_rows_{tag}")
                rows = spec.rows if picked == start else picked  # a short list doesn't change what the address asks for
        ui.section("Words")
        own = {"title": model.clean(c.title, model.TITLE_MAX), "subtitle": model.clean(c.subtitle, model.SUBTITLE_MAX)}
        key = f"{tag}_{template}"  # a new template brings its own title
        with ui.controls("_words"):
            title = st.text_input("Title", spec.title or own["title"], max_chars=model.TITLE_MAX, key=f"gs_title_{key}")
            sub = st.text_input("Subtitle", spec.subtitle or own["subtitle"], max_chars=model.SUBTITLE_MAX, key=f"gs_sub_{key}")
            typed = {"title": model.clean(title, model.TITLE_MAX), "subtitle": model.clean(sub, model.SUBTITLE_MAX)}
            # the data's own words aren't kept in the link, so a shared graphic follows them
            changed = {k: "" if v == own[k] else v for k, v in typed.items()}
            st.button("Reset title and subtitle", on_click=_reset, disabled=not any(changed.values()), key=f"gs_reset_{tag}")
    spec = replace(spec, template=template, size=size, mode=mode, accent=accent, rows=rows, **changed)
    if spec != address:  # arriving changes nothing: a rewritten address would be one more step for Back
        st.query_params.from_dict(spec.params())
    st.session_state["gs_drawn"] = spec

    png, short = draw(spec)
    name, w, h = model.SIZES[spec.size]
    with preview:
        ui.section("Preview", f"{name.lower()}, {w} by {h} pixels")
        with st.container(key="gs_preview", horizontal_alignment="center"):
            # a tall image at full width would push the rest of the page off the screen
            st.image(png, width={"square": 680, "story": 440}.get(spec.size, "stretch"))
        if short:
            ui.note("Some text is too long for this size, so part of it is left out. Another size may fit it.")
        with ui.controls("_save"):
            st.download_button("Download PNG", png, f"{c.file}-{spec.template}-{spec.size}.png", "image/png", on_click="ignore",
                               type="primary", width="stretch", key=f"gs_save_{tag}")
        ui.section("Link to this graphic", "opens it with every setting as it is now")
        here = urlsplit(st.context.url or "")
        st.code(f"{here.scheme}://{here.netloc}{spec.url()}" if here.netloc else spec.url(), language=None, wrap_lines=False)
    with panel:
        ui.section("About the numbers")
        ui.note(f"{model.TEMPLATES[spec.template]}: {EXPLAIN[spec.template]}. The data comes from [{built.page}]({built.href.replace('+', '%20')}), "
                "which has the rest of it.")
        ui.note("The filters, minimums and credit at the foot are part of the graphic. Please keep them on it when you share it: "
                "without them the numbers can mislead.")
        ui.note("[Start from another stat](studio)")


spec = model.parse(st.query_params.to_dict())
if spec.source:
    edit(spec)
else:
    start()
