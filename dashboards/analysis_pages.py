"""Analysis pages: executive overview, incrementality (M3), week-21 root cause (M4), planning bonus, answer table (M2), methodology."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboards.common import AMBER, GREY, INDIGO, RED, SLATE, TEAL, callout, inr, kpi_row, page_header, pct, q, style_fig, summary

DOCS = Path(__file__).resolve().parent.parent / "docs"


# ----------------------------------------------------------------------------------------------------- overview
def overview() -> None:
    page_header("Tomato Boost: is advertising actually incremental?",
                "Executive summary · 6 Apr - 4 Oct 2026 · 9 cities · 411 advertisers · 811,935 order attempts · 804,876 Boost clicks")
    s = summary("res_incrementality_summary")
    imp = summary("res_week21_impact")
    kpi_row([
        ("Sales' ROAS claim (naive)", f"{s['naive_roas_full_period']:.2f}x", "attributed revenue / ad spend", "warn"),
        ("Incremental ROAS (causal)", f"{s['incremental_roas_window']:.2f}x", f"95% CI {s['incremental_roas_window_low']:.2f}-{s['incremental_roas_window_high']:.2f}x", "bad"),
        ("Share of credited orders that are truly new", f"{s['incremental_share_of_attributed_orders']:.0%}", f"95% CI {s['incremental_share_low']:.0%}-{s['incremental_share_high']:.0%}"),
        ("Week-21 Kolkata GMV loss", inr(abs(imp['kolkata_wow_change_inr'])), f"{imp['kolkata_wow_change_pct']:.1f}% WoW · Android 7.4.0 UPI bug", "bad"),
    ])
    st.write("")
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("#### What is true")
        st.markdown(f"""
- **Boost works, but far less than claimed.** Orders that follow a Boost click are worth **{s['naive_roas_full_period']:.2f}x** the spend, yet only about **{s['incremental_share_of_attributed_orders']:.0%}** of them are
  incremental. A difference-in-differences on the staggered rollout puts the causal return at **{s['incremental_roas_window']:.2f}x** (≈ ₹{s['incremental_roas_window']:.2f} of extra GMV per ₹1 of spend).
  Restaurants' complaint ("the ads take orders we'd get anyway") is largely right.
- **The estimate is believable:** no differential pre-trends (joint test p = {s['pretrend_joint_p']:.2f}), a placebo launch date shows ≈ 0 effect, and the city-level
  cross-check and the second launch wave (27 Jul) point the same way.
- **The week-21 dip is a bug, not demand.** Kolkata GMV fell {imp['kolkata_wow_change_pct']:.0f}% because Android app 7.4.0 failed {imp['bug_cohort_failure_rate']:.0%} of UPI payments;
  all-India GMV still *rose* {imp['all_india_wow_change_pct']:.1f}% (festival week), hiding it.
- **What to change:** cap and lower CPC bids (high bids buy no more incremental orders), price toward outcomes rather than raw clicks, and stop reporting naive ROAS to restaurants.
""")
    with c2:
        st.markdown("#### Explore")
        st.markdown("""
- **Ads dashboard** - KPIs, campaigns, cities, restaurants, budget, with filters  
- **Restaurant dashboard** - what an advertiser sees (attributed vs incremental)  
- **Incrementality** - DiD, parallel trends, CIs, robustness  
- **Week-21 root cause** - decomposition and proof  
- **AI analyst** - ask anything in plain English (read-only SQL)  
- **Answers to the 15 questions** - with SQL  
- **Planning** - budget optimiser, forecast, anomaly alerts  
""")
    att = q("select * from res_attribution_sensitivity")
    fig = px.bar(att, x=att.window_hours.map(lambda h: f"{h}h"), y="roas", text=att.roas.map(lambda v: f"{v:.2f}x"), title="Naive ROAS depends heavily on the attribution window (last-click)",
                 color_discrete_sequence=[GREY])
    fig.add_hline(y=s["incremental_roas_window"], line_color=RED, line_dash="dot", annotation_text=f"incremental ROAS {s['incremental_roas_window']:.2f}x")
    st.plotly_chart(style_fig(fig, 320), use_container_width=True)


# ----------------------------------------------------------------------------------------------------- incrementality
def incrementality() -> None:
    page_header("Incrementality: does Boost create orders that wouldn't have happened?",
                "Difference-in-differences on the staggered rollout. Correlation (attributed orders) is not causation (incremental orders).")
    s = summary("res_incrementality_summary")
    kpi_row([
        ("Naive ROAS", f"{s['naive_roas_full_period']:.2f}x", "6 months, 24h last-click attribution", "warn"),
        ("Incremental ROAS", f"{s['incremental_roas_window']:.2f}x", f"95% CI {s['incremental_roas_window_low']:.2f}-{s['incremental_roas_window_high']:.2f}", "bad"),
        ("Incremental orders", f"{s['incremental_orders_window']:,.0f}", f"95% CI {s['incremental_orders_window_low']:,.0f}-{s['incremental_orders_window_high']:,.0f} · 1 Jun-26 Jul"),
        ("Incremental revenue", inr(s["incremental_revenue_window_inr"]), f"on {inr(s['window_spend_inr'])} spend"),
        ("Truly incremental share", f"{s['incremental_share_of_attributed_orders']:.0%}", f"of {s['window_attributed_orders']:,.0f} attributed orders"),
    ])
    st.write("")
    with st.expander("How the design works (read this first)", expanded=False):
        st.markdown("""
**Natural experiment.** Boost launched on 1 Jun in Bengaluru, Hyderabad, Pune and Chennai (Wave 1) and on 27 Jul in the other five cities (Wave 2). Between 1 Jun and 26 Jul only Wave 1 can buy Boost.

**Avoiding selection bias.** Restaurants *chose* to buy Boost, so comparing advertisers with non-advertisers would be confounded. Our primary comparison is **Wave-1 advertisers vs Wave-2 advertisers**
(restaurants that also buy Boost, just later). Both groups self-selected the same way; only the timing differs.

**Estimator.** Two-way fixed effects: delivered orders per restaurant-day on a "campaign live" indicator with restaurant and day fixed effects; standard errors clustered by restaurant.
Incremental orders = effect x live restaurant-days; incremental revenue = incremental GMV; incremental ROAS = incremental revenue / ad spend.

**Checks.** Pre-trend event study (joint test), placebo launch date, weather/festival controls, all-restaurant controls, a city-level DiD (net of spill-overs, randomisation inference), leave-one-city-out and the Wave-2 replication.
""")
    c1, c2 = st.columns(2)
    tr = q("select * from res_trends_restaurant_weekly order by week")
    fig = px.line(tr, x="week", y="orders_per_restaurant_day", color="group", markers=True, title="Parallel trends: orders per restaurant-day, advertisers by launch wave")
    fig.add_vrect(x0=8.5, x1=16.5, fillcolor=INDIGO, opacity=0.06, line_width=0, annotation_text="Wave 1 live, Wave 2 not yet")
    fig.update_layout(xaxis_title="Study week (week 9 = 1 Jun)", yaxis_title="orders / restaurant-day")
    c1.plotly_chart(style_fig(fig, 380), use_container_width=True)
    es = q("select * from res_event_study order by week")
    fig = go.Figure()
    fig.add_scatter(x=es.week, y=es.ci_high, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=es.week, y=es.ci_low, mode="lines", fill="tonexty", fillcolor="rgba(99,91,255,.15)", line=dict(width=0), name="95% CI")
    fig.add_scatter(x=es.week, y=es.coef, mode="lines+markers", line=dict(color=INDIGO, width=3), name="Wave-1 minus Wave-2 (vs week 8)")
    fig.add_hline(y=0, line_color=GREY, line_dash="dot")
    fig.add_vline(x=8.5, line_color=RED, line_dash="dash", annotation_text="Boost launch")
    fig.update_layout(title="Event study: difference vs week 8 (pre-trend test p = %.2f)" % s["pretrend_joint_p"], xaxis_title="Study week", yaxis_title="orders / restaurant-day")
    c2.plotly_chart(style_fig(fig, 380), use_container_width=True)
    callout(f"<b>Parallel trends hold.</b> Before launch the two groups move together (all lead coefficients ≈ 0; joint F-test p = {s['pretrend_joint_p']:.2f}; linear pre-trend slope "
            f"{s['pretrend_linear_slope']:+.3f}, p = {s['pretrend_linear_p']:.2f}). The gap opens only after launch and builds as campaigns switch on through 21 Jun - "
            f"a placebo launch on 4 May gives {s['placebo_effect']:+.3f} orders/day (p = {s['placebo_p']:.2f}).")

    est = q("select * from res_did_estimates")
    fig = go.Figure()
    e = est[est.incremental_roas.notna()].copy()
    e["short"] = e.method.str.replace(r"\(PRIMARY\)", "★", regex=True).str.slice(0, 48)
    fig.add_scatter(x=e.incremental_roas, y=e.short, mode="markers", marker=dict(color=INDIGO, size=11),
                    error_x=dict(type="data", symmetric=False, array=e.incremental_roas_high - e.incremental_roas, arrayminus=e.incremental_roas - e.incremental_roas_low, color=INDIGO))
    fig.add_vline(x=s["naive_roas_full_period"], line_color=AMBER, line_dash="dash", annotation_text=f"naive {s['naive_roas_full_period']:.2f}x")
    fig.add_vline(x=1, line_color=RED, line_dash="dot", annotation_text="break-even 1.0x")
    fig.update_layout(title="Incremental ROAS across designs (95% CI) - every design is far below the 3x claim", xaxis_title="incremental ROAS", yaxis_autorange="reversed")
    st.plotly_chart(style_fig(fig, 380), use_container_width=True)
    show = est[["method", "sample", "effect_per_live_day", "ci_low", "ci_high", "p_value", "incr_orders", "incr_revenue_inr", "spend_inr", "incremental_roas", "incremental_roas_low",
                "incremental_roas_high"]].rename(columns={"effect_per_live_day": "effect / unit-day", "incr_orders": "incr. orders", "incr_revenue_inr": "incr. revenue ₹",
                                                         "spend_inr": "spend ₹", "incremental_roas": "iROAS", "incremental_roas_low": "iROAS lo", "incremental_roas_high": "iROAS hi"})
    st.dataframe(show, hide_index=True, use_container_width=True, column_config={"p_value": st.column_config.NumberColumn(format="%.4f")})

    c1, c2 = st.columns(2)
    ct = q("select * from res_trends_city_weekly order by week")
    fig = px.line(ct, x="week", y="orders_per_city_day", color="group", title="City-level cross-check: delivered orders per city-day")
    fig.add_vrect(x0=8.5, x1=16.5, fillcolor=INDIGO, opacity=0.06, line_width=0)
    c1.plotly_chart(style_fig(fig, 340), use_container_width=True)
    pm = q("select * from res_did_permutation")
    fig = px.histogram(pm, x="did_estimate", nbins=30, title="Randomisation inference: all 126 ways to pick 4 'treated' cities", color_discrete_sequence=[GREY])
    act = pm[pm.is_actual].did_estimate.iloc[0]
    fig.add_vline(x=act, line_color=RED, annotation_text=f"actual {act:.1f}")
    c2.plotly_chart(style_fig(fig, 340), use_container_width=True)
    callout(f"<b>Honest uncertainty.</b> The 9-city design is imprecise: effect {s['city_did_effect_orders_per_city_day']:+.1f} orders per city-day (t(8) p = {s['city_did_p_value_t8']:.2f}, "
            f"permutation p = {s['city_did_p_value_permutation']:.2f}). It is consistent with the restaurant-level estimate ({s['city_did_incremental_orders']:,.0f} vs {s['incremental_orders_window']:,.0f} incremental orders) "
            "- i.e. no sign that ads simply shift orders between restaurants - but on its own it would not reject zero. We therefore lead with the restaurant-level design.", "warn")

    seg = q("select * from res_iroas_segments")
    dim = st.selectbox("Incremental ROAS by segment", sorted(seg.dimension.unique()), index=sorted(seg.dimension.unique()).index("cpc_bid_tier"))
    d = seg[seg.dimension == dim].sort_values("incremental_roas")
    fig = go.Figure()
    fig.add_bar(y=d.segment, x=d.naive_roas, orientation="h", name="naive ROAS", marker_color="#D6DCE5")
    fig.add_bar(y=d.segment, x=d.incremental_roas, orientation="h", name="incremental ROAS", marker_color=INDIGO,
                error_x=dict(type="data", symmetric=False, array=d.incremental_roas_high - d.incremental_roas, arrayminus=d.incremental_roas - d.incremental_roas_low))
    fig.update_layout(barmode="group", title=f"Naive vs incremental ROAS by {dim}")
    st.plotly_chart(style_fig(fig, 90 + 45 * len(d)), use_container_width=True)
    st.caption("Segment estimates are exploratory (pooled TWFE with one effect per segment); intervals overlap for most dimensions. Bid tier and rating tier are the clearest differences.")

    st.markdown("#### Assumptions, limits and alternative explanations")
    st.markdown("""
- **Parallel trends** is untestable after launch; we support it with the pre-period (flat), a placebo, and consistency across designs. A Wave-2-specific shock in June/July would bias the estimate.
- **Self-selection:** Wave-1 and Wave-2 advertisers are similar in kind, but not randomised. Restaurants that started early could be systematically different in how they respond.
- **Short window:** the clean comparison is 8 weeks (1 Jun - 26 Jul); campaigns start between 1 and 21 Jun, so early weeks are partially treated. We extrapolate to the full six months with the pooled model (0.68x) - which assumes a stable effect.
- **Spill-overs / cannibalisation:** if ads take orders from non-advertisers, restaurant-level estimates overstate the platform's gain. The city-level cross-check shows no sign of large spill-overs, but is imprecise.
- **Attribution window** changes naive ROAS from 0.8x (6h) to 3.8x (7 days); it does *not* change the causal estimate.
- **GMV, not profit:** incremental ROAS is revenue per rupee. A restaurant earning a 25% contribution margin needs incremental ROAS > 4x to break even on ad cost alone - Boost is far from that.
""")


# ----------------------------------------------------------------------------------------------------- week 21
def week21() -> None:
    page_header("Week 21 root cause: why did Kolkata GMV fall?", "Week 21 = 24-30 Aug 2026 (week 1 starts Mon 6 Apr). All numbers come from SQL on the warehouse.")
    imp = summary("res_week21_impact")
    kpi_row([
        ("Kolkata GMV, week 21", inr(imp["kolkata_gmv_week21"]), f"vs {inr(imp['kolkata_gmv_week20'])} in week 20", "bad"),
        ("Change vs week 20", f"{imp['kolkata_wow_change_pct']:.1f}%", inr(imp["kolkata_wow_change_inr"]), "bad"),
        ("Android 7.4.0 UPI failure rate", f"{imp['bug_cohort_failure_rate']:.1%}", f"{imp['bug_cohort_failed']:.0f} of {imp['bug_cohort_attempts']:.0f} attempts vs {imp['baseline_android_upi_failure_rate']:.1%} normal", "bad"),
        ("GMV lost to the bug", inr(imp["lost_gmv_bug_cohort_inr"]), f"{imp['lost_gmv_share_of_baseline_pct']:.1f}% of a normal Kolkata week"),
        ("All-India GMV, week 21 vs 20", f"{imp['all_india_wow_change_pct']:+.1f}%", "the dip is invisible nationally", "warn"),
    ])
    st.write("")
    bc = q("select * from res_week21_by_city order by wow_change_pct")
    c1, c2 = st.columns(2)
    fig = px.bar(bc, x="city", y="wow_change_pct", title="Step 1 - Where? GMV change, week 21 vs week 20 (%)", color=bc.city.eq("Kolkata").map({True: RED, False: GREY}), color_discrete_map="identity",
                 text=bc.wow_change_pct.map(lambda v: f"{v:+.1f}%"))
    fig.update_layout(showlegend=False, yaxis_title="%")
    c1.plotly_chart(style_fig(fig, 360), use_container_width=True)
    dec = q("select * from res_week21_decomposition where baseline = 'week 20'")
    dd = dec[dec.factor != "TOTAL GMV CHANGE"]
    fig = go.Figure(go.Waterfall(x=list(dd.factor) + ["Total change"], y=list(dd.gmv_impact_inr) + [0], measure=["relative"] * len(dd) + ["total"],
                                 decreasing=dict(marker=dict(color=RED)), increasing=dict(marker=dict(color=TEAL)), totals=dict(marker=dict(color=INDIGO)),
                                 text=[f"{v / 1e3:+,.0f}K" for v in dd.gmv_impact_inr] + [""]))
    fig.update_layout(title="Step 2 - What? GMV = traffic × conversion × AOV (₹ impact, Kolkata)", yaxis_title="₹")
    c2.plotly_chart(style_fig(fig, 360), use_container_width=True)
    callout("<b>Traffic, order-attempt rate and basket size barely moved.</b> Payment success fell from 95% to 78%: customers tried to order but the payment failed. "
            "Conversion (delivered orders per session) fell ~18%, essentially all of it from payments.")

    c1, c2 = st.columns(2)
    seg = q("""select platform || ' ' || app_version as cohort, payment_method, sum(attempts) attempts, sum(failed) failed, sum(failed)*1.0/sum(attempts) failure_rate
               from res_week21_segments where in_week21 group by 1,2""")
    pv = seg.pivot(index="cohort", columns="payment_method", values="failure_rate")
    fig = px.imshow(pv, text_auto=".0%", color_continuous_scale=["#F6F9FC", "#FFB3C0", "#DF1B41"], aspect="auto", title="Step 3 - Who? Kolkata payment failure rate, week 21, by app version × payment method")
    c1.plotly_chart(style_fig(fig, 360), use_container_width=True)
    ver = q("select * from res_week21_app_versions")
    fig = px.area(ver, x="date", y="sessions", color="app_version", title="Kolkata Android sessions by app version (7.4.0 staged rollout, hotfixed by 7.4.1)")
    c2.plotly_chart(style_fig(fig, 360), use_container_width=True)

    d = q("select * from res_week21_daily order by date")
    fig = go.Figure()
    fig.add_bar(x=d.date, y=d.gmv_inr, name="GMV (₹)", marker_color="#C9CFFF")
    fig.add_scatter(x=d.date, y=d.payment_failure_rate, name="Payment failure rate", yaxis="y2", line=dict(color=RED, width=3))
    fig.add_scatter(x=d.date, y=d.rain_mm / d.rain_mm.max(), name="Rain (scaled)", yaxis="y2", line=dict(color=TEAL, dash="dot"))
    fig.update_layout(title="Step 4 - When? Kolkata daily GMV vs payment failure rate (and rain)", yaxis=dict(title="GMV ₹"),
                      yaxis2=dict(overlaying="y", side="right", tickformat=".0%", showgrid=False, title="rate / scaled rain"))
    st.plotly_chart(style_fig(fig, 380), use_container_width=True)
    st.markdown("#### What we ruled out")
    rain = q("select * from res_week21_rain_test")
    st.markdown(f"""
- **Rain:** Kolkata had {imp['kolkata_rain_mm_week21']:.0f} mm in week 21 (typical {imp['kolkata_rain_mm_baseline_week_avg']:.0f} mm). Across all cities, rain is associated with *more* sessions
  ({rain.iloc[1].coef_per_mm_rain:+.2f} per mm) and order attempts ({rain.iloc[0].coef_per_mm_rain:+.2f} per mm), and Kolkata's sessions ({imp['kolkata_sessions_week21']:,.0f} vs {imp['kolkata_sessions_baseline_avg']:,.0f}) and
  attempts ({imp['kolkata_attempts_week21']:,.0f} vs {imp['kolkata_attempts_baseline_avg']:,.0f}) were flat. Rain is a coincidence, not the cause.
- **Festivals:** no Kolkata festival that week; Raksha Bandhan (28 Aug) *lifted* other cities, which is why all-India GMV rose {imp['all_india_wow_change_pct']:.1f}%.
- **Boost ads:** the dip is a payments failure on organic orders; ad traffic is not involved.
- **Demand / traffic / basket size:** sessions {imp['kolkata_sessions_week21'] / imp['kolkata_sessions_baseline_avg'] - 1:+.1%}, attempts {imp['kolkata_attempts_week21'] / imp['kolkata_attempts_baseline_avg'] - 1:+.1%} vs the 4-week baseline.
""")
    callout(f"<b>Sizing.</b> Excess failures on Android 7.4.0 UPI ({imp['excess_failed_orders']:.0f} orders above the {imp['baseline_android_upi_failure_rate']:.1%} norm) cost about <b>{inr(imp['lost_gmv_bug_cohort_inr'])}</b> of GMV "
            f"(cross-check from national share: {inr(imp['lost_gmv_vs_national_share_inr'])}). Fix: roll back / hotfix and add a payment-success canary alert (the anomaly page would have fired on 24 Aug).")
    st.markdown("#### Supporting SQL")
    st.code("""-- failure rate by cohort in Kolkata, week 21
SELECT platform, app_version, payment_method, COUNT(*) AS attempts,
       COUNT(*) FILTER (WHERE status = 'payment_failed') AS failed,
       COUNT(*) FILTER (WHERE status = 'payment_failed') * 1.0 / COUNT(*) AS failure_rate
FROM mart_orders WHERE city = 'Kolkata' AND week = 21
GROUP BY ALL ORDER BY failure_rate DESC LIMIT 5;""", language="sql")


# ----------------------------------------------------------------------------------------------------- planning
def planning() -> None:
    page_header("Planning: budget optimiser, forecast and anomaly alerts", "Bonus analyses built on the same warehouse and results tables.")
    t1, t2, t3 = st.tabs(["Budget optimiser", "GMV forecast", "Anomaly alerts"])
    with t1:
        bo = q("select * from res_budget_optimizer")
        dim = st.radio("Reallocate across", ["cpc_bid_tier", "city", "objective"], horizontal=True, format_func=lambda x: {"cpc_bid_tier": "CPC-bid tier", "city": "City", "objective": "Objective"}[x])
        d = bo[bo.dimension == dim].sort_values("shrunk_iroas", ascending=False)
        p = d.heterogeneity_p.iloc[0]
        if p > 0.10:
            callout(f"<b>No move recommended.</b> The incremental-ROAS differences across {dim.replace('_', ' ')} segments are not statistically distinguishable (Cochran Q p = {p:.2f}). "
                    "Reallocating on noise would add risk without expected gain.", "warn")
        else:
            gain = d.expected_incr_revenue_after_inr.sum() - d.expected_incr_revenue_before_inr.sum()
            callout(f"<b>Recommendation (differences are significant, p = {p:.3f}):</b> move spend from the lowest to the highest incremental-ROAS tiers. Total spend is unchanged; "
                    f"expected incremental GMV change ≈ <b>{inr(gain)}</b> (assumes constant marginal return up to ±30% - validate with a holdout).")
        fig = go.Figure()
        fig.add_bar(x=d.segment, y=d.spend_inr, name="Current spend", marker_color=GREY)
        fig.add_bar(x=d.segment, y=d.recommended_spend_inr, name="Recommended spend", marker_color=INDIGO)
        fig.update_layout(barmode="group", title="Current vs recommended spend (₹)")
        st.plotly_chart(style_fig(fig, 340), use_container_width=True)
        st.dataframe(d[["segment", "spend_inr", "naive_roas", "incremental_roas", "incremental_roas_low", "incremental_roas_high", "shrunk_iroas", "recommendation", "change_pct", "recommended_spend_inr"]],
                     hide_index=True, use_container_width=True)
    with t2:
        fc = q("select * from res_forecast_daily order by date")
        fs = summary("res_forecast_summary")
        hist = fc[fc.kind == "actual"]
        f = fc[fc.kind == "forecast"]
        fig = go.Figure()
        fig.add_scatter(x=hist.date, y=hist.actual_gmv_inr, name="Actual GMV", line=dict(color=SLATE, width=2))
        fig.add_scatter(x=f.date, y=f.hi95, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=f.date, y=f.lo95, mode="lines", fill="tonexty", fillcolor="rgba(99,91,255,.12)", line=dict(width=0), name="95% interval")
        fig.add_scatter(x=f.date, y=f.hi80, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
        fig.add_scatter(x=f.date, y=f.lo80, mode="lines", fill="tonexty", fillcolor="rgba(99,91,255,.25)", line=dict(width=0), name="80% interval")
        fig.add_scatter(x=f.date, y=f.forecast_gmv_inr, name="Forecast", line=dict(color=INDIGO, width=3))
        fig.update_layout(title="All-India daily GMV: actual and 28-day forecast", yaxis_title="₹")
        st.plotly_chart(style_fig(fig, 400), use_container_width=True)
        kpi_row([("Next 28 days GMV", inr(fs["forecast_total_next_28d_gmv_inr"]), f"95%: {inr(fs['forecast_total_lo95'])} - {inr(fs['forecast_total_hi95'])}"),
                 ("Backtest MAPE (last 28d)", f"{fs['backtest_mape_last28d']:.1%}", "trained on earlier data only"),
                 ("95% interval coverage", f"{fs['backtest_coverage_95']:.0%}", "target 95% - slightly optimistic"),
                 ("Trend", f"{fs['trend_pct_per_week']:+.2f}%/week", "log-linear + weekday + festival")])
        st.caption("Model: OLS on log daily GMV with linear trend, day-of-week and festival dummies; Kolkata's outage days are replaced by their expected value before fitting. Festivals beyond 4 Oct (e.g. Diwali) are unknown and not modelled.")
    with t3:
        al = q("select * from res_anomaly_alerts order by date")
        c1, c2 = st.columns(2)
        cities = c1.multiselect("City", sorted(al.city.unique()), placeholder="All cities")
        mets = c2.multiselect("Metric", sorted(al.metric_label.unique()), placeholder="All metrics")
        if cities:
            al = al[al.city.isin(cities)]
        if mets:
            al = al[al.metric_label.isin(mets)]
        al = al.assign(context=al.festival.fillna("-"), severity=al.robust_z.abs().round(1))
        al["kind"] = np.where(al.festival.notna(), "festival spike (expected)", "INCIDENT")
        st.markdown(f"**{len(al)} alerts** · robust z ≥ 4 vs the same weekday over the previous 6 weeks · festival days are tagged, genuine incidents are flagged")
        st.dataframe(al[["date", "city", "metric_label", "value", "expected", "pct_vs_expected", "severity", "direction", "kind", "context"]].sort_values("severity", ascending=False),
                     hide_index=True, use_container_width=True, height=420)


# ----------------------------------------------------------------------------------------------------- answers
def questions() -> None:
    page_header("Answers to the 15 business questions", "Every answer is produced by the SQL shown, on the same marts the dashboards and the AI analyst use.")
    ans = q("select * from res_answers order by q_id")
    st.dataframe(ans[["q_id", "question", "answer_text"]].rename(columns={"q_id": "#", "question": "Question", "answer_text": "Answer"}), hide_index=True, use_container_width=True, height=560)
    for r in ans.itertuples():
        with st.expander(f"Q{r.q_id}. {r.question}"):
            st.markdown(f"**Answer:** {r.answer_text}")
            st.markdown(f"**Interpretation:** {r.interpretation}")
            if r.definition_note:
                st.markdown(f"**Definition / ambiguity resolved:** {r.definition_note}")
            st.code(r.sql, language="sql")


# ----------------------------------------------------------------------------------------------------- methodology
def methodology() -> None:
    page_header("Methodology, definitions and data quality", "How the model is built and every ambiguity we resolved.")
    tabs = st.tabs(["Metric definitions", "Methodology", "Data dictionary", "Data quality"])
    for tab, f in zip(tabs[:3], ["metric_definitions.md", "methodology.md", "data_dictionary.md"]):
        with tab:
            p = DOCS / f
            st.markdown(p.read_text(encoding="utf-8") if p.exists() else f"_{f} not found_")
    with tabs[3]:
        st.markdown("""
| Issue found in the export | Rows | Treatment |
|---|---|---|
| Duplicate `order_id` rows (1,195 exact repeats + 5 that differ only by a NULL `customer_id`) | 1,200 | Removed; keep the row with a customer id |
| City aliases in orders (Bangalore, Bombay, Calcutta, New Delhi) | 369 | Mapped to Bengaluru / Mumbai / Kolkata / Delhi |
| Orders with NULL `customer_id` | ~397 | Kept for GMV; cannot be attributed to a click |
| Clicks logged 1-3 days before the campaign `start_date` | 368 | Kept (restaurants were charged); flagged |
| Campaign-days where spend exceeds the daily budget (up to 1.8x) | 1,408 | Kept; reported as budget overshoot |
| Impressions rows before campaign `start_date` | 271 | Kept |
| Android 7.4.0 / 7.4.1 appear only in Kolkata, 24-30 Aug | 1,747 orders | The planted release (root cause of week 21) |
""")
        tests = q("select count(*) n from mart_orders").iloc[0, 0]
        st.caption(f"The warehouse build runs 64 dbt-style tests (unique, not-null, relationships, accepted values/ranges, metric sanity) on every build. {tests:,} orders in the final mart.")
