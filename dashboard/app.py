"""Gridiron Warehouse dashboard: one entry point, one theme, a page per view.

    uv run streamlit run dashboard/app.py        # Snowflake (needs .env and the key)
    GRIDIRON_DATA_SOURCE=snapshot uv run streamlit run dashboard/app.py
                                                 # the published weekly files, no secrets

public_app.py is the same app pinned to the snapshot, for hosting.
"""

import pandas as pd
import streamlit as st

import components as ui
import theme  # noqa: F401  registers the chart theme
import warehouse

st.set_page_config(page_title="Gridiron Warehouse", layout="wide", initial_sidebar_state="collapsed")
ui.apply_theme()

pages = {
    "Gridiron": [
        st.Page("views/home.py", title="Home", url_path="home", default=True),
        st.Page("views/search.py", title="Search", url_path="search"),
        st.Page("views/teams.py", title="Teams", url_path="teams"),
        st.Page("views/games.py", title="Games", url_path="games"),
    ],
    "Players": [
        st.Page("views/player.py", title="Player", url_path="player"),
        st.Page("views/compare.py", title="Compare", url_path="compare"),
        st.Page("views/explorer.py", title="Explorer", url_path="explorer"),
        st.Page("views/qb.py", title="QB Efficiency", url_path="qb-efficiency"),
    ],
    "Models": [
        st.Page("views/awards.py", title="Award Races", url_path="awards"),
        st.Page("views/projections.py", title="Projections", url_path="projections"),
        st.Page("views/methods.py", title="Methods", url_path="methods"),
    ],
}
page = st.navigation(pages, position="hidden")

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
        exported = pd.Timestamp(status.manifest["exported_at"])
        st.warning(f"The latest data couldn't be downloaded, so this is the last good copy, exported "
                   f"{exported:%Y-%m-%d %H:%M} UTC (through week {status.manifest['week']}).")

# drawn before the page because nothing can be drawn after a page's st.stop();
# the theme's CSS moves it below the page's content
ui.footer(warehouse.data_date())
try:
    page.run()
except warehouse.DataUnavailable:
    st.error("The data for this page couldn't be downloaded right now. Pages already loaded still work; "
             "please try this one again in a few minutes.")
