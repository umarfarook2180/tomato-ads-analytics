"""M3 - Is Boost incremental?  Difference-in-differences on the staggered rollout.

Identification
--------------
* Boost launched in 4 cities ("Wave 1": Bengaluru, Hyderabad, Pune, Chennai) on 1 Jun and in 5 cities ("Wave 2")
  on 27 Jul.  Between 1 Jun and 26 Jul only Wave 1 can buy Boost, so Wave 2 is a *not-yet-treated* control group.
* Restaurants chose whether to buy Boost, so comparing advertisers with non-advertisers would be confounded by
  selection.  Our primary design therefore compares Wave-1 advertisers with Wave-2 advertisers (restaurants that
  also buy Boost, just later).  Both groups are self-selected in the same way; only the timing differs.
* A city-level DiD (all restaurants, advertisers or not) is the cross-check; it is net of any spill-over from
  advertisers onto non-advertisers.

Everything is written to res_* tables so the dashboard, the AI analyst and the PDF quote identical numbers.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from scipy import stats

from analytics.panel import twfe, wald_joint_zero

WINDOW_END = "2026-07-27"      # exclusive: last day with a clean control group is 26 Jul
WAVE1_LAUNCH = "2026-06-01"
BUG_CITY, BUG_START, BUG_END = "Kolkata", "2026-08-24", "2026-08-30"   # week-21 payment outage (see root_cause.py)


# ----------------------------------------------------------------------------- data
def restaurant_panel(con) -> pd.DataFrame:
    df = con.execute("""
        select m.restaurant_id, m.city, m.rollout_wave, m.cuisine, m.is_advertiser, m.date, m.week,
               m.delivered_orders, m.gmv_inr, m.attributed_orders, m.attributed_revenue_inr, m.spend_inr, m.clicks,
               m.campaign_live as live,
               d.rating, d.avg_item_price, c.objective, c.cpc_bid_inr, c.daily_budget_inr,
               cc.rain_mm, cc.is_festival
        from mart_restaurant_day m
        join dim_restaurant d using (restaurant_id)
        left join dim_campaign c using (restaurant_id)
        join dim_city ci on ci.city_name = m.city
        left join fact_city_calendar cc on cc.city_id = ci.city_id and cc.calendar_date = m.date
    """).df()
    df["date"] = pd.to_datetime(df["date"])
    df["wave1"] = df["rollout_wave"].str.startswith("Wave 1").astype(int)
    df["live"] = df["live"].astype(int)
    df["festival"] = df["is_festival"].astype(int)
    return df


def city_panel(con) -> pd.DataFrame:
    df = con.execute("select * from mart_city_day").df()
    df["date"] = pd.to_datetime(df["date"])
    df["wave1"] = df["rollout_wave"].str.startswith("Wave 1").astype(int)
    df["festival"] = df["is_festival"].astype(int)
    return df


def _drop_outage(df: pd.DataFrame) -> pd.DataFrame:
    bad = (df["city"] == BUG_CITY) & (df["date"] >= BUG_START) & (df["date"] < BUG_END)
    return df[~bad]


# ----------------------------------------------------------------------------- core estimates
def _row(method, outcome, res, term, scale_days, spend, attributed_orders, aov, note, sample):
    """Convert a regression coefficient into incremental orders / revenue / iROAS (all with 95% CIs)."""
    e = res.loc[term]
    out = {
        "method": method, "outcome": outcome, "sample": sample,
        "effect_per_live_day": e.coef, "se": e.se, "ci_low": e.ci_low, "ci_high": e.ci_high, "p_value": e.p,
        "n_obs": int(e.n_obs), "n_clusters": int(e.n_clusters), "treated_unit_days": int(scale_days),
        "spend_inr": spend, "attributed_orders": attributed_orders, "note": note,
    }
    if outcome == "delivered_orders":
        out.update(incr_orders=e.coef * scale_days, incr_orders_low=e.ci_low * scale_days, incr_orders_high=e.ci_high * scale_days,
                   incr_revenue_inr=e.coef * scale_days * aov, incr_revenue_low=e.ci_low * scale_days * aov,
                   incr_revenue_high=e.ci_high * scale_days * aov)
    else:  # gmv_inr: the coefficient is already revenue
        out.update(incr_revenue_inr=e.coef * scale_days, incr_revenue_low=e.ci_low * scale_days,
                   incr_revenue_high=e.ci_high * scale_days,
                   incr_orders=np.nan, incr_orders_low=np.nan, incr_orders_high=np.nan)
    out["incremental_roas"] = out["incr_revenue_inr"] / spend
    out["incremental_roas_low"] = out["incr_revenue_low"] / spend
    out["incremental_roas_high"] = out["incr_revenue_high"] / spend
    return out


def run_all(con) -> dict[str, pd.DataFrame]:
    rp = restaurant_panel(con)
    cp = city_panel(con)
    out: dict[str, pd.DataFrame] = {}
    rows = []

    adv = rp[rp.is_advertiser]
    A = adv[adv.date < WINDOW_END].copy()                      # clean window, adopters only
    live_A = A[A.live == 1]
    aov_A = live_A.gmv_inr.sum() / live_A.delivered_orders.sum()
    kw = dict(scale_days=len(live_A), spend=live_A.spend_inr.sum(), attributed_orders=live_A.attributed_orders.sum(), aov=aov_A)

    # M1: primary - Wave-1 advertisers (treated from their campaign start) vs Wave-2 advertisers (not yet treated)
    r_ord = twfe(A, "delivered_orders", ["live"], "restaurant_id", "date")
    r_gmv = twfe(A, "gmv_inr", ["live"], "restaurant_id", "date")
    rows.append(_row("Restaurant DiD: Wave-1 advertisers vs Wave-2 advertisers (PRIMARY)", "delivered_orders", r_ord, "live",
                     note="Controls are restaurants that also buy Boost, just later (not-yet-treated).", sample="1 Jun-26 Jul", **kw))
    rows.append(_row("Restaurant DiD, revenue outcome", "gmv_inr", r_gmv, "live", note="Same design, outcome = GMV (INR) per restaurant-day.",
                     sample="1 Jun-26 Jul", **kw))
    # M2: + weather & festival controls
    r_ctl = twfe(A, "delivered_orders", ["live", "rain_mm", "festival"], "restaurant_id", "date")
    rows.append(_row("Restaurant DiD + rain & festival controls", "delivered_orders", r_ctl, "live",
                     note="Adds city-day rain_mm and festival flag as regressors.", sample="1 Jun-26 Jul", **kw))
    # M3: all restaurants (non-advertisers as extra controls)
    allw = rp[rp.date < WINDOW_END]
    r_all = twfe(allw, "delivered_orders", ["live"], "restaurant_id", "date")
    rows.append(_row("Restaurant DiD, all 1,080 restaurants as controls", "delivered_orders", r_all, "live",
                     note="Adds non-advertisers as controls (selection risk: advertisers differ from non-advertisers).",
                     sample="1 Jun-26 Jul", **kw))

    # M4: pooled TWFE over the full six months (both waves, excl. the Kolkata outage) -> full-period projection
    P = _drop_outage(adv)
    live_P = P[P.live == 1]
    aov_P = live_P.gmv_inr.sum() / live_P.delivered_orders.sum()
    kwP = dict(scale_days=len(live_P), spend=live_P.spend_inr.sum(), attributed_orders=live_P.attributed_orders.sum(), aov=aov_P)
    rP = twfe(P, "delivered_orders", ["live"], "restaurant_id", "date")
    rows.append(_row("Restaurant TWFE, full 6 months, both waves", "delivered_orders", rP, "live",
                     note="Replication on the whole sample; later-launched restaurants are compared with already-live ones, so it assumes a stable effect.",
                     sample="6 Apr-4 Oct (excl. Kolkata 24-30 Aug)", **kwP))

    # M5: wave-2 replication (treated = wave-2 advertisers once live; control = wave-1 advertisers already live)
    W2 = P[(P.date >= "2026-06-22")].copy()
    W2["live2"] = ((W2.wave1 == 0) & (W2.live == 1)).astype(int)
    r_w2 = twfe(W2, "delivered_orders", ["live2"], "restaurant_id", "date")
    live_W2 = W2[W2.live2 == 1]
    rows.append(_row("Wave-2 replication (second launch, 27 Jul)", "delivered_orders", r_w2, "live2",
                     note="Treated = Wave-2 advertisers after 27 Jul; control = Wave-1 advertisers (already live, stable effect assumed).",
                     sample="22 Jun-4 Oct", scale_days=len(live_W2), spend=live_W2.spend_inr.sum(),
                     attributed_orders=live_W2.attributed_orders.sum(), aov=live_W2.gmv_inr.sum() / live_W2.delivered_orders.sum()))

    # M6: city-level DiD (net of spill-overs), 9 cities x daily
    C = cp[cp.date < WINDOW_END].copy()
    C["live"] = ((C.wave1 == 1) & (C.date >= WAVE1_LAUNCH)).astype(int)
    c_res = twfe(C, "delivered_orders", ["live"], "city", "date")
    c_gmv = twfe(C, "gmv_inr", ["live"], "city", "date")
    live_C = C[C.live == 1]
    cw1 = dict(scale_days=len(live_C), spend=live_C.spend_inr.sum(),
               attributed_orders=(live_C.attributed_revenue_inr.sum() / aov_A), aov=live_C.gmv_inr.sum() / live_C.delivered_orders.sum())
    rows.append(_row("City DiD: Wave-1 cities vs Wave-2 cities (all restaurants)", "delivered_orders", c_res, "live",
                     note="9 cities, 4 treated. Net of any cannibalisation of non-advertisers. t(8) CIs, so deliberately wide.",
                     sample="1 Jun-26 Jul", **cw1))
    rows.append(_row("City DiD, revenue outcome", "gmv_inr", c_gmv, "live", note="Outcome = city GMV per day.", sample="1 Jun-26 Jul", **cw1))
    est = pd.DataFrame(rows)
    # attributed orders in the city design are approximated from attributed revenue / AOV; recompute exactly:
    exact_city_attr = con.execute(f"""
        select sum(attributed_orders) from mart_ads_daily a join dim_city c on c.city_name = a.city
        where c.rollout_wave like 'Wave 1%' and a.date >= '{WAVE1_LAUNCH}' and a.date < '{WINDOW_END}'""").fetchone()[0]
    est.loc[est.method.str.startswith("City DiD"), "attributed_orders"] = exact_city_attr
    est["attributed_revenue_inr"] = np.where(est.method.str.startswith("City DiD"),
                                             live_C.attributed_revenue_inr.sum(), np.nan)
    out["res_did_estimates"] = est

    # ---- randomisation inference for the city DiD (all 126 ways to pick 4 treated cities of 9)
    cities = sorted(C.city.unique())
    pivot = C.pivot(index="date", columns="city", values="delivered_orders")
    post = pivot.index >= WAVE1_LAUNCH

    def did2x2(treated):
        ctrl = [c for c in cities if c not in treated]
        d = pivot[list(treated)].mean(axis=1) - pivot[ctrl].mean(axis=1)
        return d[post].mean() - d[~post].mean()

    actual_set = tuple(sorted(C[C.wave1 == 1].city.unique()))
    actual = did2x2(actual_set)
    perm = [(s, did2x2(s)) for s in itertools.combinations(cities, 4)]
    perm_df = pd.DataFrame({"treated_cities": [", ".join(s) for s, _ in perm], "did_estimate": [v for _, v in perm]})
    perm_df["is_actual"] = perm_df.treated_cities == ", ".join(actual_set)
    p_perm = float((perm_df.did_estimate.abs() >= abs(actual) - 1e-12).mean())
    out["res_did_permutation"] = perm_df

    # ---- leave-one-city-out
    loo = []
    for c in cities:
        sub = C[C.city != c]
        r = twfe(sub, "delivered_orders", ["live"], "city", "date").loc["live"]
        loo.append({"dropped_city": c, "effect_per_city_day": r.coef, "ci_low": r.ci_low, "ci_high": r.ci_high, "p_value": r.p})
    out["res_did_leave_one_out"] = pd.DataFrame(loo)

    # ---- parallel trends: weekly series + event study
    wk = (A.groupby(["week", "wave1"], as_index=False)
            .agg(orders_per_restaurant_day=("delivered_orders", "mean"), gmv_per_restaurant_day=("gmv_inr", "mean")))
    wk["group"] = np.where(wk.wave1 == 1, "Wave-1 advertisers (Boost from Jun)", "Wave-2 advertisers (Boost from late Jul)")
    cw = (cp[cp.date < WINDOW_END].groupby(["week", "wave1"], as_index=False)
            .agg(orders_per_city_day=("delivered_orders", "mean"), gmv_per_city_day=("gmv_inr", "mean")))
    cw["group"] = np.where(cw.wave1 == 1, "Wave-1 cities (Boost from 1 Jun)", "Wave-2 cities (Boost from 27 Jul)")
    out["res_trends_restaurant_weekly"] = wk.drop(columns="wave1")
    out["res_trends_city_weekly"] = cw.drop(columns="wave1")

    W = A.groupby(["restaurant_id", "week"], as_index=False).agg(y=("delivered_orders", "mean"), wave1=("wave1", "first"))
    ref = 8   # last fully pre-launch week (weeks 1-8 = 6 Apr-31 May)
    terms = []
    for k in range(1, 17):
        if k == ref:
            continue
        W[f"w{k}"] = ((W.week == k) & (W.wave1 == 1)).astype(int)
        terms.append(f"w{k}")
    es = twfe(W, "y", terms, "restaurant_id", "week")
    es_df = es.reset_index()
    es_df["week"] = es_df.term.str[1:].astype(int)
    es_df = pd.concat([es_df, pd.DataFrame([{"term": f"w{ref}", "week": ref, "coef": 0.0, "se": 0.0, "ci_low": 0.0, "ci_high": 0.0, "p": np.nan}])])
    es_df = es_df.sort_values("week")[["week", "coef", "se", "ci_low", "ci_high", "p"]]
    es_df["phase"] = np.where(es_df.week <= ref, "pre-launch", "post-launch")
    out["res_event_study"] = es_df
    lead_terms = [f"w{k}" for k in range(1, ref) if f"w{k}" in terms]
    F, p_pre = wald_joint_zero(es, lead_terms)

    # linear differential pre-trend (weeks 1-8)
    pre = W[W.week <= ref].copy()
    pre["wave1_x_t"] = pre.wave1 * pre.week
    pt = twfe(pre, "y", ["wave1_x_t"], "restaurant_id", "week").loc["wave1_x_t"]

    # placebo: pretend Wave 1 launched on week 5 (4 May) using only pre-launch data
    pl = A[A.date < WAVE1_LAUNCH].copy()
    pl["fake"] = ((pl.wave1 == 1) & (pl.date >= "2026-05-04")).astype(int)
    plr = twfe(pl, "delivered_orders", ["fake"], "restaurant_id", "date").loc["fake"]

    # ---- summary table (single source of truth for dashboards / PDF / agent)
    prim = est.iloc[0]
    city_row = est[est.method.str.startswith("City DiD: ")].iloc[0]
    pooled = est[est.method.str.startswith("Restaurant TWFE")].iloc[0]
    tot_att = con.execute("select sum(attributed_revenue_inr), sum(spend_inr), sum(attributed_orders) from mart_ads_daily").fetchone()
    win_att = live_A.attributed_revenue_inr.sum()
    summary = {
        "naive_roas_full_period": tot_att[0] / tot_att[1],
        "naive_roas_clean_window": win_att / live_A.spend_inr.sum(),
        "attributed_orders_full_period": tot_att[2],
        "attributed_revenue_full_period_inr": tot_att[0],
        "ad_spend_full_period_inr": tot_att[1],
        "window_treated_restaurant_days": len(live_A),
        "window_spend_inr": live_A.spend_inr.sum(),
        "window_attributed_orders": live_A.attributed_orders.sum(),
        "window_attributed_revenue_inr": win_att,
        "incremental_orders_window": prim.incr_orders,
        "incremental_orders_window_low": prim.incr_orders_low,
        "incremental_orders_window_high": prim.incr_orders_high,
        "incremental_revenue_window_inr": prim.incr_revenue_inr,
        "incremental_revenue_window_low": prim.incr_revenue_low,
        "incremental_revenue_window_high": prim.incr_revenue_high,
        "incremental_roas_window": prim.incremental_roas,
        "incremental_roas_window_low": prim.incremental_roas_low,
        "incremental_roas_window_high": prim.incremental_roas_high,
        "incremental_share_of_attributed_orders": prim.incr_orders / prim.attributed_orders,
        "incremental_share_low": prim.incr_orders_low / prim.attributed_orders,
        "incremental_share_high": prim.incr_orders_high / prim.attributed_orders,
        "effect_orders_per_live_restaurant_day": prim.effect_per_live_day,
        "p_value_primary": prim.p_value,
        "city_did_effect_orders_per_city_day": city_row.effect_per_live_day,
        "city_did_incremental_orders": city_row.incr_orders,
        "city_did_incremental_orders_low": city_row.incr_orders_low,
        "city_did_incremental_orders_high": city_row.incr_orders_high,
        "city_did_p_value_t8": city_row.p_value,
        "city_did_p_value_permutation": p_perm,
        "pretrend_joint_F": F, "pretrend_joint_p": p_pre,
        "pretrend_linear_slope": pt.coef, "pretrend_linear_p": pt.p,
        "placebo_effect": plr.coef, "placebo_p": plr.p,
        "full_period_incremental_orders": pooled.incr_orders,
        "full_period_incremental_orders_low": pooled.incr_orders_low,
        "full_period_incremental_orders_high": pooled.incr_orders_high,
        "full_period_incremental_revenue_inr": pooled.incr_revenue_inr,
        "full_period_incremental_roas": pooled.incremental_roas,
        "full_period_incremental_roas_low": pooled.incremental_roas_low,
        "full_period_incremental_roas_high": pooled.incremental_roas_high,
        "full_period_incremental_share": pooled.incr_orders / pooled.attributed_orders,
        "full_period_incremental_share_low": pooled.incr_orders_low / pooled.attributed_orders,
        "full_period_incremental_share_high": pooled.incr_orders_high / pooled.attributed_orders,
        "full_period_attributed_orders": pooled.attributed_orders,
        "full_period_attributed_revenue_inr": live_P.attributed_revenue_inr.sum(),
        "full_period_spend_inr": pooled.spend_inr,
        "full_period_incremental_revenue_low": pooled.incr_revenue_low,
        "full_period_incremental_revenue_high": pooled.incr_revenue_high,
    }
    out["res_incrementality_summary"] = pd.DataFrame({"metric": list(summary), "value": [float(v) for v in summary.values()]})

    out["res_iroas_segments"] = segment_iroas(P)
    return out


# ----------------------------------------------------------------------------- heterogeneity
def segment_iroas(P: pd.DataFrame) -> pd.DataFrame:
    """Incremental ROAS by segment from the pooled TWFE, one interaction per level (exploratory, CIs are wide)."""
    P = P.copy()
    P["rating_tier"] = pd.cut(P.rating, [0, 4.0, 4.2, 4.4, 5.0], labels=["<=4.0", "4.1-4.2", "4.3-4.4", ">4.4"]).astype(str)
    P["cpc_bid_tier"] = pd.qcut(P.cpc_bid_inr.fillna(P.cpc_bid_inr.median()), 3, labels=["low (<=9.5)", "mid (9.5-11.4)", "high (>11.4)"]).astype(str)
    P["daily_budget"] = P.daily_budget_inr.fillna(0).astype(int).astype(str)
    P["price_tier"] = pd.qcut(P.avg_item_price, 3, labels=["low", "mid", "high"]).astype(str)
    dims = {"city": "city", "cuisine": "cuisine", "objective": "objective", "rating_tier": "rating_tier",
            "cpc_bid_tier": "cpc_bid_tier", "daily_budget_inr": "daily_budget", "price_tier": "price_tier",
            "rollout_wave": "rollout_wave"}
    rows = []
    for dim, col in dims.items():
        levels = sorted(P[col].unique())
        X = P[["restaurant_id", "date", "delivered_orders"]].copy()
        names = []
        for i, lv in enumerate(levels):
            X[f"l{i}"] = ((P[col] == lv) & (P.live == 1)).astype(int)
            names.append(f"l{i}")
        res = twfe(X, "delivered_orders", names, "restaurant_id", "date")
        for i, lv in enumerate(levels):
            sub = P[(P[col] == lv) & (P.live == 1)]
            e = res.loc[f"l{i}"]
            aov = sub.gmv_inr.sum() / sub.delivered_orders.sum()
            spend = sub.spend_inr.sum()
            rows.append({
                "dimension": dim, "segment": lv, "live_restaurant_days": len(sub),
                "effect_orders_per_day": e.coef, "se": e.se,
                "incr_orders": e.coef * len(sub), "attributed_orders": sub.attributed_orders.sum(),
                "spend_inr": spend, "aov_inr": aov,
                "incr_revenue_inr": e.coef * len(sub) * aov,
                "naive_roas": sub.attributed_revenue_inr.sum() / spend,
                "incremental_roas": e.coef * len(sub) * aov / spend,
                "incremental_roas_low": e.ci_low * len(sub) * aov / spend,
                "incremental_roas_high": e.ci_high * len(sub) * aov / spend,
                "incremental_share": e.coef * len(sub) / sub.attributed_orders.sum(),
            })
    return pd.DataFrame(rows)
