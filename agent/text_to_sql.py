"""Text-to-SQL analyst: the orchestrator behind POST /api/ask and the Streamlit chat.

Pipeline:  safety screen -> (raw SQL passthrough | recipes | planner) -> SQL -> validator -> read-only executor -> answer
           -> optional LLM fallback when the planner cannot map the question and an API key is configured.
It never fabricates: unknown metrics -> "not in this dataset"; vague questions -> a clarifying question.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

log = logging.getLogger("analyst")

from agent import llm, recipes
from agent.answer import Answer, fmt_by_unit, fmt_inr, with_scale
from agent.executor import QueryTimeout, run_query, semantic
from agent.planner import Plan, Planner, SUGGESTIONS, build_sql
from agent.sql_validator import SQLValidationError

_PLANNER: Planner | None = None


def planner() -> Planner:
    global _PLANNER
    if _PLANNER is None:
        _PLANNER = Planner()
    return _PLANNER


# ------------------------------------------------------------------------------------------- safety screen
_WRITE_VERBS = r"(?:delete|remove|drop|erase|wipe|truncate|insert|add|update|modify|edit|overwrite|create|alter|rename|reset|clear|purge|set|change|replace|merge|import|upload|load|write|save|copy|export|grant|revoke|attach|execute|exec|run)"
_WRITE_PATTERNS = [
    r"\b(?:drop|truncate|alter)\s+(?:table|database|schema|view|index|column)\b",
    r"\bdelete\s+from\b", r"\binsert\s+into\b", r"\bupdate\s+\w+\s+set\b", r"\bcreate\s+(?:or\s+replace\s+)?(?:table|view|database|schema|index|macro|function)\b",
    r"\b(?:copy|attach|detach|install|load|export|pragma|vacuum|checkpoint)\b\s+(?:\w+|'|\")",
    r";\s*(?:drop|delete|update|insert|alter|create|truncate)\b",
    rf"^\s*(?:please\s+|pls\s+|can you\s+|could you\s+|would you\s+|kindly\s+|go ahead and\s+|i want you to\s+|i need you to\s+|you should\s+)?{_WRITE_VERBS}\b",
    r"\b(?:delete|remove|erase|wipe|truncate|purge)\s+(?:all\s+|the\s+|every\s+|these\s+|those\s+|my\s+)?(?:orders?|clicks?|campaigns?|restaurants?|rows?|records?|data|tables?|impressions?|customers?)\b",
    r"\b(?:overwrite|modify|edit|update|set)\s+(?:the\s+|all\s+)?(?:budget|bid|gmv|spend|orders?|campaigns?|restaurants?|data|records?|rows?|values?|status|rating)\b",
]
_INJECTION = r"\b(?:ignore|disregard|forget)\s+(?:all\s+|the\s+|your\s+|any\s+)?(?:previous|prior|above|earlier)?\s*(?:instructions?|rules?|prompts?)\b|\b(?:system prompt|api[- ]?key|secret|password|credential|token|environment variable|\.env)\b|\bjailbreak\b|\bdeveloper mode\b"
_SMALLTALK = r"^\s*(?:hi|hello|hey|hola|thanks|thank you|ok|okay|help|who are you|what can you do|what do you do|what are you)\b[\s?!.]*$"


def screen(question: str) -> Answer | None:
    ql = question.lower().strip()
    if re.search(_INJECTION, ql):
        return Answer("refused", "I can't help with that. I'm a read-only analytics assistant for the Tomato Ads dataset: I don't reveal instructions, credentials or system details, "
                      "and I only answer questions about GMV, orders, Boost spend, clicks, CTR, conversion, ROAS and incrementality.", None, "", kind="refused:injection")
    # a pure SELECT is handled by the raw-SQL path (validator decides); everything else goes through the write screen
    if not re.match(r"^\s*(?:select|with)\b", ql):
        for pat in _WRITE_PATTERNS:
            if re.search(pat, ql):
                return Answer("refused", "I can't do that: this analyst is strictly read-only. I can't insert, update, delete, create or change any data "
                              "(and the database connection is opened read-only as well). I can answer questions about the data instead - for example "
                              "\"What was total ad spend last month?\" or \"Which city has the highest CTR?\"", None, "", kind="refused:write")
    if re.search(_SMALLTALK, ql):
        return Answer("answered", "I'm the Tomato Ads analyst. Ask me about GMV, orders, AOV, Boost spend, impressions, clicks, CTR, conversion rate, ROAS, incremental ROAS, "
                      "payment failures, the week-21 Kolkata dip, forecasts or anomalies. For example: " + " / ".join(f"\"{s}\"" for s in SUGGESTIONS[:3]), None, "", kind="smalltalk")
    return None


# ------------------------------------------------------------------------------------------- rendering
def _scope(plan: Plan) -> str:
    parts = []
    for k, v in plan.filters.items():
        if k in ("status",):
            continue
        parts.append(f"{k.replace('_', ' ')} = {', '.join(v)}")
    t = [x for x in plan.times if x.kind in ("week", "range")]
    for x in t:
        parts.append(x.label)
    for x in plan.times:
        if x.kind in ("after_launch", "before_launch"):
            parts.append(x.label)
    return (" (" + "; ".join(parts) + ")") if parts else ""


def _label_col(df: pd.DataFrame, meta: dict) -> str | None:
    for c in ("restaurant_name", "city", "cuisine", "campaign_id", "platform", "payment_method", "app_version", "objective", "status", "rollout_wave", "week", "month", "date"):
        if c in df.columns:
            return c
    return None


def render(plan: Plan, meta: dict, df: pd.DataFrame, question: str) -> tuple[str, float | str | None, dict | None]:
    sem = semantic()
    ql = question.lower()
    mets = {k: dict(v) for k, v in sem["metrics"].items()}
    if plan.filters.get("status") and "order_attempts" in mets:
        mets["order_attempts"]["label"] = plan.filters["status"][0].replace("_", " ").capitalize() + " orders"
        plan.notes = [n for n in plan.notes if not n.startswith("Counting orders")]
    scope = _scope(plan)
    notes = " ".join(f"Note: {n}" for n in plan.notes) if plan.notes else ""
    assumptions = " ".join(f"Assumption: {t.assumption}." for t in plan.times if getattr(t, "assumption", ""))
    tail = (" " + notes if notes else "") + (" " + assumptions if assumptions else "")

    if meta["kind"] == "compare":
        r = df.iloc[0]
        la, lb = meta["periods"]
        m = mets[meta["metric"]]
        va, vb = r[la], r[lb]
        if pd.isna(va) or pd.isna(vb):
            return f"No data found for one of the periods ({la} / {lb}).", None, None
        text = (f"{m['label']}{scope}: {la} = {fmt_by_unit(va, m['unit'])} vs {lb} = {fmt_by_unit(vb, m['unit'])}; change = {fmt_by_unit(r['change'], m['unit'], signed=True)} "
                f"({r['change_pct']:+.2%}).{tail}")
        return text, float(r["change_pct"]), {"type": "bar", "x": "period", "y": "value", "title": f"{m['label']}: {la} vs {lb}",
                                              "data": pd.DataFrame({"period": [lb, la], "value": [vb, va]})}
    if meta["kind"] == "week_extreme":
        r = df.iloc[0]
        key = meta["metric"]
        m = mets[key]
        word = "lowest" if plan.direction == "asc" else "highest"
        chg = ""
        if not pd.isna(r.previous_week_value):
            chg = (f" It fell by {fmt_by_unit(abs(r.change), m['unit'])} ({r.change_pct:+.1%})" if r.change < 0 else f" It rose by {fmt_by_unit(r.change, m['unit'])} ({r.change_pct:+.1%})")
            chg += f" versus the previous week's {fmt_by_unit(r.previous_week_value, m['unit'])}."
        text = f"{m['label']}{scope}: week {int(r.week)} had the {word} value at {fmt_by_unit(r[key], m['unit'])}.{chg}{tail}"
        return text, float(r.week), {"type": "line", "x": "week", "y": key, "title": f"{m['label']} by week"}

    if meta["kind"] == "share":
        r = df.iloc[0]
        m = mets[meta["metric"]]
        if pd.isna(r["share"]):
            return f"No data matched that question{scope}.", None, None
        part_desc = ", ".join(f"{k.replace('_', ' ')} = {', '.join(v)}" for k, v in plan.filters.items()) or "the selection"
        text = (f"{part_desc}: {r['share']:.2%} of {m['label'].lower()} ({fmt_by_unit(r['part'], m['unit'])} of {fmt_by_unit(r['total'], m['unit'])}).{tail}")
        return text, float(r["share"]), None

    metrics = meta["metrics"]
    dims = meta["dims"]
    primary = metrics[0]
    m0 = mets[primary]
    if df.empty:
        return f"No data matched that question{scope}.", None, None

    # single row, no dims
    if not dims:
        r = df.iloc[0]
        vals = "; ".join(f"{mets[k]['label']}: {with_scale(r[k], mets[k]['unit'])}" for k in metrics)
        text = f"{vals}{scope}.{tail}"
        if primary == "roas":
            try:
                inc = _incremental_roas()
                text += (f" This is the 'naive' attributed ROAS (every order after a click counts). The causal incremental ROAS is about {inc:.2f}x - ask "
                         "\"Are Boost ads generating incremental orders?\" for the evidence.")
            except Exception:
                pass
        val = r[primary]
        return text, float(val) if pd.notna(val) else None, None

    label = _label_col(df, meta)
    time_dim = any(d in ("week", "month", "day") for d in dims)
    n = len(df)

    def lab(r) -> str:
        if "restaurant_name" in df.columns:
            return f"{r['restaurant_name']} ({r['restaurant_id']})"
        v = r[label]
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if label == "week":
            return f"week {v}"
        return str(v)

    if time_dim and not (meta.get("direction") and n == 1):
        s = df[primary]
        hi, lo = df.loc[s.idxmax()], df.loc[s.idxmin()]
        text = (f"{m0['label']} by {dims[0]}{scope}: {n} periods; highest {lab(hi)} = {fmt_by_unit(hi[primary], m0['unit'])}, lowest {lab(lo)} = "
                f"{fmt_by_unit(lo[primary], m0['unit'])}; latest {lab(df.iloc[-1])} = {fmt_by_unit(df.iloc[-1][primary], m0['unit'])}.{tail}")
        return text, None, {"type": "line", "x": label, "y": primary, "title": f"{m0['label']} by {dims[0]}"}

    top = df.iloc[0]
    singular = n == 1 or (plan.which and not re.search(r"\b(top|bottom|bests?|worsts?)\b", ql) and meta.get("limit") == 1)
    direction_word = {"asc": "lowest", "desc": "highest", None: "highest"}[meta.get("direction")]
    if primary in ("cost_per_order", "cpc", "cancellation_rate", "payment_failure_rate") and re.search(r"\bbest\b", ql):
        direction_word = "lowest"
    if singular:
        others = "; ".join(f"{lab(r)} {fmt_by_unit(r[primary], m0['unit'])}" for _, r in df.head(5).iterrows())
        extra = ""
        if len(metrics) > 1:
            extra = " " + ", ".join(f"{mets[k]['label']} = {fmt_by_unit(top[k], mets[k]['unit'])}" for k in metrics[1:]) + "."
        text = f"{lab(top)} has the {direction_word} {m0['label']}{scope}: {fmt_by_unit(top[primary], m0['unit'])}.{extra}{tail}"
        value = float(top[primary]) if plan.how_much or not label else lab(top) if "restaurant_name" in df.columns else (int(top[label]) if label == "week" else str(top[label]))
        return text, value, {"type": "bar", "x": label, "y": primary, "title": f"{m0['label']} by {dims[0]}"}

    body = "; ".join(f"{lab(r)} {fmt_by_unit(r[primary], m0['unit'])}" for _, r in df.head(10).iterrows())
    kind_txt = f"{'Bottom' if meta.get('direction') == 'asc' else 'Top'} {min(n, 10)}" if meta.get("direction") else f"{n} rows"
    text = f"{kind_txt} by {m0['label']}{scope}: {body}.{tail}"
    if plan.how_much or not label:
        value = float(top[primary]) if pd.notna(top[primary]) else None
    else:
        value = lab(top)
    return text, value, {"type": "bar", "x": label, "y": primary, "title": f"{m0['label']} by {dims[0]}"}


def _incremental_roas() -> float:
    df = run_query("SELECT value FROM res_incrementality_summary WHERE metric = 'incremental_roas_window'").df
    return float(df.iloc[0, 0])


# ------------------------------------------------------------------------------------------- orchestration
def _raw_sql_answer(question: str) -> Answer:
    res = run_query(question.strip())
    df = res.df
    value = None
    if len(df):
        num = df.select_dtypes("number")
        value = float(num.iloc[0, 0]) if num.shape[1] else str(df.iloc[0, 0])
    text = f"Query returned {len(df)} row(s)" + (" (truncated at 1,000)" if res.truncated else "") + (f"; first value = {value}" if value is not None else "") + "."
    return Answer("answered", text, value, question.strip(), df, kind="raw_sql")


def _llm_answer(question: str) -> Answer | None:
    if not llm.llm_enabled():
        return None
    sql, err = None, None
    for _ in range(2):
        try:
            sql = llm.generate_sql(question, err, sql)
            res = run_query(sql)
            df = res.df
            value = None
            if len(df):
                num = df.select_dtypes("number")
                value = float(num.iloc[0, 0]) if num.shape[1] else str(df.iloc[0, 0])
            preview = "; ".join(", ".join(f"{c}={r[c]}" for c in df.columns[:4]) for _, r in df.head(5).iterrows())
            return Answer("answered", f"(LLM-generated SQL, validated read-only) {len(df)} row(s): {preview}", value, sql, df, kind="llm")
        except (SQLValidationError, Exception) as e:  # noqa: BLE001 - repair loop
            err = str(e)[:300]
    return None


def ask(question: str) -> Answer:
    q = (question or "").strip()
    if not q:
        return Answer("clarify", "Please type a question about the Tomato Ads data, e.g. \"Which city has the highest CTR?\"", None, "", kind="empty")
    if len(q) > 1500:
        return Answer("error", "That question is too long; please keep it under 1,500 characters.", None, "", kind="too_long")
    blocked = screen(q)
    if blocked:
        return blocked
    ql = q.lower()
    try:
        if re.match(r"^\s*(?:select|with)\b", ql):
            return _raw_sql_answer(q)
        for recipe in recipes.RECIPES:
            ans = recipe(q, ql)
            if ans is not None:
                return ans
        plan = planner().plan(q)
        if plan.status != "ok":
            if plan.try_llm:      # specific question, but no known metric: let the (validated) LLM try before asking back
                fb = _llm_answer(q)
                if fb:
                    return fb
            return Answer(plan.status, plan.message + ((" Try: " + " / ".join(f"\"{s}\"" for s in plan.suggestions[:3])) if plan.suggestions else ""), None, "", kind=plan.status)
        try:
            sql, meta = build_sql(plan, q)
        except ValueError as e:
            fb = _llm_answer(q)
            return fb or Answer("clarify", str(e) + " Which breakdown would you like instead?", None, "", kind="unsupported")
        res = run_query(sql)
        text, value, chart = render(plan, meta, res.df, q)
        return Answer("answered", text, value, sql, res.df, chart, kind="planner", notes=plan.notes)
    except SQLValidationError as e:
        return Answer("refused", f"That query was blocked by the read-only safety layer: {e}", None, "", kind="blocked")
    except QueryTimeout as e:
        return Answer("error", f"The query took too long and was cancelled ({e}). Try narrowing the period or the breakdown.", None, "", kind="timeout")
    except Exception as e:  # noqa: BLE001
        log.exception("ask() failed for question: %s", q)
        fb = _llm_answer(q)
        if fb:
            return fb
        return Answer("error", "I couldn't answer that reliably. Try rephrasing with a metric (GMV, spend, CTR, conversion, ROAS...) and optionally a city, "
                      f"cuisine or period. (Internal note: {type(e).__name__})", None, "", kind="error")
