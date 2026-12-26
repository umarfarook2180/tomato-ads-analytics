"""Independent re-computation of the expected answers straight from the raw CSVs with pandas.

Deliberately shares no code and no tables with the DuckDB warehouse: if the SQL models and this script agree,
a modelling bug in one of them is unlikely.  The *business rules* (dedupe, delivered-only GMV, 24h last-click
attribution, week 1 = 6 Apr) are the documented decisions in docs/metric_definitions.md.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pipeline.config import RAW_DIR

ALIASES = {"Bangalore": "Bengaluru", "Bombay": "Mumbai", "Calcutta": "Kolkata", "New Delhi": "Delhi"}
WAVE1 = {"Bengaluru", "Hyderabad", "Pune", "Chennai"}


def load():
    o = pd.read_csv(RAW_DIR / "orders.csv", parse_dates=["order_ts"])
    o["city"] = o["city"].replace(ALIASES)
    o["_nocust"] = o.customer_id.isna()
    o = o.sort_values(["order_id", "_nocust", "order_ts"]).drop_duplicates("order_id", keep="first")
    k = pd.read_csv(RAW_DIR / "ad_clicks.csv", parse_dates=["click_ts"])
    i = pd.read_csv(RAW_DIR / "ad_impressions.csv", parse_dates=["date"])
    c = pd.read_csv(RAW_DIR / "campaigns.csv")
    r = pd.read_csv(RAW_DIR / "restaurants.csv")
    r["city"] = r["city"].replace(ALIASES)
    return o, k, i, c, r


def attribute(o: pd.DataFrame, k: pd.DataFrame, hours: int = 24) -> pd.DataFrame:
    m = o[o.customer_id.notna()][["order_id", "customer_id", "restaurant_id", "order_ts", "status", "items_value_inr"]].merge(
        k[["click_id", "customer_id", "restaurant_id", "click_ts", "campaign_id"]], on=["customer_id", "restaurant_id"])
    m = m[(m.click_ts <= m.order_ts) & (m.order_ts <= m.click_ts + pd.Timedelta(hours=hours))]
    return m.sort_values(["order_id", "click_ts"]).drop_duplicates("order_id", keep="last")


def expected() -> dict:
    o, k, i, c, r = load()
    deliv = o[o.status == "delivered"]
    att_d = attribute(o, k)
    att_d = att_d[att_d.status == "delivered"]
    ex: dict = {}
    ex["gmv"] = deliv.items_value_inr.sum()
    ex["advertisers"] = c.restaurant_id.nunique()
    ex["ctr"] = len(k) / i.impressions.sum()
    ex["click_to_order_share"] = att_d.click_id.nunique() / len(k)
    ex["spend"] = k.cost_inr.sum()
    ex["roas"] = att_d.items_value_inr.sum() / k.cost_inr.sum()
    kk = k.merge(r[["restaurant_id", "city", "cuisine", "name"]], on="restaurant_id")
    ii = i.merge(c[["campaign_id", "restaurant_id"]], on="campaign_id").merge(r[["restaurant_id", "city"]], on="restaurant_id")
    ctr_city = (kk.groupby("city").size() / ii.groupby("city").impressions.sum()).sort_values(ascending=False)
    ex["ctr_city_top"] = (ctr_city.index[0], ctr_city.iloc[0])
    a2 = att_d.merge(r[["restaurant_id", "cuisine"]], on="restaurant_id")
    cvr_cuisine = (a2.groupby("cuisine").size() / kk.groupby("cuisine").size()).sort_values(ascending=False)
    ex["cuisine_top"] = (cvr_cuisine.index[0], cvr_cuisine.iloc[0])
    d = deliv.merge(r[["restaurant_id"]].assign(adv=r.restaurant_id.isin(c.restaurant_id)), on="restaurant_id")
    d["launch"] = np.where(d.city.isin(WAVE1), pd.Timestamp("2026-06-01"), pd.Timestamp("2026-07-27"))
    post = d[d.order_ts.dt.normalize() >= pd.to_datetime(d.launch)]
    ex["aov_diff"] = post[post.adv].items_value_inr.mean() - post[~post.adv].items_value_inr.mean()
    start = pd.Timestamp("2026-04-06")
    deliv = deliv.assign(week=((deliv.order_ts.dt.normalize() - start).dt.days // 7) + 1)
    kw = deliv[deliv.city == "Kolkata"].groupby("week").items_value_inr.sum()
    wk = int(kw.idxmin())
    ex["kolkata_low_week"] = wk
    ex["kolkata_low_gmv"] = kw.min()
    ex["kolkata_fall"] = kw.min() - kw.loc[wk - 1]
    ex["cancelled_share"] = (o.status == "cancelled").mean()
    ex["failed_share"] = (o.status == "payment_failed").mean()
    sp = kk.groupby("restaurant_id").cost_inr.sum().sort_values(ascending=False)
    ex["top_spender"] = (sp.index[0], sp.iloc[0])
    n = int(np.floor(len(sp) * 0.1))
    ex["top_decile_share"] = sp.iloc[:n].sum() / sp.sum()
    nat = deliv.groupby("week").items_value_inr.sum()
    ex["wk21_change_pct"] = nat.loc[21] / nat.loc[20] - 1
    ex["customers"] = att_d.customer_id.nunique()
    sep = k[(k.click_ts >= "2026-09-01") & (k.click_ts < "2026-10-01")]
    ex["spend_sep"] = sep.cost_inr.sum()
    kc = k.groupby("campaign_id").size()
    ac = att_d.groupby("campaign_id").size().reindex(kc.index).fillna(0)
    cv = (ac / kc).sort_values()
    ex["lowest_cvr_campaign"] = (cv.index[0], cv.iloc[0])
    return ex


if __name__ == "__main__":
    for k_, v in expected().items():
        print(k_, v)
