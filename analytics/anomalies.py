"""Bonus: anomaly alerts on city x day GMV, orders and payment-failure / conversion rates.

Method: for every city and metric, compare each day with the median of the same weekday over the previous 6 weeks
(robust z-score using MAD).  |z| >= 4 is flagged.  Flags are annotated with rain and festival context so an analyst
can tell a festival spike from a genuine incident, and consecutive flagged days are merged into incidents.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

METRICS = {
    "gmv_inr": "GMV (INR)",
    "delivered_orders": "Delivered orders",
    "payment_failure_rate": "Payment failure rate",
    "conversion_rate": "Conversion (delivered orders / session)",
}
Z_THRESHOLD = 4.0
LOOKBACK_WEEKS = 6
# Minimum scale of "normal" noise. A city-day has only ~450 orders, so Poisson noise alone is ~5%; without a floor a
# quiet history would make every wobble look like an incident.  (relative floor, absolute floor)
NOISE_FLOOR = {"gmv_inr": (0.06, 0), "delivered_orders": (0.06, 0), "payment_failure_rate": (0, 0.01), "conversion_rate": (0.06, 0)}


def robust_z(series: pd.Series, metric: str = "gmv_inr") -> pd.DataFrame:
    exp, z = [], []
    vals = series.to_numpy()
    rel, ab = NOISE_FLOOR[metric]
    for i in range(len(vals)):
        hist = [vals[j] for j in range(i - 7, -1, -7)][:LOOKBACK_WEEKS]
        if len(hist) < 3:
            exp.append(np.nan); z.append(np.nan); continue
        med = np.median(hist)
        mad = np.median(np.abs(np.array(hist) - med)) * 1.4826
        mad = max(mad, abs(med) * rel, ab, 1e-9)
        exp.append(med); z.append((vals[i] - med) / mad)
    return pd.DataFrame({"expected": exp, "z": z}, index=series.index)


def run_all(con) -> dict[str, pd.DataFrame]:
    df = con.execute("""select city, date, gmv_inr, delivered_orders, orders_attempted, payment_failed_orders, sessions,
                               rain_mm, is_festival, festival_name from mart_city_day order by city, date""").df()
    df["date"] = pd.to_datetime(df["date"])
    df["payment_failure_rate"] = df.payment_failed_orders / df.orders_attempted
    df["conversion_rate"] = df.delivered_orders / df.sessions
    rows = []
    for city, g in df.groupby("city"):
        g = g.set_index("date")
        for m, label in METRICS.items():
            rz = robust_z(g[m], m)
            sub = pd.concat([g[[m, "rain_mm", "is_festival", "festival_name"]], rz], axis=1)
            flagged = sub[sub.z.abs() >= Z_THRESHOLD]
            for d, r in flagged.iterrows():
                rows.append({"date": d, "city": city, "metric": m, "metric_label": label, "value": r[m], "expected": r.expected,
                             "pct_vs_expected": (r[m] / r.expected - 1) * 100 if r.expected else np.nan, "robust_z": r.z,
                             "direction": "spike" if r.z > 0 else "drop", "rain_mm": r.rain_mm,
                             "festival": r.festival_name if r.is_festival else None})
    alerts = pd.DataFrame(rows).sort_values(["date", "city", "metric"]).reset_index(drop=True) if rows else pd.DataFrame(
        columns=["date", "city", "metric", "metric_label", "value", "expected", "pct_vs_expected", "robust_z", "direction", "rain_mm", "festival"])
    if len(alerts):
        alerts["festival"] = alerts["festival"].astype(object)
        a = alerts.sort_values(["city", "metric", "date"])
        a["gap"] = a.groupby(["city", "metric"]).date.diff().dt.days.fillna(99)
        a["incident_id"] = ((a.gap > 1) | (a.direction != a.groupby(["city", "metric"]).direction.shift())).cumsum()
        alerts = a.sort_values(["date", "city", "metric"]).drop(columns="gap").reset_index(drop=True)
    return {"res_anomaly_alerts": alerts}
