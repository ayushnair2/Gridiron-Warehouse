"""Gridiron Warehouse dashboard: one entry point, one theme, a page per view.

    uv run streamlit run dashboard/app.py        # the local warehouse (ingest/db.py)
    GRIDIRON_DATA_SOURCE=snapshot uv run streamlit run dashboard/app.py
                                                 # the published weekly files, no secrets

public_app.py is the same app pinned to the snapshot, for hosting.
"""

import streamlit as st

import components as ui
import theme  # noqa: F401  registers the chart theme
import warehouse

st.set_page_config(page_title="Gridiron Warehouse", layout="wide", initial_sidebar_state="collapsed")
ui.apply_theme()

def _page(name: str, title: str, path: str, **kw) -> st.Page:
    return st.Page(f"views/{name}.py", title=title, url_path=path, **kw)


# the menu: a group with one page is a plain link; a larger one opens a second row of its pages
pages = {
    "Home": [_page("home", "Home", "home", default=True)],
    "Search": [_page("search", "Search", "search")],
    "Stats": [_page("finder", "Stat Finder", "stat-finder"), _page("records", "Records", "records")],
    "Players": [_page("player", "Player", "player"), _page("defenders", "Defenders", "defenders"),
                _page("kickers", "Kickers", "kickers"), _page("punters", "Punters", "punters"),
                _page("returners", "Returners", "returners"), _page("ranks", "Where They Rank", "ranks"), _page("compare", "Compare", "compare"),
                _page("explorer", "Explorer", "explorer"), _page("qb", "QB Efficiency", "qb-efficiency"),
                _page("roster", "All Players", "roster")],
    "Teams": [_page("teams", "Teams", "teams"), _page("season", "Season", "season"),
              _page("games", "Games", "games"), _page("matchup", "Matchups", "matchups"),
              _page("draft", "Draft", "draft")],
    "Models": [_page("awards", "Award Races", "awards"), _page("projections", "Projections", "projections"),
               _page("methods", "Methods", "methods")],
    "Studio": [_page("studio", "Studio", "studio")],
}
page = st.navigation(pages, position="hidden")
if page.title != "Home":  # so bookmarks, history and open tabs can be told apart
    st.set_page_config(page_title=f"{page.title} · Gridiron Warehouse")

status = warehouse.snapshot_status() if warehouse.SOURCE == "snapshot" else None
loaded = status is None or status.manifest is not None
ui.top_bar(pages, page, warehouse.data_state() if loaded else "")
if status is not None:
    if status.manifest is None:
        st.error("This week's data couldn't be downloaded, and this server has no earlier copy to "
                 "show. Please try again in a few minutes.")
        ui.footer(warehouse.data_date())
        st.stop()
    if status.error:
        st.warning(f"The latest data couldn't be downloaded, so this is the last good copy, exported "
                   f"{warehouse.stamp(status.manifest['exported_at'])} (through week {status.manifest['week']}).")

# drawn before the page because nothing can be drawn after a page's st.stop();
# the theme's CSS moves it below the page's content
ui.footer(warehouse.data_date())
try:
    with warehouse.PAGES_AT_ONCE:
        ui.arrive(page.title)
        page.run()
except warehouse.DataUnavailable:
    st.error("The data for this page couldn't be downloaded right now. Pages already loaded still work; "
             "please try this one again in a few minutes.")
finally:
    warehouse.give_back_memory(every=10)
