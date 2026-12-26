"""Tomato Ads analytics platform - Streamlit entrypoint (navigation + shared styling)."""
import streamlit as st

st.set_page_config(page_title="Tomato Ads Analytics", page_icon="🍅", layout="wide", initial_sidebar_state="expanded")

from dashboards import ads_dashboard, analysis_pages, analyst_page, restaurant_dashboard  # noqa: E402
from dashboards.common import inject_css  # noqa: E402

inject_css()

pages = [
    st.Page(analysis_pages.overview, title="Executive summary", icon=":material/space_dashboard:", default=True),
    st.Page(ads_dashboard.render, title="Ads team dashboard", icon=":material/monitoring:", url_path="ads"),
    st.Page(restaurant_dashboard.render, title="Restaurant dashboard", icon=":material/storefront:", url_path="restaurant"),
    st.Page(analysis_pages.incrementality, title="Incrementality", icon=":material/science:", url_path="incrementality"),
    st.Page(analysis_pages.week21, title="Week-21 root cause", icon=":material/troubleshoot:", url_path="week21"),
    st.Page(analyst_page.render, title="AI analyst", icon=":material/smart_toy:", url_path="analyst"),
    st.Page(analysis_pages.questions, title="15 business questions", icon=":material/quiz:", url_path="questions"),
    st.Page(analysis_pages.planning, title="Planning (bonus)", icon=":material/insights:", url_path="planning"),
    st.Page(analysis_pages.methodology, title="Methodology & data quality", icon=":material/menu_book:", url_path="methodology"),
]
nav = st.navigation(pages)
st.sidebar.markdown("---")
st.sidebar.caption("Tomato Ads · India AI Open R2\n\nData: 6 Apr - 4 Oct 2026, 9 cities.\n\nAPI: `POST /api/ask`")
nav.run()
