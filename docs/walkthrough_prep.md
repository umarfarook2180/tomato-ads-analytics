# Walkthrough preparation (20-minute AI walkthrough)

Read this once, then open the code next to it. Every claim below points at a file you should be able to scroll to.

## 1. The 2-minute story
Tomato sells Boost (pay-per-click ads). Sales says ROAS is 3x; restaurants say ads just take orders they'd get anyway. **Both are measuring different things.** 3.12x is *attributed* (every order within 24 h of a click). Using the staggered rollout as a natural experiment, the *incremental* return is **0.60x (CI 0.40-0.80)**: only ~20% of credited orders are new. Separately, the "week-21 dip" is a Kolkata-only payment bug (Android 7.4.0 failed 64% of UPI payments), not a demand or ads effect. I built the warehouse, the causal analysis, two dashboards, a safe text-to-SQL analyst with `POST /api/ask`, and a 2-page readout.

## 2. Architecture (draw this)
```
raw CSV ─ pipeline/build.py ─► DuckDB (staging → dims → facts → marts) ─ 64 tests (models/schema.yml)
                                    │
             analytics/run_all.py ──┤ incrementality · root_cause · answers · optimizer · forecasting · anomalies
                                    ▼
                         res_* tables + parquet (data/processed)
          ┌──────────────┬──────────────────┬───────────────────────┬──────────────┐
   dashboards/*.py   agent/ (NL→SQL)    api.py (POST /api/ask)   reports/build_report.py → PDF
          └──────────── asgi.py: one process, one port (st.App + extra routes) ────────────┘
```
Why DuckDB: analytical SQL on 1.6M rows in milliseconds, one file, zero server. Why one ASGI app: free hosting gives you one URL, and the grader needs `/api/ask` *and* the dashboards on it.

## 3. Dataset structure and traps
7 files, 1.6M rows. Traps found: 1,200 duplicate order IDs; 4 city aliases; NULL customers (can't attribute); clicks 1-3 days before a campaign's `start_date`; spend above daily budget on 1,408 campaign-days; the "calendar week" ambiguity (week 21 only makes sense counted from 6 Apr). `docs/data_dictionary.md` lists them all with treatment.

## 4. Star schema
Facts: `fact_orders` (grain: order attempt; carries attribution), `fact_clicks`, `fact_impressions` (campaign×day), `fact_sessions`, `fact_city_calendar`. Dims: `dim_city` (wave, launch date), `dim_restaurant`, `dim_campaign`, `dim_date` (study_week). Marts denormalise for dashboards/analyst. Tests: unique, not-null, relationships, accepted values/ranges, metric sanity (`viewable ≤ impressions`, `clicks ≤ impressions`, discount ≤ item value, GMV ≥ 0, attribution lag ∈ [0, 24 h]) - run by `pipeline/data_tests.py`, enforced by `tests/test_models.py`.

## 5. Metric definitions (know the table in `docs/metric_definitions.md` cold)
GMV = delivered items value. CTR = clicks / **served** impressions. Attribution = same customer + restaurant, last click, **24 h**. Conversion = attributed delivered orders / clicks. ROAS = attributed revenue / spend. Incremental ROAS = DiD incremental GMV / spend. Week 1 = Mon 6 Apr. Each has a stated reason and a sensitivity (e.g. ROAS ranges 0.13x→3.8x with the attribution window - which is itself a finding).

## 6. Difference-in-differences - say it simply
*Before/after* is confounded by time; *treated vs control* is confounded by who is treated. DiD takes the **change** in the treated group minus the **change** in the control group, so anything common to both (seasonality, festivals, rain) drops out. Here: treated = wave-1 advertisers (Boost from June), control = wave-2 advertisers (Boost not yet available, but the same *kind* of restaurant that chooses to buy). Estimate: **+0.27 orders per live restaurant-day**; × 7,572 live days ≈ 2,028 incremental orders vs 10,180 credited → incremental share ≈ 20%; incremental revenue ₹11.4 L on ₹19.0 L spend → 0.60x.

**Parallel trends** = without Boost, the two groups would have moved together. We can't prove it, but we test: (1) eight pre-launch weeks look parallel; (2) event-study lead coefficients are jointly zero (p = 0.88); (3) no linear pre-trend (p = 0.76); (4) placebo launch date → 0 effect (p = 0.89). **Confidence interval**: effect ± 1.96 × clustered SE → ROAS 0.40-0.80. **Clustering**: shocks are correlated within a restaurant, so naive SEs would be too small. **9-city design**: too few clusters for asymptotics, so we use t(8) and randomisation inference (126 placebo assignments) - and say openly it can't reject zero by itself (p = 0.10).

## 7. Week-21 root cause - the proof chain
City×week → only Kolkata −20.9%. LMDI decomposition → traffic −1.4%, attempt rate +0.4%, AOV −2.2%, **payment success −18.3%** (86% of the drop). Segment → Android 7.4.0 × UPI = 606/940 failed (64.5%) vs 1.5% baseline; card/wallet/COD on the same build were fine, other versions fine. Timeline → starts 24 Aug, ends 30 Aug when 7.4.1 ships. Lost GMV ≈ ₹346k. Rain (240 mm) is the decoy: sessions and attempts were flat and, across cities, rain is associated with *more* orders. All-India GMV rose 0.7% because festival-week demand elsewhere masked it - **a national KPI hid a city-level incident**, which is why the anomaly alerts are per city × metric.

## 8. AI text-to-SQL architecture
`agent/text_to_sql.py::ask` → (1) **safety screen** (write verbs, injection, secrets) → (2) raw `SELECT` passthrough *or* **recipes** (`recipes.py`: root cause, incrementality, budget, forecast, anomalies, top-share, definitions) *or* **planner** (`planner.py` + `nlu.py`: metric/dimension/time/filter extraction from the YAML semantic layer, then SQL generation) → (3) **validator** → (4) **executor** (read-only connection, LIMIT, 15 s timeout) → (5) answer text + headline value + chart hint. Optional **LLM fallback** (`llm.py`) only if `LLM_API_KEY` is set; it sees only the semantic layer, and its SQL goes through the same validator. Why a planner first? Deterministic, auditable, free, and 100% consistent with the dashboards; an LLM is used where it adds value (open-ended phrasing), not for arithmetic.

### SQL safety (be ready to demo this)
`agent/sql_validator.py` parses with **sqlglot**: exactly one statement; root must be SELECT/UNION; no Insert/Update/Delete/Drop/Create/Alter/Copy/Pragma/Set/Attach/Command nodes anywhere in the tree; every table must be an approved name (so `read_csv(...)`, `information_schema`, `main.x`, table functions are rejected); no file/system functions. Defence in depth: DuckDB opened `read_only=True`, `enable_external_access=false`, `lock_configuration=true`, result cap 1,000 rows, 15 s timeout via `interrupt()`. A keyword blacklist would block `WHERE city = 'Delete'` and miss `read_csv`; a parser does neither (see `tests/test_agent.py`).

### Ambiguity and refusal policy
Vague questions ("How are we doing?", "best restaurants") → a clarifying question, `value: null`. Unavailable data (profit, December) → explicit "not in this dataset". Relative dates ("last month") are resolved against the last data date (4 Oct → September) and **the assumption is printed in the answer**. Writes → refused, `sql: ""`.

## 9. One incorrect AI answer and how it was handled (real, from development)
* **Question:** "What is the ROAS of Boost the way sales measures it?"
* **Wrong answer:** the analyst returned the *definition text* of ROAS with `value: null` instead of 3.12. Root cause: a "definition" recipe matched the phrase "what is" + "measures". A second variant of the bug mis-read "sales" as a GMV synonym and returned both ROAS and GMV.
* **Detection:** my own 20-question evaluation compared `value` with an independent pandas recomputation (`evaluation/expected.py`), not just whether text came back.
* **Fix:** definition recipe now requires explicit definitional phrasing ("define", "how is X calculated"); the planner strips "the way sales measures it" before metric matching. A regression test pins it.
* **Second example:** held-out question "How many clicks did Boost get in August?" was routed to the incrementality recipe because my regex matched "did … Boost". First held-out run was **20/27 (74%)**; the root causes (not question-specific patches) were fixed and the set re-run (27/27, but it is now a dev set). See `docs/accuracy_evaluation.md`.

## 10. Limitations and what I'd do next
Self-selection; 8-week clean window; 9 cities; GMV not profit; attribution is a modelling choice; the planner is regex/semantic-layer based so unusual phrasings fall through to "rephrase"/LLM fallback; no authentication/rate limiting on the public API; forecast excludes future festivals. Next: randomised holdout, margin data for incremental profit, synthetic control as a further robustness check, an LLM router evaluated on a larger hidden set.

## 11. Likely interviewer questions (simple, correct answers)

**Why is 3.12x wrong?** It isn't *wrong*, it's *not causal*: it credits Boost with every order that follows a click, including customers who were already going to order. 3.12x answers "how much revenue touches an ad click"; 0.60x answers "how much revenue exists *because* of ads".

**Why does the DiD control group still advertise?** Because restaurants that buy Boost differ from those that don't; using future adopters as controls keeps the selection mechanism equal in both groups and isolates timing.

**What if wave 2 had a shock in June?** It would bias the estimate; mitigated by pre-trends, a placebo, rain/festival controls, the all-restaurant design, and the second-wave replication all pointing to 0.6-0.9x. It can't be fully ruled out - hence the recommended randomised holdout.

**Why not synthetic control?** With 4 treated and 5 control cities, donor pool is tiny and restaurant-level data gives far more power; I used randomisation inference on cities as the small-sample-valid alternative. Synthetic control is a good extension.

**Why 24 hours?** Orders cluster 6-24 h after clicks and 24 h reproduces sales' 3x; I show ROAS for 1 h-7 d. The causal estimate doesn't depend on the window.

**How do you know incremental ≠ 0?** Restaurant-level p < 0.001, CI of the effect excludes zero (0.18-0.36 orders/day); the 9-city check alone has p ≈ 0.06-0.10, which I report instead of hiding.

**Why are CIs on ROAS asymmetric/wide?** They are the coefficient's CI scaled by live-days × AOV / spend. Segment CIs are wider because each segment has fewer restaurant-days.

**Why clustered standard errors?** Observations of the same restaurant are correlated over time; ignoring this overstates precision.

**What's the week-21 planted cause?** Android 7.4.0 in Kolkata, UPI payment failures 64%, 24-29 Aug, replaced by 7.4.1 on 30 Aug. Rain is a distractor.

**How is the analyst safe?** Parser-based validator + approved tables + read-only external-access-disabled connection + LIMIT + timeout. Show `tests/test_agent.py`.

**What would you change with another week?** Hidden-set evaluation of the LLM fallback, synthetic control, margin-based incremental profit, auth/rate limits on the API, CI/CD that rebuilds the warehouse on data drops.

**Explain LMDI.** A log-mean Divisia decomposition: for a product of factors it splits the total change into additive pieces that sum exactly to the total, weighting each factor's log change by the logarithmic mean of start/end values. I unit-tested the identity.

**Why DuckDB?** Columnar, in-process, standard SQL with window functions, reads parquet; the whole warehouse is one file, so deployment is trivial.
