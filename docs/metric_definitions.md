# Metric definitions and the ambiguities we resolved

The ads team's metric spec (v0.3) is ambiguous on purpose. This page records every decision, **why** it was made, and the sensitivity of the answer to the alternative. The same definitions are used by the SQL models, the 15-question answers, both dashboards, the AI analyst (`agent/semantic_layer.yaml`) and the PDF - they all read one set of result tables.

## 1. Decisions

| Term (spec says) | Ambiguity | **Our definition** | Why | Sensitivity of the alternative |
|---|---|---|---|---|
| **GMV** "the value of orders" | Which orders (all attempts / delivered only)? Which value (items, + delivery fee, - discount)? | `SUM(items_value_inr)` over **delivered** orders only. Before discounts, excluding delivery fee. | Cancelled and payment-failed attempts moved no goods or money - counting them overstates GMV and would hide the week-21 payment failures entirely. Delivery fees are not merchandise; discounts are a funding decision, not a lower product value. | All attempts: ₹466.0M vs ₹440.2M (+5.9%). Net of discounts: ≈ -3.4%. |
| **Ad spend** "what restaurants paid for Boost clicks" | Include clicks before `start_date`? | `SUM(cost_inr)` over every click. | They were charged; 368 such clicks (0.05%). Flagged as a data-quality warning, not deleted. | 0.05% |
| **CTR** "clicks / impressions" | Served or viewable impressions? | clicks / **served** impressions. Viewable-CTR is available as a separate metric. | Served impressions are what the ad system billed against and what a restaurant sees as "times shown"; viewability is a quality subset. | Viewable CTR = 3.52% vs 2.29% |
| **Attributed order** "an order that came from an ad click" | Which window? Which click if several? Which orders? | Same `customer_id` **and** same restaurant, order at or after the click and within **24 hours**; last click wins; one click credit per order; `NULL` customers cannot be attributed. | 24 h matches how a Boost click is used (decide-and-order in the same session/day) and reproduces the ~3x that sales reports. Orders cluster 6-24 h after clicks. Last click is the simplest auditable rule. | ROAS by window: 1h 0.13x, 6h 0.78x, **24h 3.12x**, 3 d 3.71x, 7 d 3.79x (`res_attribution_sensitivity`). |
| **Conversion rate** "orders / clicks" | Which orders (all orders at the restaurant, or attributed)? Which statuses? | **Attributed delivered orders** / clicks. Q4 uses *distinct converted clicks* / clicks (5.24% either way). | The spec's numerator must be ad-driven or it exceeds 100% for busy restaurants. Delivered-only is consistent with GMV and ROAS. | Counting all statuses: 5.56%. |
| **ROAS** "revenue from orders driven by ads / ad spend" | Which revenue? | **Attributed revenue** (items value of attributed delivered orders) / ad spend = **3.12x**. Called *naive ROAS* throughout. | Same revenue definition as GMV; reproduces the 3x sales quote. | n/a |
| **Incremental ROAS** | Never defined | Causal incremental GMV (difference-in-differences, see `methodology.md`) / ad spend. Primary estimate **0.60x** (95% CI 0.40-0.80) on the clean window; 0.68x projected over six months. | It is the only ROAS that answers "would these orders have happened anyway?". | See robustness table (0.57-0.92x across designs). |
| **Incremental orders** | Never defined | DiD effect (orders per live restaurant-day) x live restaurant-days. 2,028 (95% CI 1,346-2,711) in the clean window; ≈9,030 over six months. | | |
| **Active campaign** "a campaign that is running" | Scheduled window or actually delivering? | A campaign-day is *active* if the date is within `start_date..end_date`; a campaign is *delivering* on days with impressions > 0. "Ran Boost at least once" = a campaign exists (411; all 411 also have impressions and clicks). | The two agree for all 411 campaigns. Budget utilisation uses delivery days only. | none |
| **Week** "a calendar week" | ISO week or week-of-study? | Monday-Sunday weeks; **week 1 starts Mon 6 Apr 2026** (the first day of data) → week 21 = 24-30 Aug. ISO week = study week + 14. | The data covers exactly 26 Mon-Sun weeks, and the brief's "unexplained dip in week 21" only exists on this numbering (ISO week 21 = 18-24 May, nothing happens). | Under ISO numbering Q14 would compare 18-24 May vs 11-17 May. |
| **AOV** | Gross or net of discount? | `GMV / delivered orders` (items value basis). | Consistent with GMV. | Net of discounts: ₹554 vs ₹574. |
| **Top 10% of advertisers** | Round down or up? | `floor(10% x 411) = 41` advertisers → 18.8% of spend. | Largest whole group that does not exceed 10%. | 42 advertisers → 19.3% |
| **"After launch"** | Per city or global? | On or after the **city's** Boost launch date (1 Jun wave 1, 27 Jul wave 2). | Boost did not exist in a city before its launch. | |

## 2. Formulae

```
GMV                = Σ items_value_inr           where status = 'delivered'
Delivered orders   = count(status = 'delivered')
AOV                = GMV / delivered orders
Ad spend           = Σ cost_inr
CTR                = Σ clicks / Σ impressions
Conversion rate    = Σ attributed_orders / Σ clicks
ROAS (naive)       = Σ attributed_revenue_inr / Σ spend_inr
Incremental orders = β̂ · (live restaurant-days)         β̂ from the DiD (orders / restaurant-day)
Incremental GMV    = incremental orders · AOV           (or the GMV-outcome DiD directly)
Incremental ROAS   = incremental GMV / ad spend
Budget utilisation = Σ spend / Σ daily_budget_inr on days with impressions > 0
```

## 3. GMV decomposition used for the week-21 root cause

`GMV = Sessions × (Attempts / Session) × (Delivered / Attempt) × AOV`, i.e. **traffic × conversion × AOV** with conversion = attempt rate × payment success. The change between two periods is split with the exact additive log-mean-Divisia (LMDI) formula, so the factor contributions sum to the total change (unit-tested in `tests/test_metrics.py`).

## 4. Where each definition lives in the code

| Definition | File |
|---|---|
| GMV, attribution, deduplication | `models/facts/fact_orders.sql`, `models/staging/stg_orders.sql` |
| Ads daily rollups | `models/marts/mart_ads_daily.sql` |
| Semantic-layer metric SQL (analyst) | `agent/semantic_layer.yaml` |
| 15 business questions | `sql/business_questions.sql` |
| DiD / incremental metrics | `analytics/incrementality.py` |
