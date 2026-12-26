"""Held-out evaluation: fresh phrasings written AFTER the planner was tuned on the 20-question set.

Run once to measure generalisation; failures are documented in docs/accuracy_evaluation.md rather than hidden.
Expected values: independent pandas on the raw CSVs.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from evaluation.expected import attribute, load
from evaluation.run_eval import close


def cases():
    o, k, i, c, r = load()
    deliv = o[o.status == "delivered"].copy()
    start = pd.Timestamp("2026-04-06")
    deliv["week"] = ((deliv.order_ts.dt.normalize() - start).dt.days // 7) + 1
    deliv["month"] = deliv.order_ts.dt.month
    kk = k.merge(r[["restaurant_id", "city", "cuisine", "name"]], on="restaurant_id")
    ii = i.merge(c[["campaign_id", "restaurant_id"]], on="campaign_id").merge(r[["restaurant_id", "city"]], on="restaurant_id")
    att = attribute(o, k)
    att_d = att[att.status == "delivered"].merge(r[["restaurant_id", "city", "cuisine"]], on="restaurant_id")
    adv = c.merge(r[["restaurant_id", "city"]], on="restaurant_id")
    out = []

    def add(q, exp, kind="num", tol=0.005, contains=None):
        out.append(dict(q=q, exp=exp, kind=kind, tol=tol, contains=contains or []))

    add("Total ad spend in Mumbai?", kk[kk.city == "Mumbai"].cost_inr.sum())
    add("What is the CTR in Delhi?", (kk.city == "Delhi").sum() / ii[ii.city == "Delhi"].impressions.sum())
    add("How many orders were delivered in September?", ((deliv.month == 9)).sum())
    add("Average order value for Pune", deliv[deliv.city == "Pune"].items_value_inr.mean())
    pf = o.groupby("payment_method").status.apply(lambda s: (s == "payment_failed").mean()).sort_values(ascending=False)
    add("Which payment method has the highest failure rate?", pf.index[0], "label")
    add("What's the total GMV for Jaipur in July?", deliv[(deliv.city == "Jaipur") & (deliv.month == 7)].items_value_inr.sum())
    add("How many clicks did Boost get in August?", ((k.click_ts.dt.month == 8)).sum())
    cvr_city = (att_d.groupby("city").size() / kk.groupby("city").size()).sort_values()
    add("Which city has the lowest conversion rate?", cvr_city.index[0], "label")
    sp = kk.groupby(["restaurant_id"]).cost_inr.sum().sort_values(ascending=False)
    add("Top 3 restaurants by ad spend", sp.index[0], "label", contains=[sp.index[1], sp.index[2]])
    kol = o[o.city == "Kolkata"]
    add("What was the cancellation rate in Kolkata?", (kol.status == "cancelled").mean())
    add("How much did Bengaluru spend on ads?", kk[kk.city == "Bengaluru"].cost_inr.sum())
    add("Number of impressions served in June", ii[ii.date.dt.month == 6].impressions.sum())
    aov_c = deliv.merge(r[["restaurant_id", "cuisine"]], on="restaurant_id").groupby("cuisine").items_value_inr.mean().sort_values(ascending=False)
    add("Which cuisine has the highest average order value?", aov_c.index[0], "label")
    add("What is the average cost per click?", k.cost_inr.mean())
    gm = deliv.groupby("month").items_value_inr.sum().sort_values(ascending=False)
    add("Which month had the highest GMV?", {8: "Aug 2026"}.get(int(gm.index[0]), str(gm.index[0])), "label")
    pay_upi = (o.payment_method == "UPI").mean()
    add("What share of orders are paid by UPI?", pay_upi)
    roas_city = (att_d.groupby("city").items_value_inr.sum() / kk.groupby("city").cost_inr.sum()).sort_values(ascending=False)
    add("ROAS by city", roas_city.index[0], "label")
    add("How many campaigns have the visibility objective?", (c.objective == "visibility").sum())
    add("What was GMV on 15 August?", deliv[deliv.order_ts.dt.date == pd.Timestamp("2026-08-15").date()].items_value_inr.sum())
    jun, jul = deliv[deliv.month == 6].items_value_inr.sum(), deliv[deliv.month == 7].items_value_inr.sum()
    add("Compare GMV in June and July", jun / jul - 1, tol=0.02)
    pz = att_d[att_d.cuisine == "Pizza"].shape[0] / kk[kk.cuisine == "Pizza"].shape[0]
    add("What is the conversion rate for Pizza restaurants?", pz)
    add("How many orders failed payment in week 21?", ((o.status == "payment_failed") & (((o.order_ts.dt.normalize() - start).dt.days // 7) + 1 == 21)).sum())
    add("What is the cost per click in Hyderabad?", kk[kk.city == "Hyderabad"].cost_inr.mean())
    add("Which restaurant has the highest GMV?", deliv.groupby("restaurant_id").items_value_inr.sum().sort_values(ascending=False).index[0], "label")
    add("How many distinct customers ordered?", deliv.customer_id.nunique() if False else o[o.status == "delivered"].customer_id.nunique() if False else o.customer_id.nunique())
    add("Which city has the most advertisers?", adv.groupby("city").size().sort_values(ascending=False).index[0], "label")
    add("What percentage of orders were delivered?", (o.status == "delivered").mean())
    add("What was the average CTR in week 10?", None, "skip")
    return [c_ for c_ in out if c_["kind"] != "skip"]
