# Methodology

## 1. Pipeline

```
raw CSV ─► staging (clean, dedupe, canonical cities) ─► dimensions ─► facts (incl. attribution) ─► marts ─► 64 data tests
                                                                                                      │
                                       analytics/run_all.py ◄──────────────────────────────────────────┘
        incrementality (M3) · week-21 root cause (M4) · 15 answers (M2) · optimiser / forecast / anomalies (bonus)
                                              │
                         res_* tables + parquet ──► Streamlit dashboards · AI analyst · PDF · tests
```

`python -m pipeline.build` (≈10 s) then `python -m analytics.run_all` (≈20 s) rebuilds everything from the raw CSVs. Parquet exports (16 MB) are committed so the app deploys without the 130 MB of raw data.

## 2. Difference-in-differences (M3)

### Natural experiment
* **Wave 1** - Bengaluru, Hyderabad, Pune, Chennai: Boost launched **1 Jun**.
* **Wave 2** - Ahmedabad, Delhi, Jaipur, Kolkata, Mumbai: launched **27 Jul**.
* Between 1 Jun and 26 Jul only wave 1 can buy Boost, so wave 2 is a *not-yet-treated* control group. This is the clean window (8 weeks; 56 days).

### Why not compare advertisers with non-advertisers?
Restaurants chose to buy Boost. Advertisers are bigger (4.4 vs 3.4 orders/day pre-period) and different in unobserved ways. We therefore use **wave-1 advertisers as treated and wave-2 advertisers as controls**: both groups self-selected into Boost in the same way, so only the *timing* of availability differs. This is the primary design (`res_did_estimates`, row "PRIMARY").

### Estimator
Two-way fixed effects on a restaurant × day panel (411 advertisers × 112 days):

`orders_it = β · live_it + α_i + γ_t + ε_it`

* `live_it` = 1 from the restaurant's campaign start date.
* `α_i`, `γ_t` = restaurant and day fixed effects (absorbed by iterative demeaning in `analytics/panel.py`, validated against statsmodels).
* Standard errors clustered by restaurant, t(G-1) critical values.
* **Incremental orders** = β · (live restaurant-days); **incremental revenue** from the same regression on GMV (or orders × AOV); **incremental ROAS** = incremental revenue / ad spend; confidence intervals scale the coefficient's CI.

### Parallel-trends assessment
1. **Visual**: weekly orders per restaurant-day for the two groups move together for 8 pre-launch weeks (Incrementality page).
2. **Event study** on weekly restaurant data with leads and lags relative to week 8: all lead coefficients ≈ 0, **joint F-test p = 0.88**; the gap opens after launch and grows as campaigns switch on through 21 Jun.
3. **Linear differential pre-trend** (wave1 × week in the pre-period): slope +0.004, p = 0.76.
4. **Placebo**: pretend wave 1 launched on 4 May using only pre-launch data: +0.008 orders/day, p = 0.89.

### Robustness (all in `res_did_estimates`)
| Design | Incremental ROAS |
|---|---|
| Primary: wave-1 vs wave-2 advertisers | **0.60x** (0.40-0.80) |
| + rain & festival controls | 0.63x (0.43-0.83) |
| All 1,080 restaurants as controls (selection risk) | 0.82x (0.64-1.00) |
| Pooled 6 months, both waves | 0.68x (0.54-0.81) |
| Wave-2 replication (second launch, wave 1 as controls) | 0.92x (0.70-1.13) |
| City-level DiD, 9 cities, all restaurants (net of spill-overs) | 0.57x (-0.02-1.16) |

City-level inference uses **t(8)** and **randomisation inference** (all C(9,4) = 126 ways to pick 4 treated cities; p = 0.10) because 9 clusters make normal approximations unreliable. Leave-one-city-out estimates range 6.3-11.2 orders per city-day, positive throughout.

### Honest reading
* The estimate is stable (0.57-0.92x) and every design is far below the 3.12x claim and mostly below break-even (1.0x).
* The city-level check is imprecise and cannot reject zero alone; the restaurant-level design has the power.
* Causal claims rest on **parallel trends** (supported, not provable) and **no wave-specific shocks in Jun-Jul**.
* Restaurant-level effects could include cannibalisation of non-advertisers; the city-level estimate (net of this) is statistically compatible with the restaurant-level one, so there is no sign of large spill-overs - but it is imprecise.
* Extrapolating the effect to six months (0.68x) assumes a stable per-day effect.

### Segment heterogeneity and the budget optimiser
`res_iroas_segments` estimates one DiD coefficient per segment (city, cuisine, objective, rating, bid tier, daily budget, price tier, wave). The optimiser shrinks noisy segment estimates toward the overall mean (empirical Bayes), tests whether segments differ at all (Cochran's Q), and **only moves money when the differences are statistically supported** - which they are for CPC-bid tier (p = 0.011) but not for city (p = 0.66) or objective (p = 0.41).

## 3. Week-21 root cause (M4)
1. *Where*: city × week GMV change → only Kolkata (-20.9%).
2. *What*: LMDI decomposition of GMV = sessions × attempt rate × payment success × AOV → payment success carries ≈86% of the drop.
3. *Who*: failure rate by platform × app version × payment method → Android 7.4.0 × UPI = 64.5% (606 of 940) vs 1.5% baseline.
4. *When*: daily series → starts 24 Aug (staged rollout, 9.5% on day 1), peaks 25-29 Aug, ends 30 Aug when 7.4.1 replaces 7.4.0.
5. *Sizing*: excess failures × average order value = ₹346k lost GMV (18.7% of a normal Kolkata week); cross-check from Kolkata's national share = ₹397k.
6. *Alternatives ruled out*: rain (240 mm but sessions/attempts flat; across cities rain is associated with *more* orders), festivals, ads, traffic, basket size.

## 4. Forecast (bonus)
Log-linear OLS on daily all-India GMV with trend, day-of-week and festival effects; Kolkata's outage days replaced by expected values; 80/95% prediction intervals. Backtest on the last 28 days: MAPE 2.9%, 95% interval coverage 89% (slightly optimistic).

## 5. Anomaly alerts (bonus)
Per city and metric, compare each day with the median of the same weekday over the previous 6 weeks (robust z via MAD with a noise floor); |z| ≥ 4 is flagged, festival days are tagged. Detects the Kolkata payment-failure incident on 24 Aug (day 1).
