"""FastAPI service exposing the AI analyst.

    POST /api/ask   {"question": "..."}  ->  {"answer": "<text>", "value": <number|label|null>, "sql": "<SQL run>"}

The three keys are ALWAYS present (value is null when there is no meaningful headline number; sql is "" when no SQL ran,
e.g. refusals and clarifying questions).  /api/ask/detail adds the result table and chart hint for richer clients.
"""
from __future__ import annotations

import json
import math

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from agent.text_to_sql import ask

api = FastAPI(title="Tomato Ads Analyst API", version="1.0",
              description="Read-only text-to-SQL analyst over the Tomato Boost ads warehouse.")
api.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


async def _question(request: Request) -> str:
    try:
        body = await request.json()
    except Exception:
        return ""
    if isinstance(body, dict):
        q = body.get("question")
        return q if isinstance(q, str) else ""
    return ""


@api.post("/api/ask")
async def api_ask(request: Request):
    q = await _question(request)
    try:
        res = ask(q)
        out = res.to_api()
    except Exception:  # never leak a stack trace; always honour the response contract
        out = {"answer": "Sorry, something went wrong while answering. Please try rephrasing the question.", "value": None, "sql": ""}
    out["value"] = _clean(out["value"])
    return JSONResponse(out)


@api.post("/api/ask/detail")
async def api_ask_detail(request: Request):
    q = await _question(request)
    res = ask(q)
    out = res.to_api()
    out["value"] = _clean(out["value"])
    out["status"] = res.status
    out["kind"] = res.kind
    out["table"] = json.loads(res.table.head(50).to_json(orient="records", date_format="iso")) if res.table is not None else None
    ch = dict(res.chart) if res.chart else None
    if ch and "data" in ch:
        ch["data"] = json.loads(ch["data"].to_json(orient="records"))
    out["chart"] = ch
    return JSONResponse(out)


@api.get("/api/health")
async def health():
    return {"status": "ok"}
