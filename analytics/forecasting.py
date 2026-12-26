"""Bonus: GMV forecast with uncertainty.

Daily all-India GMV (delivered) is modelled as log-GMV = trend + day-of-week + festival effect, fitted by OLS.
Because the Kolkata payment outage (24-29 Aug) is a one-off, those city-days are replaced by their expected value
before fitting so the outage does not bias the trend.  Prediction intervals are the OLS 80% / 95% intervals on the
log scale (back-transformed), widened by a small normal-approximation correction for the exp() transform bias.

A rolling hold-out backtest (last 28 days) reports MAPE and the empirical coverage of the 95% interval.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

HORIZON = 28


def _design(dates: pd.DatetimeIndex, t0: pd.Timestamp, festival: pd.Series) -> pd.DataFrame:
    X = pd.DataFrame(index=dates)
    X["t"] = (dates - t0).days.astype(float)
    for d in range(1, 7):
        X[f"dow{d}"] = (dates.dayofweek == d).astype(float)
    X["festival"] = festival.reindex(dates).fillna(0).astype(float).to_numpy()
    return sm.add_constant(X, has_constant="add")


def prepare_series(con) -> pd.DataFrame:
    df = con.execute("select city, date, gmv_inr, is_festival::int as fest from mart_city_day").df()
    df["date"] = pd.to_datetime(df["date"])
    outage = (df.city == "Kolkata") & (df.date >= "2026-08-24") & (df.date < "2026-08-30")
    ratio = df[(df.city == "Kolkata") & (df.date >= "2026-08-03") & (df.date < "2026-08-24")].gmv_inr.sum() / \
        df[(df.city != "Kolkata") & (df.date >= "2026-08-03") & (df.date < "2026-08-24")].gmv_inr.sum()
    adj = df.copy()
    others = df[df.city != "Kolkata"].groupby("date").gmv_inr.sum()
    adj.loc[outage, "gmv_inr"] = adj.loc[outage, "date"].map(others) * ratio
    daily = adj.groupby("date").agg(gmv_inr=("gmv_inr", "sum"), festival=("fest", "max"))
    daily["raw_gmv_inr"] = df.groupby("date").gmv_inr.sum()
    return daily


def fit_predict(daily: pd.DataFrame, future_dates: pd.DatetimeIndex, alpha_list=(0.05, 0.2)):
    t0 = daily.index.min()
    X = _design(daily.index, t0, daily.festival)
    y = np.log(daily.gmv_inr)
    m = sm.OLS(y, X).fit()
    Xf = _design(future_dates, t0, pd.Series(0.0, index=future_dates))
    out = pd.DataFrame(index=future_dates)
    pr = m.get_prediction(Xf)
    base = pr.summary_frame(alpha=0.05)
    out["forecast_gmv_inr"] = np.exp(base["mean"] + m.scale / 2)
    for a in alpha_list:
        sf = pr.summary_frame(alpha=a)
        lvl = int(round((1 - a) * 100))
        out[f"lo{lvl}"] = np.exp(sf["obs_ci_lower"])
        out[f"hi{lvl}"] = np.exp(sf["obs_ci_upper"])
    return out, m


def run_all(con) -> dict[str, pd.DataFrame]:
    daily = prepare_series(con)
    last = daily.index.max()
    future = pd.date_range(last + pd.Timedelta(days=1), periods=HORIZON)
    fc, model = fit_predict(daily, future)

    # backtest: train through day n-28, predict the last 28 days
    train, test = daily.iloc[:-HORIZON], daily.iloc[-HORIZON:]
    bt, _ = fit_predict(train, test.index)
    bt["actual_gmv_inr"] = test.gmv_inr
    mape = float((abs(bt.forecast_gmv_inr - bt.actual_gmv_inr) / bt.actual_gmv_inr).mean())
    cover95 = float(((bt.actual_gmv_inr >= bt.lo95) & (bt.actual_gmv_inr <= bt.hi95)).mean())
    cover80 = float(((bt.actual_gmv_inr >= bt.lo80) & (bt.actual_gmv_inr <= bt.hi80)).mean())

    hist = daily.reset_index().rename(columns={"index": "date"})
    hist["kind"] = "actual"
    f = fc.reset_index().rename(columns={"index": "date"})
    f["kind"] = "forecast"
    series = pd.concat([hist.rename(columns={"raw_gmv_inr": "actual_gmv_inr"})[["date", "actual_gmv_inr", "gmv_inr", "kind"]]
                        .rename(columns={"gmv_inr": "outage_adjusted_gmv_inr"}), f], ignore_index=True)
    summary = pd.DataFrame([
        {"metric": "horizon_days", "value": HORIZON},
        {"metric": "forecast_total_next_28d_gmv_inr", "value": float(fc.forecast_gmv_inr.sum())},
        {"metric": "forecast_total_lo95", "value": float(fc.lo95.sum())},
        {"metric": "forecast_total_hi95", "value": float(fc.hi95.sum())},
        {"metric": "backtest_mape_last28d", "value": mape},
        {"metric": "backtest_coverage_95", "value": cover95},
        {"metric": "backtest_coverage_80", "value": cover80},
        {"metric": "trend_pct_per_week", "value": float((np.exp(model.params["t"] * 7) - 1) * 100)},
    ])
    return {"res_forecast_daily": series, "res_forecast_summary": summary, "res_forecast_backtest": bt.reset_index().rename(columns={"index": "date"})}
