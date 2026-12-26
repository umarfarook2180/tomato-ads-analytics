"""M4 - Week-21 GMV root cause.

Week 21 (24-30 Aug 2026, week 1 = 6 Apr) shows a Kolkata-only GMV dip.  We decompose

    GMV = Sessions x (Order attempts / Session) x (Delivered / Attempt) x AOV
        = Traffic x Conversion x AOV          with Conversion = delivered orders / sessions

using an exact log-mean-Divisia (LMDI) split, then drill into segments until one cause explains the gap.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CITY = "Kolkata"
WEEK = 21
BASE_WEEKS = (17, 18, 19, 20)      # four weeks before the dip


def _lmdi(g0: float, g1: float, f0: dict, f1: dict) -> dict:
    """Exact additive split of (g1 - g0) across multiplicative factors."""
    L = (g1 - g0) / np.log(g1 / g0) if g1 != g0 else g0
    return {k: L * np.log(f1[k] / f0[k]) for k in f0}


def city_week_funnel(con) -> pd.DataFrame:
    return con.execute("""
        select city, week,
               sum(gmv_inr) as gmv_inr, sum(sessions) as sessions, sum(orders_attempted) as orders_attempted,
               sum(delivered_orders) as delivered_orders, sum(payment_failed_orders) as payment_failed_orders,
               sum(cancelled_orders) as cancelled_orders, sum(rain_mm) as rain_mm,
               sum(clicks) as ad_clicks, sum(spend_inr) as ad_spend_inr, sum(attributed_revenue_inr) as attributed_revenue_inr,
               max(is_festival::int) as has_festival
        from mart_city_day group by 1, 2 order by 1, 2""").df()


def run_all(con) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    f = city_week_funnel(con)
    f["attempts_per_session"] = f.orders_attempted / f.sessions
    f["payment_success_rate"] = f.delivered_orders / (f.delivered_orders + f.payment_failed_orders)
    f["delivered_per_attempt"] = f.delivered_orders / f.orders_attempted
    f["conversion_rate"] = f.delivered_orders / f.sessions
    f["aov_inr"] = f.gmv_inr / f.delivered_orders
    f["payment_failure_rate"] = f.payment_failed_orders / f.orders_attempted
    out["res_week21_city_week"] = f

    # ---- where is the dip? week 21 vs week 20 by city, and vs the 4-week baseline
    piv = f.pivot(index="city", columns="week", values="gmv_inr")
    by_city = pd.DataFrame({
        "gmv_week20": piv[20], "gmv_week21": piv[21],
        "wow_change_pct": (piv[21] / piv[20] - 1) * 100,
        "baseline_4wk_avg": piv[list(BASE_WEEKS)].mean(axis=1),
    })
    by_city["vs_baseline_pct"] = (by_city.gmv_week21 / by_city.baseline_4wk_avg - 1) * 100
    by_city["vs_baseline_inr"] = by_city.gmv_week21 - by_city.baseline_4wk_avg
    pf = f[f.week == WEEK].set_index("city").payment_failure_rate
    by_city["payment_failure_rate_week21"] = pf
    by_city["payment_failure_rate_baseline"] = f[f.week.isin(BASE_WEEKS)].groupby("city").apply(
        lambda d: d.payment_failed_orders.sum() / d.orders_attempted.sum(), include_groups=False)
    out["res_week21_by_city"] = by_city.reset_index()

    # ---- national view: the dip is hidden in the all-India total
    nat = f.groupby("week")[["gmv_inr", "sessions", "orders_attempted", "delivered_orders"]].sum()
    nat_ex = f[f.city != CITY].groupby("week")[["gmv_inr"]].sum()
    out["res_week21_national"] = pd.DataFrame({
        "week": nat.index, "all_india_gmv_inr": nat.gmv_inr.values, "ex_kolkata_gmv_inr": nat_ex.gmv_inr.values,
        "kolkata_gmv_inr": (nat.gmv_inr - nat_ex.gmv_inr).values})

    # ---- GMV = traffic x conversion x AOV decomposition, Kolkata, vs two baselines
    k = f[f.city == CITY].set_index("week")

    def factors(row):
        return {"traffic (sessions)": row.sessions,
                "order-attempt rate (attempts/session)": row.orders_attempted / row.sessions,
                "payment success (delivered/attempt)": row.delivered_orders / row.orders_attempted,
                "average order value": row.gmv_inr / row.delivered_orders}

    rows = []
    cur = k.loc[WEEK]
    for label, base in [("week 20", k.loc[20]),
                        ("4-week baseline (wk 17-20)", k.loc[list(BASE_WEEKS)].sum(numeric_only=True))]:
        if label.startswith("4-week"):
            b = k.loc[list(BASE_WEEKS)]
            base = pd.Series({"gmv_inr": b.gmv_inr.mean(), "sessions": b.sessions.mean(),
                              "orders_attempted": b.orders_attempted.mean(), "delivered_orders": b.delivered_orders.mean()})
        d = _lmdi(base.gmv_inr, cur.gmv_inr, factors(base), factors(cur))
        f0, f1 = factors(base), factors(cur)
        for name, inr in d.items():
            rows.append({"baseline": label, "factor": name, "value_baseline": f0[name], "value_week21": f1[name],
                         "pct_change": (f1[name] / f0[name] - 1) * 100, "gmv_impact_inr": inr})
        rows.append({"baseline": label, "factor": "TOTAL GMV CHANGE", "value_baseline": base.gmv_inr, "value_week21": cur.gmv_inr,
                     "pct_change": (cur.gmv_inr / base.gmv_inr - 1) * 100, "gmv_impact_inr": cur.gmv_inr - base.gmv_inr})
    out["res_week21_decomposition"] = pd.DataFrame(rows)

    # ---- segment drill-down inside Kolkata
    seg = con.execute(f"""
        select platform, app_version, payment_method, week >= {WEEK} and week <= {WEEK} as in_week21,
               count(*) as attempts, count(*) filter (where status = 'payment_failed') as failed,
               sum(items_value_inr) filter (where status = 'payment_failed') as failed_value_inr,
               avg(items_value_inr) as avg_value
        from mart_orders where city = '{CITY}' and week between 17 and 21 group by all""").df()
    seg["failure_rate"] = seg.failed / seg.attempts
    out["res_week21_segments"] = seg

    # ---- daily series for the chart
    daily = con.execute(f"""
        select date, gmv_inr, orders_attempted, payment_failed_orders, sessions, rain_mm, is_festival
        from mart_city_day where city = '{CITY}' and week between 18 and 23 order by date""").df()
    dv = con.execute(f"""
        select order_date as date,
               count(*) filter (where platform = 'android' and app_version in ('7.4.0','7.4.1') and payment_method = 'UPI') as bug_cohort_attempts,
               count(*) filter (where platform = 'android' and app_version in ('7.4.0','7.4.1') and payment_method = 'UPI' and status = 'payment_failed') as bug_cohort_failed,
               count(*) filter (where app_version = '7.4.0') as v740_orders,
               count(*) filter (where app_version = '7.4.1') as v741_orders
        from mart_orders where city = '{CITY}' and week between 18 and 23 group by 1 order by 1""").df()
    daily = daily.merge(dv, on="date", how="left").fillna(0)
    daily["payment_failure_rate"] = daily.payment_failed_orders / daily.orders_attempted
    out["res_week21_daily"] = daily

    # ---- app-version share of Kolkata android sessions (rollout)
    ver = con.execute(f"""
        select s.session_date as date, s.app_version, sum(s.sessions) as sessions
        from fact_sessions s join dim_city c using (city_id)
        where c.city_name = '{CITY}' and s.platform = 'android' and s.session_date between '2026-08-17' and '2026-09-06'
        group by 1, 2 order by 1, 2""").df()
    out["res_week21_app_versions"] = ver

    # ---- sizing the impact (counterfactual: bug cohort fails at its own pre-bug base rate)
    base_rate = con.execute(f"""
        select count(*) filter (where status='payment_failed')::double / count(*)
        from mart_orders where city = '{CITY}' and platform = 'android' and payment_method = 'UPI'
          and week between 17 and 20""").fetchone()[0]
    bug = con.execute(f"""
        select count(*) as attempts, count(*) filter (where status = 'payment_failed') as failed,
               sum(items_value_inr) filter (where status = 'payment_failed') as failed_value,
               avg(items_value_inr) as avg_value
        from mart_orders where city = '{CITY}' and platform = 'android' and app_version = '7.4.0' and payment_method = 'UPI'""").df().iloc[0]
    excess_failed = bug.failed - base_rate * bug.attempts
    lost_gmv = excess_failed * bug.avg_value
    # all Kolkata failures above baseline in week 21 (cross-check, includes noise from other cohorts)
    w21 = k.loc[WEEK]
    pf_base = k.loc[list(BASE_WEEKS)].payment_failed_orders.sum() / k.loc[list(BASE_WEEKS)].orders_attempted.sum()
    excess_all = w21.payment_failed_orders - pf_base * w21.orders_attempted
    lost_all = excess_all * (w21.gmv_inr / w21.delivered_orders)
    # difference-in-differences vs other cities (week 21 vs baseline), a model-free cross-check
    others = f[f.city != CITY].pivot(index="week", columns="city", values="gmv_inr").sum(axis=1)
    share_base = (k.loc[list(BASE_WEEKS)].gmv_inr.sum() / (others.loc[list(BASE_WEEKS)].sum() + k.loc[list(BASE_WEEKS)].gmv_inr.sum()))
    expected = share_base / (1 - share_base) * others.loc[WEEK]
    impact = {
        "kolkata_gmv_week20": float(k.loc[20].gmv_inr), "kolkata_gmv_week21": float(w21.gmv_inr),
        "kolkata_wow_change_inr": float(w21.gmv_inr - k.loc[20].gmv_inr),
        "kolkata_wow_change_pct": float((w21.gmv_inr / k.loc[20].gmv_inr - 1) * 100),
        "kolkata_baseline_4wk_avg_gmv": float(k.loc[list(BASE_WEEKS)].gmv_inr.mean()),
        "kolkata_vs_baseline_inr": float(w21.gmv_inr - k.loc[list(BASE_WEEKS)].gmv_inr.mean()),
        "kolkata_vs_baseline_pct": float((w21.gmv_inr / k.loc[list(BASE_WEEKS)].gmv_inr.mean() - 1) * 100),
        "bug_cohort_attempts": float(bug.attempts), "bug_cohort_failed": float(bug.failed),
        "bug_cohort_failure_rate": float(bug.failed / bug.attempts),
        "baseline_android_upi_failure_rate": float(base_rate),
        "excess_failed_orders": float(excess_failed),
        "lost_gmv_bug_cohort_inr": float(lost_gmv),
        "lost_gmv_all_excess_failures_inr": float(lost_all),
        "lost_gmv_share_of_baseline_pct": float(lost_gmv / k.loc[list(BASE_WEEKS)].gmv_inr.mean() * 100),
        "expected_kolkata_gmv_from_national_share": float(expected),
        "lost_gmv_vs_national_share_inr": float(expected - w21.gmv_inr),
        "all_india_gmv_week20": float(nat.loc[20].gmv_inr), "all_india_gmv_week21": float(nat.loc[21].gmv_inr),
        "all_india_wow_change_pct": float((nat.loc[21].gmv_inr / nat.loc[20].gmv_inr - 1) * 100),
        "all_india_wow_change_inr": float(nat.loc[21].gmv_inr - nat.loc[20].gmv_inr),
        "kolkata_rain_mm_week21": float(w21.rain_mm),
        "kolkata_rain_mm_baseline_week_avg": float(k.loc[list(BASE_WEEKS)].rain_mm.mean()),
        "kolkata_attempts_week21": float(w21.orders_attempted),
        "kolkata_attempts_baseline_avg": float(k.loc[list(BASE_WEEKS)].orders_attempted.mean()),
        "kolkata_sessions_week21": float(w21.sessions), "kolkata_sessions_baseline_avg": float(k.loc[list(BASE_WEEKS)].sessions.mean()),
    }
    out["res_week21_impact"] = pd.DataFrame({"metric": list(impact), "value": list(impact.values())})

    # ---- rain as an alternative explanation: elasticity of order attempts to rain, all cities, outside the outage
    d = con.execute("""
        select city, date, orders_attempted, sessions, rain_mm from mart_city_day
        where not (city = 'Kolkata' and week = 21)""").df()
    from analytics.panel import twfe
    d["date"] = pd.to_datetime(d["date"])
    r_att = twfe(d, "orders_attempted", ["rain_mm"], "city", "date").loc["rain_mm"]
    r_ses = twfe(d, "sessions", ["rain_mm"], "city", "date").loc["rain_mm"]
    kol_rain_mm = float(w21.rain_mm)
    out["res_week21_rain_test"] = pd.DataFrame([
        {"outcome": "order attempts per city-day", "coef_per_mm_rain": r_att.coef, "ci_low": r_att.ci_low, "ci_high": r_att.ci_high, "p_value": r_att.p,
         "implied_week21_effect_orders": r_att.coef * kol_rain_mm},
        {"outcome": "sessions per city-day", "coef_per_mm_rain": r_ses.coef, "ci_low": r_ses.ci_low, "ci_high": r_ses.ci_high, "p_value": r_ses.p,
         "implied_week21_effect_orders": r_ses.coef * kol_rain_mm},
    ])
    return out
