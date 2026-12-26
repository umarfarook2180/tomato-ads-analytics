"""Optional LLM fallback for questions the rule-based planner cannot map.

Disabled unless LLM_API_KEY is set. Works with any OpenAI-compatible endpoint (GitHub Models, Groq, Gemini's
OpenAI-compatible API, OpenRouter, Azure OpenAI...) via LLM_BASE_URL / LLM_MODEL, so a free tier is enough.
The model only ever sees the semantic layer (names, synonyms, definitions) - never row-level data - and whatever SQL it
writes goes through the same sqlglot validator, approved-table allow-list, LIMIT and timeout as everything else.
"""
from __future__ import annotations

import os
import re

from agent.executor import allowed_tables, semantic


def llm_enabled() -> bool:
    return bool(os.environ.get("LLM_API_KEY"))


def semantic_prompt() -> str:
    sem = semantic()
    lines = ["You write ONE read-only DuckDB SQL SELECT query to answer a question about Tomato Boost advertising data.",
             "Use only these tables and columns. Never write INSERT/UPDATE/DELETE/DDL. Return only SQL, no prose, no markdown fences.",
             "", "Business rules:"] + [f"- {r}" for r in sem["business_rules"]] + ["", "Tables:"]
    for name, m in sem["models"].items():
        dims = ", ".join(m.get("dimensions", []))
        lines.append(f"- {name}: {m['description']}" + (f" Columns/dimensions: {dims}." if dims else ""))
    lines += ["", "Metrics (use these exact SQL expressions on their model):"]
    for k, m in sem["metrics"].items():
        lines.append(f"- {k} [{m['model']}]: {m['sql']}  -- {m.get('description', m['label'])}")
    lines += ["", "Numeric columns on marts: gmv_inr, items_value_inr, spend_inr, clicks, impressions, attributed_orders, attributed_revenue_inr, "
                  "sessions, delivered_orders, orders_attempted, payment_failed_orders, rain_mm. Weeks are study weeks (week 21 = 24-30 Aug 2026).",
              f"Data range: {sem['data_range']['start']} to {sem['data_range']['end']}. 'Today' = {sem['reference_date']}."]
    return "\n".join(lines)


def _client():
    from openai import OpenAI
    return OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.environ.get("LLM_BASE_URL") or None, timeout=30)


def generate_sql(question: str, error: str | None = None, previous_sql: str | None = None) -> str:
    msgs = [{"role": "system", "content": semantic_prompt()}, {"role": "user", "content": question}]
    if error and previous_sql:
        msgs += [{"role": "assistant", "content": previous_sql},
                 {"role": "user", "content": f"That query failed validation or execution: {error}. Return a corrected single SELECT query only."}]
    resp = _client().chat.completions.create(model=os.environ.get("LLM_MODEL", "gpt-4o-mini"), messages=msgs, temperature=0)
    sql = resp.choices[0].message.content.strip()
    sql = re.sub(r"^```(?:sql)?|```$", "", sql, flags=re.M).strip()
    return sql
