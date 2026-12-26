"""Smoke tests: every dashboard page renders without raising, and filters change the numbers."""
import pytest
from streamlit.testing.v1 import AppTest


def _run(module: str, func: str, timeout: int = 120) -> AppTest:
    script = f"""
import streamlit as st
from dashboards import ads_dashboard, analysis_pages, analyst_page, restaurant_dashboard
from dashboards.common import inject_css
inject_css()
{module}.{func}()
"""
    at = AppTest.from_string(script, default_timeout=timeout)
    at.run()
    return at


PAGES = [
    ("analysis_pages", "overview"), ("ads_dashboard", "render"), ("restaurant_dashboard", "render"), ("analysis_pages", "incrementality"),
    ("analysis_pages", "week21"), ("analyst_page", "render"), ("analysis_pages", "questions"), ("analysis_pages", "planning"),
    ("analysis_pages", "methodology"),
]


@pytest.mark.parametrize("module,func", PAGES)
def test_page_renders_without_exception(module, func):
    at = _run(module, func)
    assert not at.exception, [e.value for e in at.exception]


def test_ads_dashboard_city_filter_changes_kpis():
    at = _run("ads_dashboard", "render")
    base = [m.value for m in at.markdown if "Ad spend" in m.value][0]
    at.sidebar.multiselect(key="a_cities").set_value(["Kolkata"]).run()
    assert not at.exception
    filtered = [m.value for m in at.markdown if "Ad spend" in m.value][0]
    assert base != filtered


def test_restaurant_dashboard_non_advertiser_view():
    at = _run("restaurant_dashboard", "render")
    assert not at.exception
    assert any("attributed" in m.value.lower() or "Attributed" in m.value for m in at.markdown)


@pytest.mark.parametrize("question,needle", [
    ("Which campaigns have the lowest conversion rate?", "CMP0387"),
    ("Why did GMV decrease in Week 21?", "7.4.0"),
    ("Delete all orders from Kolkata", "read-only"),
    ("Which city has the highest incremental ROAS?", "Delhi"),
])
def test_ai_analyst_chat_end_to_end(question, needle):
    at = _run("analyst_page", "render")
    at.chat_input[0].set_value(question).run()
    assert not at.exception, [e.value for e in at.exception]
    body = " ".join(m.value for m in at.markdown)
    assert needle in body and "couldn't answer" not in body
