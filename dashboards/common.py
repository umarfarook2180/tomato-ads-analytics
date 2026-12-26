"""Shared Streamlit helpers: data access, formatting, theme, KPI cards."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

from pipeline.db import get_connection

INDIGO = "#635BFF"
SLATE = "#0A2540"
TEAL = "#00D4AA"
AMBER = "#F5A623"
RED = "#DF1B41"
GREY = "#8898AA"
PALETTE = [INDIGO, TEAL, AMBER, "#7A73FF", "#00A3FF", "#FF7A59", "#8898AA", "#32325D"]

pio.templates["tomato"] = go.layout.Template(layout=go.Layout(
    font=dict(family="Inter, -apple-system, Segoe UI, Roboto, sans-serif", color=SLATE, size=13),
    colorway=PALETTE, paper_bgcolor="white", plot_bgcolor="white",
    xaxis=dict(gridcolor="#EEF1F6", zerolinecolor="#EEF1F6", linecolor="#E3E8EE"),
    yaxis=dict(gridcolor="#EEF1F6", zerolinecolor="#EEF1F6", linecolor="#E3E8EE"),
    margin=dict(l=10, r=10, t=50, b=10), title=dict(font=dict(size=15, color=SLATE), x=0.0),
    legend=dict(orientation="h", y=-0.2),
))
pio.templates.default = "tomato"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, [class*="css"], .stMarkdown, .stText {font-family: 'Inter', sans-serif !important;}
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1280px;}
h1 {font-weight: 700; letter-spacing: -0.02em; color: #0A2540; font-size: 1.9rem !important;}
h2, h3 {font-weight: 600; letter-spacing: -0.01em; color: #0A2540;}
[data-testid="stSidebar"] {background: #F6F9FC; border-right: 1px solid #E3E8EE;}
.kpi {background: #fff; border: 1px solid #E3E8EE; border-radius: 12px; padding: 16px 18px; box-shadow: 0 1px 2px rgba(10,37,64,.04); height: 100%;}
.kpi .l {font-size: 12px; font-weight: 500; color: #697386; text-transform: uppercase; letter-spacing: .04em;}
.kpi .v {font-size: 26px; font-weight: 700; color: #0A2540; margin-top: 4px; letter-spacing: -0.02em;}
.kpi .s {font-size: 12px; color: #8898AA; margin-top: 2px;}
.kpi.warn {border-color: #F5A62355; background: #FFFBF2;}
.kpi.good {border-color: #00D4AA55; background: #F2FFFB;}
.kpi.bad {border-color: #DF1B4155; background: #FFF5F7;}
.callout {border-left: 4px solid #635BFF; background: #F6F9FC; padding: 12px 16px; border-radius: 6px; margin: 8px 0 16px 0; color: #32325D; font-size: 14px;}
.callout.warn {border-left-color: #F5A623; background: #FFFBF2;}
.callout.bad {border-left-color: #DF1B41; background: #FFF5F7;}
.pill {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background:#EEF0FF; color:#635BFF;}
.small {font-size: 12px; color: #697386;}
div[data-testid="stMetric"] {background:#fff; border:1px solid #E3E8EE; border-radius:12px; padding:12px 16px;}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def _con():
    return get_connection()


@st.cache_data(show_spinner=False, ttl=3600, max_entries=500)
def q(sql: str) -> pd.DataFrame:
    cur = _con().cursor()
    try:
        return cur.execute(sql).df()
    finally:
        cur.close()


def sql_in(values) -> str:
    return "(" + ", ".join("'" + str(v).replace("'", "''") + "'" for v in values) + ")"


def inr(x: float, short: bool = True) -> str:
    if x is None or pd.isna(x):
        return "-"
    ax = abs(x)
    if short and ax >= 1e7:
        return f"₹{x / 1e7:,.2f} Cr"
    if short and ax >= 1e5:
        return f"₹{x / 1e5:,.2f} L"
    return f"₹{x:,.0f}"


def pct(x: float, d: int = 2) -> str:
    return "-" if x is None or pd.isna(x) else f"{x * 100:.{d}f}%"


def kpi(label: str, value: str, sub: str = "", tone: str = "") -> str:
    return f'<div class="kpi {tone}"><div class="l">{label}</div><div class="v">{value}</div><div class="s">{sub}</div></div>'


def kpi_row(items: list[tuple]) -> None:
    cols = st.columns(len(items))
    for c, it in zip(cols, items):
        c.markdown(kpi(*it), unsafe_allow_html=True)


def callout(text: str, tone: str = "") -> None:
    st.markdown(f'<div class="callout {tone}">{text}</div>', unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "") -> None:
    st.markdown(f"# {title}")
    if subtitle:
        st.markdown(f'<div class="small" style="margin-top:-10px;margin-bottom:14px">{subtitle}</div>', unsafe_allow_html=True)


def summary(table: str) -> dict:
    df = q(f"select metric, value from {table}")
    return dict(zip(df.metric, df.value))


def style_fig(fig, height: int = 360):
    fig.update_layout(height=height)
    return fig


def vline(fig, x, text: str = "", color: str = GREY, dash: str = "dot") -> None:
    """Vertical marker that also works on date axes (plotly's add_vline annotation cannot average datetimes)."""
    fig.add_shape(type="line", x0=x, x1=x, xref="x", y0=0, y1=1, yref="paper", line=dict(color=color, dash=dash, width=1.5))
    if text:
        fig.add_annotation(x=x, y=1, xref="x", yref="paper", text=text, showarrow=False, yanchor="bottom", font=dict(size=11, color=color))


def vspan(fig, x0, x1, text: str = "", color: str = RED, opacity: float = 0.08) -> None:
    fig.add_shape(type="rect", x0=x0, x1=x1, xref="x", y0=0, y1=1, yref="paper", fillcolor=color, opacity=opacity, line_width=0, layer="below")
    if text:
        fig.add_annotation(x=x0, y=1, xref="x", yref="paper", text=text, showarrow=False, yanchor="bottom", xanchor="left", font=dict(size=11, color=color))
