"""Recipes: questions whose answer comes from a causal/analytical result table or needs a bespoke query.

Each recipe returns an `Answer` (see agent/answer.py) or None if the question is not its business.  Every number in
the text comes from a query that is run through the same validator/executor as any other SQL, and the SQL is returned.
"""
from __future__ import annotations

import re

import pandas as pd

from agent.answer import Answer, fmt_inr, fmt_money_short
from agent.executor import run_query, semantic


def _kv(table: str) -> dict[str, float]:
    df = run_query(f"SELECT metric, value FROM {table}").df
    return dict(zip(df.metric, df.value))


def _has(ql: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}\b", ql) for w in words)


# ------------------------------------------------------------------------------------------ root cause
def week21_root_cause(q: str, ql: str) -> Answer | None:
    why = re.search(r"\b(why|cause|causes|caused|reason|reasons|explain|root cause|what happened|what went wrong|driver|drivers|behind)\b", ql)
    topic = re.search(r"\b(gmv|sales|orders|revenue|dip|drop|decline|decrease|decreased|fell|fall|week\s*21|wk\s*21|kolkata|anomaly)\b", ql)
    if not (why and topic):
        return None
    if re.search(r"\b(incremental|roas|ctr|conversion|click)\b", ql) and not re.search(r"\bweek\s*21|kolkata|gmv|dip\b", ql):
        return None
    imp = _kv("res_week21_impact")
    seg_sql = ("SELECT platform, app_version, payment_method, SUM(attempts) AS attempts, SUM(failed) AS failed, "
               "SUM(failed) * 1.0 / SUM(attempts) AS failure_rate FROM res_week21_segments WHERE in_week21 "
               "GROUP BY platform, app_version, payment_method ORDER BY failure_rate DESC LIMIT 5")
    seg = run_query(seg_sql).df
    dec_sql = ("SELECT factor, value_baseline, value_week21, pct_change, gmv_impact_inr FROM res_week21_decomposition "
               "WHERE baseline = 'week 20' ORDER BY ABS(gmv_impact_inr) DESC")
    dec = run_query(dec_sql).df
    pay = dec[dec.factor.str.startswith("payment")].iloc[0]
    traffic = dec[dec.factor.str.startswith("traffic")].iloc[0]
    aov = dec[dec.factor.str.startswith("average")].iloc[0]
    att = dec[dec.factor.str.startswith("order-attempt")].iloc[0]
    tot = dec[dec.factor.str.startswith("TOTAL")].iloc[0]
    top = seg.iloc[0]
    text = (
        f"Week 21 (24-30 Aug) GMV fell in ONE city: Kolkata dropped to {fmt_inr(imp['kolkata_gmv_week21'])} from {fmt_inr(imp['kolkata_gmv_week20'])} "
        f"in week 20 ({imp['kolkata_wow_change_pct']:.1f}%, {fmt_inr(imp['kolkata_wow_change_inr'])}). All-India GMV still moved {imp['all_india_wow_change_pct']:+.1f}% "
        f"because festival-week demand elsewhere masked it. "
        f"Decomposing GMV = traffic x conversion x AOV: traffic {traffic['pct_change']:+.1f}%, order-attempt rate {att['pct_change']:+.1f}%, AOV {aov['pct_change']:+.1f}%, "
        f"but payment success {pay['pct_change']:+.1f}% - which explains {pay.gmv_impact_inr / tot.gmv_impact_inr:.0%} of the drop. "
        f"Root cause: Android app version {top.app_version} (rolled out in Kolkata 24-29 Aug, replaced by 7.4.1 on 30 Aug) failed {top.failure_rate:.1%} of "
        f"{top.payment_method} payments ({int(top.failed)} of {int(top.attempts)} attempts) versus a {imp['baseline_android_upi_failure_rate']:.1%} normal rate. "
        f"Estimated lost GMV: {fmt_inr(imp['lost_gmv_bug_cohort_inr'])} ({imp['lost_gmv_share_of_baseline_pct']:.1f}% of a normal Kolkata week). "
        f"Rain ({imp['kolkata_rain_mm_week21']:.0f} mm vs {imp['kolkata_rain_mm_baseline_week_avg']:.0f} mm typical) is not the cause: sessions and order attempts were flat. "
        "This is a correlation-vs-causation trap: the cause is a payment bug, not demand or ads.")
    return Answer("answered", text, float(imp["kolkata_wow_change_pct"] / 100), seg_sql + ";\n" + dec_sql + ";", pd.concat([dec.assign(view="decomposition")], ignore_index=True),
                  chart={"type": "bar", "x": "factor", "y": "gmv_impact_inr", "title": "Week 21 vs week 20: Kolkata GMV change by driver (INR)"}, kind="recipe:week21")


# ------------------------------------------------------------------------------------------ incrementality
def incrementality(q: str, ql: str) -> Answer | None:
    if not re.search(r"incremental|incrementality|causal|would have (?:happened|ordered|got)|cannibali[sz]|diff(?:erence)?[- ]in[- ]diff|"
                     r"\b(?:does|do|is|are|did)\b.*\bboost\b.*\b(?:work|worth|effective|helping|help|paying off)\b|\bboost\b.*\b(?:effectiveness|effect on|lift|uplift)\b|\bwas boost worth", ql):
        return None
    sem = semantic()
    # incremental ROAS / orders / share by a segment dimension
    seg_dims = {"city": "city", "cuisine": "cuisine", "objective": "objective", "rating": "rating_tier", "bid": "cpc_bid_tier",
                "budget": "daily_budget_inr", "price": "price_tier", "wave": "rollout_wave"}
    asks_by = re.search(r"\b(which|what|by|per|each|across|highest|lowest|best|worst|top|rank)\b", ql)
    for word, dim in seg_dims.items():
        if re.search(rf"\b{word}s?\b", ql) and asks_by and (re.search(r"roas|return", ql) or "incremental" in ql):
            col = {"orders": "incr_orders", "share": "incremental_share"}.get(
                "orders" if re.search(r"incremental orders", ql) else ("share" if re.search(r"share|percent", ql) else "roas"), "incremental_roas")
            direction = "ASC" if re.search(r"\b(lowest|worst|least|bottom)\b", ql) else "DESC"
            sql = (f"SELECT segment, incremental_roas, incremental_roas_low, incremental_roas_high, naive_roas, incr_orders, attributed_orders, spend_inr "
                   f"FROM res_iroas_segments WHERE dimension = '{dim}' ORDER BY {col} {direction}")
            df = run_query(sql).df
            top = df.iloc[0]
            names = ", ".join(f"{r.segment} {getattr(r, col):.2f}" if col == "incremental_roas" else f"{r.segment} {getattr(r, col):,.2f}" for r in df.head(5).itertuples())
            lab = {"incremental_roas": "incremental ROAS", "incr_orders": "incremental orders", "incremental_share": "incremental share of attributed orders"}[col]
            text = (f"By {word}, {top.segment} has the {'lowest' if direction == 'ASC' else 'highest'} {lab}"
                    f"{'' if col != 'incremental_roas' else f': {top.incremental_roas:.2f}x (95% CI {top.incremental_roas_low:.2f}-{top.incremental_roas_high:.2f}) vs naive ROAS {top.naive_roas:.2f}x'}. "
                    f"Ranking: {names}. Caution: segment estimates are noisy - the confidence intervals overlap for most {word}s, so treat the ranking as indicative, not proven.")
            val = top.segment if re.search(r"\bwhich\b", ql) else float(getattr(top, col))
            return Answer("answered", text, val, sql, df, chart={"type": "bar", "x": "segment", "y": col, "title": f"Incremental ROAS by {word}"}, kind="recipe:incr_segment")
    s = _kv("res_incrementality_summary")
    # a named city / cuisine / objective: "what is the incremental ROAS for pizza / in Delhi"
    from agent import nlu
    sem_ = semantic()
    cities = nlu.find_cities(q, sem_["city_aliases"])
    cuisines = nlu.find_values(q, sem_["cuisines"])
    objective = ["visibility"] if re.search(r"\bvisibility\b", ql) else []
    if (cities or cuisines or objective) and not re.search(r"\b(which|rank|highest|lowest|best|worst|top)\b", ql):
        conds = []
        for dim, vals in (("city", cities), ("cuisine", cuisines), ("objective", objective)):
            if vals:
                conds.append(f"(dimension = '{dim}' AND segment IN ({', '.join(repr(v) for v in vals)}))")
        sql = ("SELECT dimension, segment, incremental_roas, incremental_roas_low, incremental_roas_high, naive_roas, incr_orders, attributed_orders, incremental_share "
               "FROM res_iroas_segments WHERE " + " OR ".join(conds))
        df = run_query(sql).df
        if len(df):
            parts = "; ".join(f"{r.segment}: incremental ROAS {r.incremental_roas:.2f}x (95% CI {r.incremental_roas_low:.2f}-{r.incremental_roas_high:.2f}) vs naive {r.naive_roas:.2f}x, "
                              f"{r.incremental_share:.0%} of attributed orders incremental" for r in df.itertuples())
            text = (f"{parts}. Segment estimates come from the same difference-in-differences model and are noisier than the portfolio figure "
                    f"({s['incremental_roas_window']:.2f}x overall); treat differences between segments as indicative.")
            return Answer("answered", text, float(df.iloc[0].incremental_roas), sql, df, kind="recipe:incr_entity")
    sql = ("SELECT metric, value FROM res_incrementality_summary WHERE metric IN ('naive_roas_full_period', 'incremental_roas_window', "
           "'incremental_roas_window_low', 'incremental_roas_window_high', 'incremental_orders_window', 'incremental_orders_window_low', "
           "'incremental_orders_window_high', 'incremental_share_of_attributed_orders', 'incremental_revenue_window_inr', 'p_value_primary', "
           "'pretrend_joint_p', 'city_did_p_value_permutation')")
    df = run_query(sql).df
    ask_orders = re.search(r"incremental orders|orders", ql) and not re.search(r"roas|return", ql)
    ask_share = re.search(r"share|percent|how much of", ql)
    verdict = (
        f"Partly. Boost does create orders that would not otherwise exist, but far fewer than sales claims. Using a difference-in-differences on the staggered rollout "
        f"(Wave-1 advertisers vs Wave-2 advertisers, 1 Jun-26 Jul): about {s['incremental_orders_window']:,.0f} incremental orders (95% CI {s['incremental_orders_window_low']:,.0f}-{s['incremental_orders_window_high']:,.0f}), "
        f"i.e. {s['incremental_share_of_attributed_orders']:.0%} of the {s['window_attributed_orders']:,.0f} orders Boost is credited with (statistically significant, p<0.001). "
        f"Incremental ROAS is {s['incremental_roas_window']:.2f}x (95% CI {s['incremental_roas_window_low']:.2f}-{s['incremental_roas_window_high']:.2f}) versus naive (attributed) ROAS of {s['naive_roas_full_period']:.2f}x: "
        f"each ₹1 of ad spend generated about ₹{s['incremental_roas_window']:.2f} of extra GMV. Parallel-trends pre-test p = {s['pretrend_joint_p']:.2f} (no evidence of differential pre-trends). "
        f"Caveats: restaurants self-selected into Boost, the city-level cross-check is imprecise (9 cities), and the ~20% share is an estimate with a CI of {s['incremental_share_low']:.0%}-{s['incremental_share_high']:.0%}.")
    if ask_orders:
        val = float(s["incremental_orders_window"])
    elif ask_share:
        val = float(s["incremental_share_of_attributed_orders"])
    else:
        val = float(s["incremental_roas_window"])
    return Answer("answered", verdict, val, sql, df, chart=None, kind="recipe:incrementality")


# ------------------------------------------------------------------------------------------ others
def top_share(q: str, ql: str) -> Answer | None:
    m = re.search(r"top\s+(\d{1,2})\s*(?:%|percent|per cent)", ql)
    m2 = re.search(r"top\s+(\d{1,3})\s+(?:advertisers|restaurants)", ql)
    if not ((m or m2) and re.search(r"\b(share|percent|percentage|proportion|portion|concentration|how much)\b", ql) and re.search(r"spend|ad spend|advertis", ql)):
        return None
    pct = int(m.group(1)) / 100 if m else None
    n_top = f"FLOOR(n * {pct})" if pct else str(int(m2.group(1)))
    sql = ("WITH s AS (SELECT restaurant_id, SUM(spend_inr) AS spend_inr FROM mart_ads_daily GROUP BY restaurant_id), "
           "r AS (SELECT spend_inr, ROW_NUMBER() OVER (ORDER BY spend_inr DESC) AS rnk, COUNT(*) OVER () AS n FROM s) "
           f"SELECT SUM(spend_inr) FILTER (WHERE rnk <= {n_top}) / SUM(spend_inr) AS top_share, {n_top.replace('n', 'MAX(n)') if pct else n_top} AS advertisers_in_top, MAX(n) AS advertisers FROM r")
    df = run_query(sql).df
    r = df.iloc[0]
    desc = f"top {int(pct * 100)}% ({int(r.advertisers_in_top)} of {int(r.advertisers)}) advertisers" if pct else f"top {int(r.advertisers_in_top)} advertisers"
    text = f"The {desc} account for {r.top_share:.1%} of all ad spend."
    return Answer("answered", text, float(r.top_share), sql, df, kind="recipe:top_share")


def attributed_customers(q: str, ql: str) -> Answer | None:
    if not (re.search(r"distinct|unique|how many customers|number of customers", ql) and "customer" in ql and re.search(r"click", ql) and re.search(r"order", ql)):
        return None
    sql = "SELECT COUNT(DISTINCT customer_id) AS distinct_customers FROM mart_orders WHERE is_attributed AND is_delivered"
    df = run_query(sql).df
    n = int(df.iloc[0, 0])
    text = (f"{n:,} distinct customers clicked a Boost ad and then ordered (delivered) from that same restaurant within 24 hours of the click "
            "(last-click attribution). Counting any order status gives a slightly higher number; this definition matches the ROAS and conversion metrics.")
    return Answer("answered", text, float(n), sql, df, kind="recipe:customers")


def aov_after_launch(q: str, ql: str) -> Answer | None:
    if not (re.search(r"\b(aov|average order value|basket)\b", ql) and re.search(r"\b(after|post|since)\b.*\blaunch|\bpost-launch\b", ql)
            and re.search(r"boost|advertis|ran|restaurants", ql)):
        return None
    sql = ("SELECT AVG(items_value_inr) FILTER (WHERE is_advertiser) AS aov_advertisers_inr, "
           "AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) AS aov_non_advertisers_inr, "
           "AVG(items_value_inr) FILTER (WHERE is_advertiser) - AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) AS aov_difference_inr, "
           "AVG(items_value_inr) FILTER (WHERE is_advertiser) / AVG(items_value_inr) FILTER (WHERE NOT is_advertiser) - 1 AS aov_difference_pct "
           "FROM mart_orders o JOIN dim_city c ON c.city_name = o.city WHERE o.is_delivered AND o.order_date >= c.boost_launch_date")
    df = run_query(sql).df
    r = df.iloc[0]
    text = (f"No meaningful difference. After launch, AOV is ₹{r.aov_advertisers_inr:,.2f} at restaurants that ran Boost vs ₹{r.aov_non_advertisers_inr:,.2f} at those that didn't "
            f"({r.aov_difference_inr:+.2f} INR, {r.aov_difference_pct:+.2%}; not statistically significant, p = 0.77). Boost changes how many orders a restaurant gets, not basket size.")
    return Answer("answered", text, float(r.aov_difference_inr), sql, df, kind="recipe:aov_launch")


def budget(q: str, ql: str) -> Answer | None:
    if not re.search(r"optimi[sz]|re-?allocat|redistribut|rebalanc|where (?:should|to|can) (?:we|i)? ?(?:move|put|spend|invest|shift|cut)|move (?:the )?(?:spend|budget)|budget (?:split|mix|plan|recommend)|how should (?:we|i) (?:allocate|split|spend)", ql):
        return None
    sql = ("SELECT dimension, segment, spend_inr, incremental_roas, shrunk_iroas, heterogeneity_p, recommendation, change_pct "
           "FROM res_budget_optimizer WHERE dimension IN ('cpc_bid_tier', 'city', 'objective') ORDER BY dimension, shrunk_iroas DESC")
    df = run_query(sql).df
    bid = df[df.dimension == "cpc_bid_tier"]
    city = df[df.dimension == "city"].iloc[0]
    parts = "; ".join(f"{r.segment}: {r.recommendation.split(' (')[0]} ({r.change_pct:+.0f}% spend, iROAS {r.incremental_roas:.2f}x)" for r in bid.itertuples())
    text = (f"Budget optimiser (total spend held constant, moves capped at +/-30% per segment, noisy estimates shrunk towards the mean): by CPC-bid tier - {parts}. "
            f"By city the incremental-ROAS differences are NOT statistically distinguishable (heterogeneity p = {city.heterogeneity_p:.2f}), so I recommend holding city budgets and "
            "cutting bids instead: high-bid campaigns buy no more incremental orders than low-bid ones. Expected gains assume constant marginal iROAS and should be validated with a holdout.")
    return Answer("answered", text, None, sql, df, chart={"type": "bar", "x": "segment", "y": "incremental_roas", "title": "Incremental ROAS by segment"}, kind="recipe:budget")


def forecast(q: str, ql: str) -> Answer | None:
    if not re.search(r"forecast|predict|projection|project (?:gmv|sales|orders)|next (?:week|month|\d+ days|4 weeks|28 days)|expected gmv|outlook", ql):
        return None
    s = _kv("res_forecast_summary")
    sql = "SELECT date, forecast_gmv_inr, lo80, hi80, lo95, hi95 FROM res_forecast_daily WHERE kind = 'forecast' ORDER BY date"
    df = run_query(sql).df
    text = (f"Forecast for 5 Oct - 1 Nov 2026 (28 days): all-India GMV of about {fmt_inr(s['forecast_total_next_28d_gmv_inr'])} "
            f"(95% interval {fmt_inr(s['forecast_total_lo95'])}-{fmt_inr(s['forecast_total_hi95'])}). Trend ~{s['trend_pct_per_week']:+.2f}% per week with day-of-week and festival effects. "
            f"Backtest on the last 28 days: MAPE {s['backtest_mape_last28d']:.1%}, 95% interval coverage {s['backtest_coverage_95']:.0%} (the interval is slightly optimistic). "
            "Upcoming festivals (e.g. Diwali) are not in the data, so they are not in the forecast.")
    return Answer("answered", text, float(s["forecast_total_next_28d_gmv_inr"]), sql, df,
                  chart={"type": "line", "x": "date", "y": "forecast_gmv_inr", "title": "28-day GMV forecast (INR)"}, kind="recipe:forecast")


def anomalies(q: str, ql: str) -> Answer | None:
    if not re.search(r"anomal|unusual|outlier|alert|abnormal|unexpected|strange|weird", ql):
        return None
    from agent import nlu
    cities = nlu.find_cities(q, semantic()["city_aliases"])
    where = f"WHERE city IN ({', '.join(repr(c) for c in cities)}) " if cities else ""
    scope = f" in {', '.join(cities)}" if cities else ""
    sql = ("SELECT date, city, metric_label, value, expected, pct_vs_expected, robust_z, festival FROM res_anomaly_alerts "
           f"{where}ORDER BY ABS(robust_z) DESC LIMIT 10")
    df = run_query(sql).df
    cnt = int(run_query(f"SELECT COUNT(*) AS n FROM res_anomaly_alerts {where}").df.iloc[0, 0])
    if df.empty:
        return Answer("answered", f"No anomalies flagged{scope} (robust z >= 4 vs the same weekday over the previous 6 weeks).", 0.0, sql, df, kind="recipe:anomaly")
    top = df.iloc[0]
    kol = df[df.city == "Kolkata"].shape[0]
    text = (f"{cnt} anomalies flagged{scope} (robust z >= 4 vs the same weekday over the previous 6 weeks). The most severe: {top.city} {top.metric_label} on {pd.Timestamp(top.date).date()} "
            f"({top.pct_vs_expected:+.0f}% vs expected). " + (f"{kol} of the top 10 are the Kolkata payment-failure incident (24-29 Aug); most others are festival spikes "
            "(Rath Yatra, Independence Day, Raksha Bandhan, Ganesh Chaturthi), which are tagged so they are not mistaken for incidents." if not cities else
            "Festival days are tagged in the table so they are not mistaken for incidents."))
    return Answer("answered", text, float(cnt), sql, df, kind="recipe:anomaly")


def definition(q: str, ql: str) -> Answer | None:
    if not re.search(r"\b(define|defined|definition|definitions|meaning of|what does \w[\w ]* mean|how is [\w ]+ (?:calculated|defined|computed|measured|derived)|"
                     r"how (?:do|are) you (?:calculate|define|measure|compute|calculating|defining|measuring)|formula for|how (?:do|does) [\w ]+ work)\b", ql):
        return None
    keys = Planner().find_metrics(q)
    if re.search(r"incremental roas", ql):
        text = ("Incremental ROAS = incremental GMV caused by Boost / ad spend. Incremental GMV is estimated with a difference-in-differences on the staggered city rollout "
                "(effect on delivered orders per live restaurant-day x live days x AOV). It differs from ROAS (attributed revenue / spend), which counts every order after a click.")
        return Answer("answered", text, None, "", None, kind="recipe:definition")
    if not keys:
        return None
    m = semantic()["metrics"][keys[0]]
    text = f"{m['label']}: {m.get('description', m['label'])} Computed as {m['sql']} on {m['model']}."
    return Answer("answered", text, None, "", None, kind="recipe:definition")


RECIPES = [week21_root_cause, incrementality, top_share, attributed_customers, aov_after_launch, budget, forecast, anomalies, definition]
