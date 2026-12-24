"""Gridiron Warehouse dashboard: one entry point, one theme, a page per view.

    uv run streamlit run dashboard/app.py
"""

import streamlit as st

import components as ui
import theme  # noqa: F401  registers the chart theme

st.set_page_config(page_title="Gridiron Warehouse", layout="wide")
ui.apply_theme()

pages = {
    "Gridiron": [
        st.Page("views/home.py", title="Home", url_path="home", default=True),
        st.Page("views/search.py", title="Search", url_path="search"),
        st.Page("views/teams.py", title="Teams", url_path="teams"),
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
st.navigation(pages, position="top").run()
