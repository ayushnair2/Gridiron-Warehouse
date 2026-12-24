"""Gridiron Warehouse dashboard: one entry point, one theme, a page per view.

    uv run streamlit run dashboard/app.py
"""

import streamlit as st

import components as ui
import theme  # noqa: F401  registers the chart theme

st.set_page_config(page_title="Gridiron Warehouse", layout="wide")
ui.apply_theme()

pages = {
    "Players": [
        st.Page("views/explorer.py", title="Explorer", url_path="explorer", default=True),
        st.Page("views/player.py", title="Player", url_path="player"),
    ],
    "Models": [
        st.Page("views/projections.py", title="Projections", url_path="projections"),
        st.Page("views/awards.py", title="Award Races", url_path="awards"),
    ],
    "Teams": [
        st.Page("views/team_epa.py", title="Team EPA", url_path="team-epa"),
        st.Page("views/qb.py", title="QB Efficiency", url_path="qb-efficiency"),
        st.Page("views/early_late.py", title="Early vs Late", url_path="early-vs-late"),
    ],
}
st.navigation(pages, position="top").run()
