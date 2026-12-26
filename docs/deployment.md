# Deployment guide (free)

The app is **one ASGI process** (`asgi.py`): the Streamlit dashboards/chat **and** `POST /api/ask` on the same port, so a single free web service satisfies "a live link that serves the dashboards and the AI analyst". No raw data is needed in production - the repo ships parquet exports (15 MB) and the app builds `tomato.duckdb` from them on first start (≈5 s).

> Streamlit Community Cloud runs `streamlit run`, which cannot host the extra `/api/ask` route. Use Render or Hugging Face Spaces below.

## 1. Publish to GitHub (public, created after the brief unlocked)

```bash
cd tomato-ads-analytics
git init -b main            # already done if you cloned this folder with its .git
git add -A && git commit -m "Tomato Ads analytics"
# create a NEW PUBLIC repo on github.com (the brief requires it was created after 21 Dec 12:00 AM), then:
git remote add origin https://github.com/<you>/tomato-ads-analytics.git
git push -u origin main
```

Nothing sensitive is committed: no raw data (`data/raw/` is git-ignored), no DuckDB file, no secrets. The repo is ~20 MB.

## 2a. Render (free web service)

1. render.com → New → Blueprint → select the repo (it reads `render.yaml`), or New → Web Service with
   * Build command: `pip install -r requirements.txt`
   * Start command: `uvicorn asgi:app --host 0.0.0.0 --port $PORT`
   * Health check path: `/api/health`
2. Wait for the first deploy (~3-5 min). Free instances sleep after ~15 min idle; the first request after sleep takes ~30-60 s - **open the link once before the walkthrough / grading window** (or use an uptime pinger on `/api/health`).
3. Test:
   ```bash
   curl -s -X POST https://<service>.onrender.com/api/ask -H "Content-Type: application/json" -d '{"question":"What was total ad spend?"}'
   ```

## 2b. Hugging Face Spaces (free, no sleep on CPU basic for public spaces with traffic)

1. New Space → SDK **Docker** → push the repo (the `Dockerfile` listens on `$PORT=7860`).
2. The Space URL is `https://<user>-<space>.hf.space`; the API is `POST /api/ask` on the same host.

## 3. Optional LLM fallback (not required)

Set environment variables in the host's dashboard (never commit them): `LLM_API_KEY`, `LLM_BASE_URL` (any OpenAI-compatible endpoint - GitHub Models, Groq, Gemini's OpenAI-compatible API, OpenRouter free tiers), `LLM_MODEL`. Without them the analyst runs entirely on the rule-based planner and still answers all documented questions.

## 4. Pre-submission checklist

* [ ] Repo is **public** and was **created after 21 Dec**.
* [ ] Open the live link in an **incognito window**: Executive summary loads; Ads dashboard filters change numbers; AI analyst answers; `/api/health` returns `{"status":"ok"}`.
* [ ] `curl -X POST <url>/api/ask -d '{"question":"Which city has the highest CTR?"}'` returns `answer`, `value`, `sql`.
* [ ] Report link: upload `reports/full_report.pdf` (readout + CFO memo + 15 answers) to Google Drive/Notion → "anyone with the link can view". (`reports/executive_readout.pdf` is the 2-page version.)
* [ ] Numbers in the report match the dashboard: all are generated from the same `res_*` tables (`python -m analytics.run_all && python -m reports.build_report`).
* [ ] Links lock on submit - verify them first.
