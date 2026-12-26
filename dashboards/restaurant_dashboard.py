"""Dashboard B - restaurant-facing. Plain language, one restaurant at a time, honest about attributed vs incremental."""
from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from dashboards.common import AMBER, GREY, INDIGO, RED, TEAL, callout, inr, kpi_row, page_header, pct, q, style_fig, summary, vline


def _picker():
    st.sidebar.markdown("### Your restaurant")
    cities = q("select city_name from dim_city order by 1").city_name.tolist()
    city = st.sidebar.selectbox("City", cities, index=cities.index("Bengaluru"), key="b_city")
    rs = q(f"""select r.restaurant_id, r.restaurant_name, r.cuisine, r.rating, r.avg_item_price, r.is_advertiser from dim_restaurant r
               join dim_city c using (city_id) where c.city_name = '{city}' order by r.is_advertiser desc, r.restaurant_name""")
    labels = [f"{x.restaurant_name}{'  ● Boost' if x.is_advertiser else ''}" for x in rs.itertuples()]
    pick = st.sidebar.selectbox("Restaurant", labels, key="b_rest", help="● = has run a Boost campaign")
    row = rs.iloc[labels.index(pick)]
    return city, row


def render() -> None:
    page_header("Restaurant dashboard", "How your Boost ads are doing - in plain numbers, and how much of it is genuinely new business.")
    city, r = _picker()
    rid = r.restaurant_id
    st.markdown(f"### {r.restaurant_name}  <span class='pill'>{city} · {r.cuisine} · ★ {r.rating}</span>", unsafe_allow_html=True)

    g = q(f"select coalesce(sum(gmv_inr),0) gmv, count(*) filter (where is_delivered) orders from mart_orders where restaurant_id = '{rid}'").iloc[0]
    ad = q(f"""select sum(spend_inr) spend, sum(clicks) clicks, sum(impressions) imp, sum(attributed_orders) att_orders, sum(attributed_revenue_inr) att_rev,
                      sum(daily_budget_inr) filter (where impressions > 0) budget_days, count(*) filter (where spend_inr > daily_budget_inr) overspend_days,
                      count(*) filter (where impressions > 0) delivery_days, any_value(objective) objective, any_value(cpc_bid_inr) bid, any_value(daily_budget_inr) budget
               from mart_ads_daily where restaurant_id = '{rid}'""").iloc[0]
    s = summary("res_incrementality_summary")
    share, share_lo, share_hi = s["full_period_incremental_share"], s["full_period_incremental_share_low"], s["full_period_incremental_share_high"]
    k_rev = s["full_period_incremental_revenue_inr"] / s["full_period_attributed_revenue_inr"]
    lo_roas, hi_roas = s["full_period_incremental_roas_low"], s["full_period_incremental_roas_high"]

    if not r.is_advertiser or (ad.spend or 0) == 0:
        kpi_row([("Your GMV (6 months)", inr(g.gmv), f"{int(g.orders):,} delivered orders"), ("Boost spend", "₹0", "no campaigns yet")])
        callout(f"You haven't run Boost. Across all advertisers, Boost brought about <b>₹{s['full_period_incremental_roas']:.2f} of extra sales for every ₹1 spent</b> "
                f"(range ₹{lo_roas:.2f}-₹{hi_roas:.2f}), while attributed (naive) ROAS says ₹{s['naive_roas_full_period']:.2f}. "
                "Only about 1 in 5 orders credited to Boost is truly new business - the rest would likely have come anyway. Start small if you try it.", "warn")
        _trend(rid, None)
        return

    naive = ad.att_rev / ad.spend
    inc_rev = ad.att_rev * k_rev
    kpi_row([
        ("Your GMV (6 months)", inr(g.gmv), f"{int(g.orders):,} delivered orders"),
        ("Boost spend", inr(ad.spend), f"{int(ad.clicks):,} paid clicks · ₹{ad.spend / ad.clicks:.2f} per click"),
        ("Orders from Boost clicks", f"{ad.att_orders:,.0f}", "orders within 24h of a click (attributed)"),
        ("Attributed ROAS", f"{naive:.2f}x", "sales credited to Boost / spend", "warn"),
    ])
    st.write("")
    kpi_row([
        ("Click-through rate", pct(ad.clicks / ad.imp), "clicks / times your ad was shown"),
        ("Conversion rate", pct(ad.att_orders / ad.clicks), "clicks that became orders"),
        ("Cost per order (attributed)", inr(ad.spend / ad.att_orders, False), "ad spend / attributed orders"),
        ("Estimated truly extra sales", inr(inc_rev), f"≈ {share:.0%} of attributed (range {share_lo:.0%}-{share_hi:.0%})", "good"),
    ])
    callout(f"<b>Attributed is not the same as incremental.</b> Boost is credited with {inr(ad.att_rev)} of your sales. Our causal analysis (difference-in-differences across "
            f"launch waves) suggests only about <b>{share:.0%}</b> of credited orders are new business - roughly <b>{inr(inc_rev)}</b> for you. "
            f"Your estimated incremental ROAS is about <b>{inc_rev / ad.spend:.2f}x</b> (portfolio range {lo_roas:.2f}-{hi_roas:.2f}x), not {naive:.2f}x. "
            "These are portfolio-level estimates applied to your numbers; they are not a measurement of your restaurant alone.", "warn")

    _trend(rid, True)

    st.markdown("#### How you compare")
    peers = q(f"""select restaurant_id, sum(clicks)*1.0/nullif(sum(impressions),0) ctr, sum(attributed_orders)*1.0/nullif(sum(clicks),0) cvr,
                         sum(spend_inr)/nullif(sum(attributed_orders),0) cpo, sum(attributed_revenue_inr)/nullif(sum(spend_inr),0) roas,
                         any_value(cpc_bid_inr) bid
                  from mart_ads_daily where city = '{city}' or cuisine = '{r.cuisine}' group by 1""")
    me = peers[peers.restaurant_id == rid].iloc[0]
    pe = peers[peers.restaurant_id != rid]
    comp = [("Click-through rate", me.ctr, pe.ctr.median(), "pct", True), ("Conversion rate", me.cvr, pe.cvr.median(), "pct", True),
            ("Cost per order (₹)", me.cpo, pe.cpo.median(), "inr", False), ("Attributed ROAS", me.roas, pe.roas.median(), "x", True),
            ("CPC bid (₹)", me.bid, pe.bid.median(), "inr", False)]
    fig = go.Figure()
    rel = [(m / p - 1) * 100 for _, m, p, _, _ in comp]
    colors = [TEAL if (v >= 0) == hb else RED for v, (_, _, _, _, hb) in zip(rel, comp)]
    fig.add_bar(x=[c[0] for c in comp], y=rel, marker_color=colors, text=[f"{v:+.0f}%" for v in rel], textposition="outside")
    fig.update_layout(title=f"You vs median of Boost restaurants in {city} or serving {r.cuisine} (% difference)", yaxis_title="% vs peer median")
    st.plotly_chart(style_fig(fig, 320), use_container_width=True)

    st.markdown("#### Recommendations")
    recs = []
    cpo_incr = ad.spend / max(ad.att_orders * share, 1)
    recs.append(f"<b>Know your real cost per extra order.</b> Each attributed order costs you {inr(ad.spend / ad.att_orders, False)} in clicks, but since only ~{share:.0%} are truly extra, "
                f"each <i>new</i> order costs about <b>{inr(cpo_incr, False)}</b>. Boost only pays if your profit per order is above that.")
    if me.bid > pe.bid.median() * 1.05:
        recs.append(f"<b>Lower your CPC bid.</b> You bid ₹{me.bid:.2f} vs a peer median of ₹{pe.bid.median():.2f}. Across advertisers, high bids (> ₹11.4) returned about half "
                    "the incremental sales per rupee of low bids (≤ ₹9.5) - paying more per click did not buy more new orders.")
    util = ad.spend / ad.budget_days if ad.budget_days else 0
    if util < 0.6:
        recs.append(f"<b>Your daily budget (₹{int(ad.budget)}) is not the limit.</b> You used {util:.0%} of it on delivery days, so raising the budget will not add orders; "
                    "improve the ad itself (photo, offer, dish name) instead.")
    if ad.overspend_days > 0:
        recs.append(f"<b>Budget overshoot:</b> on {int(ad.overspend_days)} days your spend exceeded the daily budget (up to ~1.8x). Check your budget cap settings.")
    if me.ctr < pe.ctr.quantile(0.4):
        recs.append("<b>Improve click appeal.</b> Your CTR is in the bottom 40% of peers - refresh the cover photo, lead with a best-seller and add a visible offer.")
    if me.cvr < pe.cvr.quantile(0.4):
        recs.append("<b>Turn clicks into orders.</b> Your conversion rate is in the bottom 40% of peers - review menu prices vs the cuisine average, delivery time and recent ratings.")
    if r.rating <= 4.0:
        recs.append(f"<b>Fix ratings before spending more.</b> Restaurants rated ≤ 4.0 saw about half the incremental lift of 4.1+ restaurants (estimated incremental ROAS ≈ 0.45x vs ≈ 0.8x).")
    if ad.objective == "visibility":
        recs.append("<b>Visibility campaigns</b> deliver similar incremental orders to order-objective campaigns in our data, so judge them on orders, not on impressions.")
    for t in recs:
        st.markdown(f'<div class="callout">{t}</div>', unsafe_allow_html=True)


def _trend(rid: str, advertiser: bool | None) -> None:
    wk = q(f"""select week, min(date) wk_start, sum(gmv_inr) gmv, sum(spend_inr) spend, sum(clicks) clicks, sum(attributed_orders) att_orders, sum(delivered_orders) orders,
                      bool_or(campaign_live) live
               from mart_restaurant_day where restaurant_id = '{rid}' group by 1 order by 1""")
    c1, c2 = st.columns(2)
    f = go.Figure()
    f.add_bar(x=wk.wk_start, y=wk.gmv, name="GMV (₹)", marker_color=INDIGO)
    if advertiser:
        f.add_scatter(x=wk.wk_start, y=wk.spend, name="Boost spend (₹)", line=dict(color=AMBER, width=3))
    f.update_layout(title="Weekly GMV" + (" and Boost spend" if advertiser else ""), yaxis_title="₹")
    c1.plotly_chart(style_fig(f, 320), use_container_width=True)
    f = go.Figure()
    f.add_scatter(x=wk.wk_start, y=wk.orders, name="Delivered orders", line=dict(color=INDIGO, width=3))
    if advertiser:
        f.add_bar(x=wk.wk_start, y=wk.att_orders, name="Orders credited to Boost", marker_color="rgba(0,212,170,.5)")
        first = wk[wk.live].wk_start.min()
        if first is not None and first == first:
            vline(f, first, "Boost starts")
    f.update_layout(title="Weekly orders" + (" - total vs credited to Boost" if advertiser else ""))
    c2.plotly_chart(style_fig(f, 320), use_container_width=True)
    if advertiser:
        st.caption("Orders credited to Boost are a subset of your total orders; the gap between the lines is business that did not come through a Boost click.")
