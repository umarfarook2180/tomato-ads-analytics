"""Dashboard A - Ads team. Operational view with filters for date, city, restaurant and campaign."""
from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboards.common import (AMBER, GREY, INDIGO, RED, SLATE, TEAL, callout, inr, kpi_row, page_header, pct, q, sql_in,
                               style_fig, summary, vspan)

D0, D1 = dt.date(2026, 4, 6), dt.date(2026, 10, 4)
PCT = st.column_config.NumberColumn(format="percent")
MONEY = st.column_config.NumberColumn(format="%.0f")


def _filters():
    st.sidebar.markdown("### Filters")
    rng = st.sidebar.date_input("Date range", (D0, D1), min_value=D0, max_value=D1, key="a_dates")
    start, end = (rng[0], rng[1]) if isinstance(rng, (tuple, list)) and len(rng) == 2 else (D0, D1)
    cities_all = q("select city_name from dim_city order by 1").city_name.tolist()
    cities = st.sidebar.multiselect("City", cities_all, default=[], placeholder="All cities", key="a_cities")
    cdf = q(f"select restaurant_id, restaurant_name, city from mart_ads_daily group by all order by 2")
    if cities:
        cdf = cdf[cdf.city.isin(cities)]
    rest_opts = ["All restaurants"] + [f"{r.restaurant_name} ({r.restaurant_id})" for r in cdf.itertuples()]
    rest = st.sidebar.selectbox("Restaurant", rest_opts, key="a_rest")
    rest_id = None if rest == "All restaurants" else rest.rsplit("(", 1)[1].rstrip(")")
    camps = q("select campaign_id, restaurant_id, city from mart_ads_daily group by all order by 1")
    if cities:
        camps = camps[camps.city.isin(cities)]
    if rest_id:
        camps = camps[camps.restaurant_id == rest_id]
    camp = st.sidebar.selectbox("Campaign", ["All campaigns"] + camps.campaign_id.tolist(), key="a_camp")
    camp_id = None if camp == "All campaigns" else camp
    return start, end, cities, rest_id, camp_id


def _where_ads(start, end, cities, rest_id, camp_id) -> str:
    w = [f"date between DATE '{start}' and DATE '{end}'"]
    if cities:
        w.append(f"city in {sql_in(cities)}")
    if rest_id:
        w.append(f"restaurant_id = '{rest_id}'")
    if camp_id:
        w.append(f"campaign_id = '{camp_id}'")
    return " and ".join(w)


def _where_orders(start, end, cities, rest_id, camp_id) -> str:
    w = [f"order_date between DATE '{start}' and DATE '{end}'"]
    if cities:
        w.append(f"city in {sql_in(cities)}")
    if rest_id:
        w.append(f"restaurant_id = '{rest_id}'")
    if camp_id:
        w.append(f"restaurant_id = (select restaurant_id from dim_campaign where campaign_id = '{camp_id}')")
    return " and ".join(w)


def render() -> None:
    page_header("Ads team dashboard", "Boost performance across 9 cities, 411 advertisers and 6 months. Attributed metrics are shown next to causal (incremental) estimates.")
    start, end, cities, rest_id, camp_id = _filters()
    wa, wo = _where_ads(start, end, cities, rest_id, camp_id), _where_orders(start, end, cities, rest_id, camp_id)

    k = q(f"""select sum(impressions) imp, sum(viewable_impressions) vimp, sum(clicks) clk, sum(spend_inr) spend,
                     sum(attributed_orders) att_orders, sum(attributed_revenue_inr) att_rev,
                     sum(daily_budget_inr) filter (where impressions > 0) budget_days
              from mart_ads_daily where {wa}""").iloc[0]
    gmv = q(f"select coalesce(sum(gmv_inr), 0) gmv, count(*) filter (where is_delivered) orders from mart_orders where {wo}").iloc[0]
    if pd.isna(k.clk) or k.clk == 0:
        callout("No Boost activity matches these filters. Widen the date range or clear a filter.", "warn")
        st.metric("GMV in selection", inr(gmv.gmv))
        return

    # incremental estimates for the selected slice: the 6-month pooled DiD's incremental share applied to the slice's attributed revenue/orders
    s = summary("res_incrementality_summary")
    k_rev = s["full_period_incremental_revenue_inr"] / s["full_period_attributed_revenue_inr"]
    k_lo = s["full_period_incremental_revenue_low"] / s["full_period_attributed_revenue_inr"]
    k_hi = s["full_period_incremental_revenue_high"] / s["full_period_attributed_revenue_inr"]
    naive = k.att_rev / k.spend
    iroas, inc_lo, inc_hi = naive * k_rev, naive * k_lo, naive * k_hi
    inc_orders = k.att_orders * s["full_period_incremental_share"]
    seg = q("select segment as city, incremental_roas, incremental_roas_low, incremental_roas_high, incremental_share from res_iroas_segments where dimension = 'city'")

    kpi_row([
        ("Total GMV", inr(gmv.gmv), f"{int(gmv.orders):,} delivered orders"),
        ("Ad spend", inr(k.spend), f"₹{k.spend / k.clk:,.2f} avg CPC"),
        ("Naive ROAS", f"{naive:.2f}x", "attributed revenue / spend", "warn"),
        ("Incremental ROAS (est.)", f"{iroas:.2f}x", f"95% CI {inc_lo:.2f}-{inc_hi:.2f}x", "good" if iroas >= 1 else "bad"),
        ("Incremental orders (est.)", f"{inc_orders:,.0f}", f"{inc_orders / k.att_orders:.0%} of {k.att_orders:,.0f} attributed"),
    ])
    st.write("")
    kpi_row([
        ("Impressions", f"{k.imp:,.0f}", f"{k.vimp / k.imp:.0%} viewable"),
        ("Clicks", f"{k.clk:,.0f}", ""),
        ("CTR", pct(k.clk / k.imp), "clicks / served impressions"),
        ("Conversion rate", pct(k.att_orders / k.clk), "attributed orders / clicks (24h)"),
        ("Budget utilisation", pct(k.spend / k.budget_days, 0) if k.budget_days else "-", "spend / daily budget on delivery days"),
    ])
    callout("<b>Attributed ≠ incremental.</b> Naive ROAS counts every order that follows a click. The incremental figures apply the causal share from the 6-month "
            f"difference-in-differences ({s['full_period_incremental_share']:.0%} of attributed orders, see the Incrementality page) to this selection: they are portfolio-level estimates "
            "and respond to your filters only through the attributed volume. The headline clean-window estimate (1 Jun-26 Jul) is "
            f"{s['incremental_roas_window']:.2f}x; the 6-month projection is {s['full_period_incremental_roas']:.2f}x.")

    t1, t2, t3, t4, t5, t6 = st.tabs(["Trend", "Campaigns", "Cities", "Restaurants", "Budget", "Week-21 anomaly"])

    with t1:
        wk = q(f"""select week, min(date) wk_start, sum(spend_inr) spend, sum(attributed_revenue_inr) att_rev, sum(clicks)*1.0/nullif(sum(impressions),0) ctr,
                          sum(attributed_orders)*1.0/nullif(sum(clicks),0) cvr, sum(clicks) clicks
                   from mart_ads_daily where {wa} group by 1 order by 1""")
        c1, c2 = st.columns(2)
        f = go.Figure()
        f.add_bar(x=wk.wk_start, y=wk.spend, name="Ad spend", marker_color=INDIGO)
        f.add_scatter(x=wk.wk_start, y=wk.att_rev, name="Attributed revenue", line=dict(color=TEAL, width=3))
        f.update_layout(title="Weekly ad spend vs attributed revenue (₹)", yaxis_title="₹")
        c1.plotly_chart(style_fig(f), use_container_width=True)
        f = go.Figure()
        f.add_scatter(x=wk.wk_start, y=wk.ctr, name="CTR", line=dict(color=INDIGO, width=3))
        f.add_scatter(x=wk.wk_start, y=wk.cvr, name="Conversion rate", line=dict(color=AMBER, width=3), yaxis="y2")
        f.update_layout(title="Weekly CTR and conversion rate", yaxis=dict(tickformat=".1%", title="CTR"),
                        yaxis2=dict(overlaying="y", side="right", tickformat=".1%", title="Conversion", showgrid=False))
        c2.plotly_chart(style_fig(f), use_container_width=True)
        gm = q(f"select order_date d, sum(gmv_inr) gmv from mart_orders where {wo} group by 1 order by 1")
        f = px.area(gm, x="d", y="gmv", title="Daily GMV (₹) in selection")
        f.update_traces(line_color=INDIGO, fillcolor="rgba(99,91,255,.12)")
        st.plotly_chart(style_fig(f, 300), use_container_width=True)

    with t2:
        cp = q(f"""select campaign_id, restaurant_name, city, any_value(objective) objective, any_value(cpc_bid_inr) bid, any_value(daily_budget_inr) budget,
                          sum(impressions) impressions, sum(clicks) clicks, sum(clicks)*1.0/nullif(sum(impressions),0) ctr,
                          sum(attributed_orders)*1.0/nullif(sum(clicks),0) cvr, sum(spend_inr) spend, sum(attributed_revenue_inr) att_rev,
                          sum(attributed_revenue_inr)/nullif(sum(spend_inr),0) roas
                   from mart_ads_daily where {wa} group by 1,2,3 order by spend desc""")
        fig = px.scatter(cp, x="ctr", y="cvr", size="spend", color="roas", hover_name="campaign_id", color_continuous_scale=["#FFE3E8", "#635BFF", "#0A2540"],
                         hover_data=["restaurant_name", "city", "objective"], title="Campaigns: CTR vs conversion rate (bubble = spend, colour = naive ROAS)")
        fig.update_xaxes(tickformat=".1%"); fig.update_yaxes(tickformat=".1%")
        st.plotly_chart(style_fig(fig, 400), use_container_width=True)
        show = cp.rename(columns={"campaign_id": "Campaign", "restaurant_name": "Restaurant", "city": "City", "objective": "Objective", "bid": "CPC bid ₹",
                                  "budget": "Daily budget ₹", "impressions": "Impressions", "clicks": "Clicks", "ctr": "CTR", "cvr": "Conv. rate",
                                  "spend": "Spend ₹", "att_rev": "Attributed rev ₹", "roas": "Naive ROAS"})
        st.dataframe(show, use_container_width=True, hide_index=True, height=360, column_config={
            "CTR": PCT, "Conv. rate": PCT,
            "Spend ₹": MONEY, "Attributed rev ₹": MONEY,
            "Naive ROAS": st.column_config.NumberColumn(format="%.2fx")})
        st.caption("CTR and conversion are shown as percentages; ROAS columns are naive (attributed) values.")

    with t3:
        sc = q(f"""select city, sum(impressions) imp, sum(clicks) clicks, sum(clicks)*1.0/nullif(sum(impressions),0) ctr, sum(attributed_orders)*1.0/nullif(sum(clicks),0) cvr,
                          sum(spend_inr) spend, sum(attributed_revenue_inr)/nullif(sum(spend_inr),0) naive_roas, count(distinct restaurant_id) advertisers
                   from mart_ads_daily where {wa} group by 1""").merge(seg, on="city")
        fig = go.Figure()
        fig.add_bar(x=sc.city, y=sc.naive_roas, name="Naive ROAS (attributed)", marker_color=GREY)
        fig.add_bar(x=sc.city, y=sc.incremental_roas, name="Incremental ROAS (DiD)", marker_color=INDIGO,
                    error_y=dict(type="data", symmetric=False, array=sc.incremental_roas_high - sc.incremental_roas, arrayminus=sc.incremental_roas - sc.incremental_roas_low))
        fig.add_hline(y=1, line_dash="dot", line_color=RED, annotation_text="break-even on GMV (1.0x)")
        fig.update_layout(title="Naive vs incremental ROAS by city (error bars = 95% CI)", barmode="group")
        st.plotly_chart(style_fig(fig, 400), use_container_width=True)
        t = sc.sort_values("spend", ascending=False).rename(columns={"city": "City", "advertisers": "Advertisers", "imp": "Impressions", "clicks": "Clicks", "ctr": "CTR",
                                                                     "cvr": "Conv. rate", "spend": "Spend ₹", "naive_roas": "Naive ROAS", "incremental_roas": "Incremental ROAS",
                                                                     "incremental_roas_low": "iROAS low", "incremental_roas_high": "iROAS high"})
        st.dataframe(t.drop(columns=["incremental_share"]), use_container_width=True, hide_index=True, column_config={
            "CTR": PCT, "Conv. rate": PCT,
            "Spend ₹": MONEY, "Naive ROAS": st.column_config.NumberColumn(format="%.2f"),
            "Incremental ROAS": st.column_config.NumberColumn(format="%.2f"), "iROAS low": st.column_config.NumberColumn(format="%.2f"),
            "iROAS high": st.column_config.NumberColumn(format="%.2f")})
        callout("City differences in incremental ROAS are <b>not statistically distinguishable</b> (heterogeneity test p = 0.66): the confidence intervals overlap. "
                "Don't reallocate budget between cities on these numbers alone.")

    with t4:
        rs = q(f"""select restaurant_name, restaurant_id, city, any_value(cuisine) cuisine, sum(spend_inr) spend, sum(clicks) clicks, sum(clicks)*1.0/nullif(sum(impressions),0) ctr,
                          sum(attributed_orders)*1.0/nullif(sum(clicks),0) cvr, sum(attributed_revenue_inr)/nullif(sum(spend_inr),0) roas
                   from mart_ads_daily where {wa} group by 1,2,3 having sum(spend_inr) > 0""")
        c1, c2 = st.columns(2)
        fig = px.histogram(rs, x="roas", nbins=40, title="Distribution of restaurant-level naive ROAS", color_discrete_sequence=[INDIGO])
        fig.add_vline(x=3, line_dash="dot", line_color=AMBER, annotation_text="3x sales claim")
        c1.plotly_chart(style_fig(fig, 320), use_container_width=True)
        top = rs.sort_values("spend", ascending=False).head(15)
        fig = px.bar(top.iloc[::-1], x="spend", y="restaurant_name", orientation="h", title="Top 15 advertisers by spend (₹)", color_discrete_sequence=[INDIGO])
        c2.plotly_chart(style_fig(fig, 320), use_container_width=True)
        st.dataframe(rs.sort_values("spend", ascending=False).rename(columns={"restaurant_name": "Restaurant", "restaurant_id": "ID", "city": "City", "cuisine": "Cuisine",
                                                                                "spend": "Spend ₹", "clicks": "Clicks", "ctr": "CTR", "cvr": "Conv. rate", "roas": "Naive ROAS"}),
                     use_container_width=True, hide_index=True, height=340, column_config={
            "Spend ₹": MONEY, "CTR": PCT,
            "Conv. rate": PCT, "Naive ROAS": st.column_config.NumberColumn(format="%.2f")})

    with t5:
        bu = q(f"""select campaign_id, any_value(objective) objective, any_value(daily_budget_inr) budget, any_value(restaurant_name) restaurant_name,
                          sum(spend_inr) spend, sum(daily_budget_inr) filter (where impressions > 0) budget_days,
                          count(*) filter (where impressions > 0) delivery_days, count(*) filter (where spend_inr > daily_budget_inr) overspend_days
                   from mart_ads_daily where {wa} group by 1""")
        bu["utilisation"] = bu.spend / bu.budget_days
        c1, c2 = st.columns(2)
        fig = px.histogram(bu, x="utilisation", nbins=30, title="Budget utilisation across campaigns", color_discrete_sequence=[TEAL])
        fig.update_xaxes(tickformat=".0%")
        c1.plotly_chart(style_fig(fig, 320), use_container_width=True)
        g = bu.groupby("budget").agg(spend=("spend", "sum"), budget_days=("budget_days", "sum"), campaigns=("campaign_id", "count")).reset_index()
        g["utilisation"] = g.spend / g.budget_days
        fig = px.bar(g, x=g.budget.astype(str), y="utilisation", text=g.utilisation.map(lambda v: f"{v:.0%}"), title="Utilisation by daily budget tier (₹/day)",
                     color_discrete_sequence=[INDIGO])
        fig.update_yaxes(tickformat=".0%")
        c2.plotly_chart(style_fig(fig, 320), use_container_width=True)
        total_over = int(bu.overspend_days.sum())
        kpi_row([("Avg utilisation", pct(bu.spend.sum() / bu.budget_days.sum(), 0), "all campaigns in selection"),
                 ("Campaign-days over budget", f"{total_over:,}", f"{total_over / max(bu.delivery_days.sum(), 1):.1%} of delivery days (spend > daily budget)", "warn"),
                 ("Campaigns < 60% utilisation", f"{int((bu.utilisation < 0.6).sum())}", "budget not binding: more budget would not be spent")])

    with t6:
        d = q("select date, gmv_inr, payment_failure_rate, rain_mm from res_week21_daily order by date")
        c1, c2 = st.columns(2)
        fig = go.Figure()
        fig.add_bar(x=d.date, y=d.gmv_inr, name="Kolkata GMV (₹)", marker_color=INDIGO)
        vspan(fig, "2026-08-24", "2026-08-30", "Week 21")
        fig.update_layout(title="Kolkata daily GMV, weeks 18-23")
        c1.plotly_chart(style_fig(fig, 330), use_container_width=True)
        fig = go.Figure()
        fig.add_scatter(x=d.date, y=d.payment_failure_rate, name="Payment failure rate", line=dict(color=RED, width=3))
        fig.update_layout(title="Kolkata payment-failure rate", yaxis_tickformat=".0%")
        c2.plotly_chart(style_fig(fig, 330), use_container_width=True)
        imp = summary("res_week21_impact")
        callout(f"Kolkata GMV fell <b>{imp['kolkata_wow_change_pct']:.1f}%</b> (₹{abs(imp['kolkata_wow_change_inr']) / 1e5:,.2f} L) in week 21. Root cause: Android 7.4.0 failed "
                f"<b>{imp['bug_cohort_failure_rate']:.0%}</b> of UPI payments. See the <b>Week-21 root cause</b> page for the full decomposition.", "bad")
