# Tomato Ads analytics · is Boost advertising actually incremental?

India AI Open · Round 2 · Data Analyst (Gen AI) · Scale. Six months, nine cities, 1.6 M rows: a warehouse, a causal analysis, two dashboards, a safe text-to-SQL analyst and a two-page readout.

| | |
|---|---|
| **Live app** (dashboards + AI analyst + API) | https://tomato-ads-analytics.onrender.com · `POST https://tomato-ads-analytics.onrender.com/api/ask` |
| **Executive readout (2 pages)** | [`reports/executive_readout.pdf`](reports/executive_readout.pdf) |
| **Full report** (readout + 1-page CFO memo + 15 answers) | [`reports/full_report.pdf`](reports/full_report.pdf) |
| **CFO memo** | [`reports/cfo_memo.pdf`](reports/cfo_memo.pdf) |
| **Walkthrough prep** | [`docs/walkthrough_prep.md`](docs/walkthrough_prep.md) |

## What we found

* **Sales' 3x ROAS is not causal.** Attributed (24 h last-click) ROAS is **3.12x**. A difference-in-differences on the staggered rollout (wave-1 advertisers vs not-yet-launched wave-2 advertisers) gives **incremental ROAS 0.60x (95% CI 0.40-0.80)**: only **~20%** of credited orders are truly new (2,028 incremental vs 10,180 credited, 1 Jun-26 Jul; p < 0.001). Parallel-trends pre-test p = 0.88, placebo ≈ 0, six designs land at 0.57-0.92x.
* **The week-21 dip is a bug.** Kolkata GMV fell 20.9% (-₹396 K) in week 21 (24-30 Aug). Android app 7.4.0 failed **64%** of UPI payments (606 of 940) vs a 1.5% norm; payment success explains 86% of the drop. Rain (240 mm) is a decoy. All-India GMV still rose 0.7% (festival week), hiding it. Loss ≈ ₹346 K.
* **What to change:** report incremental ROAS, cap CPC bids (~₹9.5; high bids buy no more incremental orders), target restaurants rated > 4.0 with higher AOV, hold city budgets (differences not significant), add payment-success canaries.

## Requirements map

| Req | Where |
|---|---|
| M1 models, tests, dictionary, metric definitions | `models/` (staging/dimensions/facts/marts + `schema.yml`), `pipeline/`, [`docs/data_dictionary.md`](docs/data_dictionary.md), [`docs/metric_definitions.md`](docs/metric_definitions.md), `tests/test_models.py` |
| M2 the 15 questions | `sql/business_questions.sql`, `analytics/answers.py`, `res_answers` table, dashboard page "15 business questions", appendix in the full report |
| M3 incrementality | `analytics/incrementality.py`, [`docs/methodology.md`](docs/methodology.md), dashboard page "Incrementality" |
| M4 week-21 root cause | `analytics/root_cause.py`, dashboard page "Week-21 root cause" |
| M5 dashboards | `dashboards/ads_dashboard.py` (date/city/restaurant/campaign filters), `dashboards/restaurant_dashboard.py` |
| M6 AI analyst | `agent/` (semantic layer YAML, planner, validator, executor, optional LLM fallback), `api.py`, [`docs/accuracy_evaluation.md`](docs/accuracy_evaluation.md) |
| M7 executive readout | `reports/build_report.py` → `reports/executive_readout.pdf` |
| Bonus | `analytics/optimizer.py`, `forecasting.py`, `anomalies.py` (dashboard page "Planning") |

## Quick start

```bash
pip install -r requirements.txt
# 1. get the data (130 MB, not committed): unzip tomato_ads_v1.zip into data/raw/
python -m pipeline.build          # raw CSV -> DuckDB star schema + 64 data tests + parquet exports   (~10 s)
python -m analytics.run_all       # DiD, week-21, answers, optimiser, forecast, anomalies -> res_* tables (~20 s)
python -m pytest -q               # 100+ tests
python -m evaluation.run_eval && python -m evaluation.run_heldout   # AI-analyst accuracy (writes docs/accuracy_evaluation.md)
python -m reports.build_report    # PDFs
uvicorn asgi:app --port 8000      # dashboards at http://localhost:8000, API at /api/ask
```

You do **not** need the raw data to run the app: the repo ships the parquet exports (15 MB) in `data/processed/`, and the app builds its DuckDB file from them on first start.

### The API

```bash
curl -s -X POST http://localhost:8000/api/ask -H "Content-Type: application/json" \
     -d '{"question": "Which city has the highest CTR?"}'
# {"answer":"Ahmedabad has the highest CTR: 3.33%.","value":"Ahmedabad","sql":"SELECT city, SUM(clicks) * 1.0 / ..."}
```

The response always contains `answer`, `value` (number, label or `null`) and `sql` (`""` when no SQL ran, e.g. refusals / clarifications). Ratios are fractions. Writes are refused, ambiguous questions get a clarifying question, unavailable data is reported as such. `POST /api/ask/detail` adds the result table and chart hint.

## Architecture

```
raw CSV → pipeline/build.py → DuckDB: staging → dims → facts (attribution) → marts → 64 tests
                                   ↓ analytics/run_all.py
                          res_* tables + parquet
   ┌────────────────┬───────────────────┬────────────────────────┬───────────────┐
 Streamlit pages   agent/ NL→SQL     api.py POST /api/ask     reports/*.pdf
   └──────────── asgi.py (st.App + extra routes): one process, one port ───────┘
```

* **Warehouse**: DuckDB star schema; tests in `models/schema.yml` run by `pipeline/data_tests.py`.
* **Semantic layer**: `agent/semantic_layer.yaml` defines every metric once; the planner, the validator's table allow-list and the optional LLM prompt all read it.
* **SQL safety**: `agent/sql_validator.py` (sqlglot AST: single SELECT, no write/DDL/command nodes, approved tables only, no file/system functions) + read-only DuckDB connection with external access disabled + LIMIT + 15 s timeout.
* **LLM**: optional. Set `LLM_API_KEY` (+ `LLM_BASE_URL`, `LLM_MODEL`) to enable a fallback for phrasings the planner cannot map; it only sees the semantic layer and its SQL goes through the same validator. Nothing paid or secret is required to run.

## Deployment (free)

See [`docs/deployment.md`](docs/deployment.md): Render (`render.yaml`) or Hugging Face Spaces (`Dockerfile`). One web service serves the UI and the API.

## Honest limitations

Advertisers self-selected into Boost (design mitigates but cannot remove this); the clean comparison window is 8 weeks; 9 cities is a small cluster count for the city-level check; GMV ≠ profit; the planner is rule-based on a semantic layer so unusual phrasings fall back to a clarification (or the optional LLM). Details in `docs/methodology.md` and the readout.

## Repo layout

```
app.py · asgi.py · api.py          Streamlit entrypoint · ASGI app (UI + API) · FastAPI routes
pipeline/   build.py, data_tests.py, db.py        warehouse build + dbt-style tests
models/     seeds, staging, dimensions, facts, marts, schema.yml
analytics/  incrementality, root_cause, answers, optimizer, forecasting, anomalies, panel (TWFE), run_all
agent/      semantic_layer.yaml, nlu, planner, recipes, sql_validator, executor, text_to_sql, llm
dashboards/ ads_dashboard, restaurant_dashboard, analysis_pages, analyst_page, common
evaluation/ independent pandas expected values + accuracy runners
reports/    build_report.py + PDFs + figures
sql/        business_questions.sql, analytical_queries.sql
tests/      models, metrics, agent, api, sql files, dashboards
docs/       data dictionary, metric definitions, methodology, accuracy evaluation, walkthrough prep, deployment
data/       raw/ (not committed) · processed/ (parquet exports + results)
```
