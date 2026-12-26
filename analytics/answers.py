"""M2 - run the 15 business-question queries and build the structured answer table (res_answers)."""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SQL_FILE = ROOT / "sql" / "business_questions.sql"

QUESTIONS = {
    1: "What was total GMV over the six months?",
    2: "How many restaurants ran Boost at least once?",
    3: "What is the overall CTR of Boost?",
    4: "What share of Boost clicks led to an order?",
    5: "What was total ad spend?",
    6: "What is the ROAS of Boost the way sales measures it?",
    7: "Which city has the highest CTR?",
    8: "Which cuisine converts clicks to orders best?",
    9: "After launch, is the average order value different at restaurants that ran Boost?",
    10: "Which week had the lowest GMV in Kolkata, and by how much did it fall?",
    11: "What share of orders were cancelled, and what share failed at payment?",
    12: "Which restaurant spent the most on Boost, and how much?",
    13: "What share of all ad spend comes from the top 10% of advertisers?",
    14: "How did all-India GMV change in week 21 compared with week 20?",
    15: "How many distinct customers clicked an ad and then ordered from that restaurant?",
}

METRIC = {1: "GMV", 2: "Advertisers", 3: "CTR", 4: "Click-to-order share", 5: "Ad spend", 6: "ROAS (attributed)", 7: "CTR by city",
          8: "Conversion rate by cuisine", 9: "Average order value", 10: "Weekly GMV (Kolkata)", 11: "Cancellation / payment-failure rate",
          12: "Ad spend by restaurant", 13: "Spend concentration", 14: "Weekly GMV (all-India)", 15: "Attributed customers"}


def parse_queries(path: Path = SQL_FILE) -> dict[int, dict]:
    text = path.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"--\s*@Q(\d+)\s*\|([^\n]*)\n(.*?);\s*(?=\n--\s*@Q|\Z)", text, flags=re.S):
        qn = int(m.group(1))
        meta = dict(kv.strip().split("=", 1) for kv in m.group(2).split("|") if "=" in kv)
        out[qn] = {"sql": m.group(3).strip() + ";", **meta}
    return out


def inr(x: float) -> str:
    return f"₹{x:,.0f}"


def _fmt(qn: int, df: pd.DataFrame, ctx: dict) -> tuple[str, str, str]:
    """(answer text, business interpretation, definition note / caveat) for each question."""
    r = df.iloc[0]
    if qn == 1:
        return (f"Total GMV was {inr(r.gmv_inr)} (₹{r.gmv_inr / 1e7:,.2f} crore) over 6 Apr - 4 Oct 2026.",
                "GMV counts only delivered orders at items value (before discounts, excluding delivery fees).",
                "Ambiguity: 'value of orders' - we exclude cancelled and payment-failed attempts (no money changed hands). "
                f"Counting every attempt would give {inr(ctx['gross_all_attempts_inr'])}.")
    if qn == 2:
        return (f"{int(r.restaurants_ran_boost)} restaurants ran Boost at least once (of 1,080 listed, {r.restaurants_ran_boost / 1080:.0%}).",
                "Every campaign belongs to a different restaurant (411 campaigns, 411 restaurants) and every one of them served impressions and received clicks.",
                "Counted from campaigns; the same 411 restaurants appear in the click and impression tables.")
    if qn == 3:
        return (f"Overall CTR is {r.ctr:.2%} (clicks / served impressions). On viewable impressions it would be {r.ctr_on_viewable_impressions:.2%}.",
                f"About 1 in {1 / r.ctr:.0f} served impressions is clicked.",
                "Ambiguity: 'which impressions'. We use SERVED impressions (what the ad system billed against); viewable-impression CTR is reported alongside.")
    if qn == 4:
        return (f"{r.click_to_order_share:.2%} of Boost clicks led to a delivered order within 24 hours (orders per click = {r.conversion_rate_orders_per_click:.2%}).",
                f"Roughly 1 click in {1 / r.click_to_order_share:.0f} turns into an order, so restaurants pay about ₹{ctx['spend_per_attributed_order']:,.0f} in clicks per attributed order.",
                "Attribution: last click, same customer and restaurant, order within 24h of the click, delivered orders only.")
    if qn == 5:
        return (f"Total ad spend was {inr(r.ad_spend_inr)} (₹{r.ad_spend_inr / 1e5:,.1f} lakh).",
                "Spend is the sum of cost_inr on every click - what restaurants were actually charged (368 clicks pre-date the campaign start_date and are kept because they were charged).",
                "")
    if qn == 6:
        return (f"ROAS the way sales measures it is {r.roas:.2f}x ({inr(r.attributed_revenue_inr)} attributed revenue / {inr(r.ad_spend_inr)} spend).",
                "This reproduces sales' ~3x claim, but it counts every order that follows a click, including orders that would have happened anyway.",
                "See the incrementality analysis: the causal return is far lower. Window sensitivity: " + ctx["window_sensitivity"] + ".")
    if qn == 7:
        top = df.iloc[0]
        return (f"{top.city} has the highest CTR at {top.ctr:.2%}; lowest is {df.iloc[-1].city} at {df.iloc[-1].ctr:.2%}.",
                f"Ranking: " + ", ".join(f"{a} {b:.2%}" for a, b in zip(df.city, df.ctr)) + ".",
                "CTR = clicks / served impressions, computed from city totals (not an average of campaign CTRs).")
    if qn == 8:
        top = df.iloc[0]
        return (f"{top.cuisine} converts best: {top.conversion_rate:.2%} of clicks become delivered orders (lowest: {df.iloc[-1].cuisine} {df.iloc[-1].conversion_rate:.2%}).",
                "Ranking: " + ", ".join(f"{a} {b:.2%}" for a, b in zip(df.cuisine, df.conversion_rate)) + ".",
                "Conversion = attributed delivered orders / clicks (24h last-click).")
    if qn == 9:
        return (f"No meaningful difference: after launch, AOV is {inr(r.aov_advertisers_inr)} at advertisers vs {inr(r.aov_non_advertisers_inr)} at non-advertisers "
                f"({r.aov_difference_inr:+.2f} INR, {r.aov_difference_pct:+.2%}; Welch t-test p = {ctx['aov_p']:.2f}).",
                "Boost does not change basket size; whatever it does is about order count, not order value.",
                "'After launch' = on or after the city's Boost launch date, delivered orders, items value.")
    if qn == 10:
        return (f"Kolkata's lowest-GMV week was week {int(r.week)} (starting {pd.Timestamp(r.week_start).date()}): {inr(r.gmv_inr)}, "
                f"down {inr(abs(r.change_inr))} ({r.change_pct:.1%}) from week 20's {inr(r.previous_week_gmv_inr)}.",
                "This is the planted dip. Root cause: the Android 7.4.0 release in Kolkata failed ~64% of UPI payments (see Week-21 analysis).",
                "Weeks are Monday-Sunday with week 1 starting 6 Apr 2026 (the first day of data); week 21 = 24-30 Aug.")
    if qn == 11:
        return (f"{r.cancelled_share:.2%} of order attempts were cancelled and {r.payment_failed_share:.2%} failed at payment.",
                f"Out of {int(r.order_attempts):,} deduplicated order attempts, {1 - r.cancelled_share - r.payment_failed_share:.2%} were delivered.",
                "Denominator = all order attempts after removing 1,200 duplicate order_id rows.")
    if qn == 12:
        top = df.iloc[0]
        return (f"{top.restaurant_name} ({top.restaurant_id}) spent the most on Boost: {inr(top.spend_inr)}.",
                "Top 5: " + "; ".join(f"{a} {inr(b)}" for a, b in zip(df.restaurant_name, df.spend_inr)) + ".",
                "")
    if qn == 13:
        return (f"The top 10% of advertisers ({int(r.advertisers_in_top_decile)} of {int(r.advertisers)}) account for {r.top_decile_spend_share:.1%} of ad spend.",
                "Spend is not concentrated: the top decile pays roughly twice its proportional share, but no whale dominates.",
                "Top decile = floor(10% x 411) = 41 advertisers. Taking 42 (rounding up) gives 19.3%.")
    if qn == 14:
        return (f"All-India GMV in week 21 was {inr(r.week21_gmv_inr)} vs {inr(r.week20_gmv_inr)} in week 20: {r.change_pct:+.2%} ({r.change_inr:+,.0f} INR).",
                f"The national number hides the problem: Kolkata lost ~₹{ctx['kol_drop']/1e6:.2f}M while the festival week (Raksha Bandhan, 28 Aug) lifted other cities (Mumbai {ctx['mum_wow']:+.1%}, Pune {ctx['pune_wow']:+.1%}).",
                "Week 21 = 24-30 Aug (Mon-Sun weeks counted from 6 Apr). ISO calendar week 21 (18-24 May) shows no anomaly.")
    if qn == 15:
        return (f"{int(r.distinct_customers):,} distinct customers clicked a Boost ad and then ordered (delivered, within 24h) from that restaurant.",
                f"About {r.distinct_customers / ctx['distinct_clickers']:.0%} of the {ctx['distinct_clickers']:,} distinct customers who clicked a Boost ad went on to order.",
                f"Any status within 24h: {ctx['cust_any_status_24h']:,}; any later order with no time limit: {ctx['cust_no_window']:,}. We use delivered + 24h for consistency with ROAS.")
    raise KeyError(qn)


def attribution_sensitivity(con) -> pd.DataFrame:
    """ROAS under alternative attribution windows (last-click, delivered orders) - how much the 'which orders count' choice matters."""
    rows = []
    spend = con.execute("select sum(cost_inr) from fact_clicks").fetchone()[0]
    for hours in (1, 6, 24, 72, 168):
        sql = f"""
            with cand as (
                select o.order_id, o.items_value_inr, o.is_delivered,
                       row_number() over (partition by o.order_id order by k.click_ts desc) rn
                from fact_orders o join fact_clicks k
                  on k.customer_id = o.customer_id and k.restaurant_id = o.restaurant_id
                 and k.click_ts <= o.order_ts and o.order_ts <= k.click_ts + interval '{hours} hours')
            select count(*) filter (where is_delivered), sum(items_value_inr) filter (where is_delivered) from cand where rn = 1"""
        n, rev = con.execute(sql).fetchone()
        rows.append({"window_hours": hours, "attributed_delivered_orders": n, "attributed_revenue_inr": rev,
                     "ad_spend_inr": spend, "roas": rev / spend})
    return pd.DataFrame(rows)


def _context(con, sens: pd.DataFrame) -> dict:
    from scipy import stats
    ctx = {}
    ctx["gross_all_attempts_inr"] = con.execute("select sum(items_value_inr) from mart_orders").fetchone()[0]
    spend, att = con.execute("select sum(spend_inr), sum(attributed_orders) from mart_ads_daily").fetchone()
    ctx["spend_per_attributed_order"] = spend / att
    lab = {1: "1h", 6: "6h", 24: "24h", 72: "3 days", 168: "7 days"}
    ctx["window_sensitivity"] = ", ".join(f"{lab[int(h)]} -> {x:.2f}x" for h, x in zip(sens.window_hours, sens.roas))
    base = """select items_value_inr v from mart_orders o join dim_city c on c.city_name = o.city
              where is_delivered and order_date >= c.boost_launch_date and """
    a = con.execute(base + "is_advertiser").df().v
    b = con.execute(base + "not is_advertiser").df().v
    ctx["aov_p"] = float(stats.ttest_ind(a, b, equal_var=False).pvalue)
    w = con.execute("""select city, week, sum(gmv_inr) g from mart_city_day where week in (20, 21) group by 1, 2""").df().pivot(index="city", columns="week", values="g")
    ctx["kol_drop"] = float(w.loc["Kolkata", 20] - w.loc["Kolkata", 21])
    ctx["mum_wow"] = float(w.loc["Mumbai", 21] / w.loc["Mumbai", 20] - 1)
    ctx["pune_wow"] = float(w.loc["Pune", 21] / w.loc["Pune", 20] - 1)
    ctx["distinct_clickers"] = int(con.execute("select count(distinct customer_id) from fact_clicks").fetchone()[0])
    ctx["cust_any_status_24h"] = int(con.execute("""select count(distinct o.customer_id) from fact_orders o join fact_clicks k
        on k.customer_id = o.customer_id and k.restaurant_id = o.restaurant_id and k.click_ts <= o.order_ts
        and o.order_ts <= k.click_ts + interval '24 hours'""").fetchone()[0])
    ctx["cust_no_window"] = int(con.execute("""select count(distinct o.customer_id) from fact_orders o join fact_clicks k
        on k.customer_id = o.customer_id and k.restaurant_id = o.restaurant_id and k.click_ts <= o.order_ts""").fetchone()[0])
    return ctx


def build_answers(con) -> tuple[pd.DataFrame, pd.DataFrame]:
    queries = parse_queries()
    sens = attribution_sensitivity(con)
    ctx = _context(con, sens)
    rows = []
    for qn in sorted(QUESTIONS):
        spec = queries[qn]
        df = con.execute(spec["sql"].rstrip(";")).df()
        text, interp, note = _fmt(qn, df, ctx)
        r = df.iloc[0]
        value = r[spec["value_col"]]
        label = r[spec["label_col"]] if spec.get("label_col") else None
        rows.append({
            "q_id": qn, "question": QUESTIONS[qn], "metric": METRIC[qn],
            "answer_value": float(value), "answer_label": None if label is None else str(label),
            "unit": spec.get("unit", ""), "answer_text": text, "interpretation": interp,
            "definition_note": note, "sql": spec["sql"],
        })
    return pd.DataFrame(rows), sens

