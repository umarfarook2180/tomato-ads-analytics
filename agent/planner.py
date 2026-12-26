"""Rule-based planner: natural-language question -> structured Plan -> SQL over the semantic layer.

The planner is the high-precision path. It never invents a metric: every metric, dimension, synonym and table comes
from agent/semantic_layer.yaml. Anything it cannot map confidently becomes a clarification question, an
"unavailable in this dataset" message, or is handed to the optional LLM fallback.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent import nlu
from agent.executor import semantic

GENERIC_OF = {   # generic count metrics that a ratio metric already implies (do not double-report them)
    "orders": {"cancellation_rate", "payment_failure_rate", "aov", "session_conversion", "conversion_rate", "click_to_order_share", "attributed_orders"},
    "order_attempts": {"cancellation_rate", "payment_failure_rate"},
    "clicks": {"ctr", "viewable_ctr", "conversion_rate", "click_to_order_share", "cpc", "attributed_orders", "cost_per_order", "roas"},
    "impressions": {"ctr", "viewable_ctr", "viewable_impressions"},
    "customers": set(),
    "campaigns": {"advertisers"},
    "attributed_orders": {"conversion_rate", "click_to_order_share", "cost_per_order"},
    "ad_spend": {"roas", "cpc", "cost_per_order", "budget_utilization"},
    "gmv": {"aov"},
    "sessions": {"session_conversion"},
}
LOWER_IS_BETTER = {"cpc", "cost_per_order", "cancellation_rate", "payment_failure_rate"}


@dataclass
class Plan:
    status: str = "ok"                 # ok | clarify | unavailable
    message: str = ""
    metrics: list[str] = field(default_factory=list)
    dims: list[str] = field(default_factory=list)
    filters: dict[str, list[str]] = field(default_factory=dict)
    times: list = field(default_factory=list)
    direction: str | None = None
    limit: int | None = None
    which: bool = False
    how_much: bool = False
    want_change: bool = False
    compare: bool = False
    share: bool = False
    share_mode: bool = False
    try_llm: bool = False
    status_words: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


SUGGESTIONS = [
    "What was total GMV over the six months?",
    "Which city has the highest CTR?",
    "Which cuisine converts clicks to orders best?",
    "Are Boost ads generating incremental orders?",
    "Why did GMV decrease in week 21?",
]


class Planner:
    def __init__(self):
        self.sem = semantic()
        self.metrics = self.sem["metrics"]
        pairs = []
        for key, m in self.metrics.items():
            for syn in m.get("synonyms", []) + [m["label"].lower()]:
                pairs.append((syn.lower(), key))
        self.metric_syns = sorted(set(pairs), key=lambda p: -len(p[0]))
        self.dim_syns = {k: [s.lower() for s in v["synonyms"]] for k, v in self.sem["dimensions"].items()}
        self.city_aliases = self.sem["city_aliases"]

    # ------------------------------------------------------------------ metrics
    def find_metrics(self, q: str) -> list[str]:
        q = re.sub(r"\b(?:the way|how|as|like)\s+(?:the\s+)?sales(?:\s+team)?\s+(?:measures?|reports?|calculates?|computes?|defines?|counts?)(?:\s+it)?\b", " ", q, flags=re.I)
        q = re.sub(r"\bsales'?s?\s+(?:definition|number|claim|team)\b", " ", q, flags=re.I)
        ql = " " + q.lower() + " "
        hits: list[tuple[int, str]] = []
        for syn, key in self.metric_syns:
            for m in re.finditer(rf"(?<![\w-]){re.escape(syn)}(?![\w-])", ql):
                hits.append((m.start(), key))
                ql = ql[:m.start()] + " " * (m.end() - m.start()) + ql[m.end():]
        hits.sort()
        keys: list[str] = []
        for _, k in hits:
            if k not in keys:
                keys.append(k)
        # drop generic metrics that a more specific ratio metric already implies
        out = [k for k in keys if not any(other in GENERIC_OF.get(k, set()) for other in keys if other != k)]
        return out or keys

    # ------------------------------------------------------------------ dimensions
    def find_dims(self, q: str) -> list[str]:
        ql = q.lower()
        dims: list[str] = []
        for dim, syns in self.dim_syns.items():
            for s in sorted(syns, key=len, reverse=True):
                es = re.escape(s)
                pats = [
                    rf"\b(?:which|what)\s+(?:\w+\s+){{0,2}}?{es}\b",
                    rf"\b(?:top|bottom|lowest|highest|best|worst)\s+(?:\d+\s+)?(?:\w+\s+)?{es}\b",
                    rf"\b(?:by|per|across|each|every|for each|group by|split by|breakdown by|broken down by|grouped by|wise)\s+(?:the\s+)?{es}\b",
                    rf"\b{es}[- ]wise\b",
                ]
                if any(re.search(p, ql) for p in pats):
                    if dim not in dims:
                        dims.append(dim)
                    break
        if re.search(r"\b(weekly|week over week|week-over-week|wow)\b", ql) and "week" not in dims:
            dims.append("week")
        if re.search(r"\b(monthly|month over month|month-over-month|mom)\b", ql) and "month" not in dims:
            dims.append("month")
        if re.search(r"\b(daily|day by day|day-by-day)\b", ql) and "day" not in dims:
            dims.append("day")
        if re.search(r"\b(trend|over time)\b", ql) and not dims:
            dims.append("week")
        # "which restaurant" style questions that name a dimension word further away
        return dims

    # ------------------------------------------------------------------ main
    def plan(self, q: str) -> Plan:
        p = Plan()
        ql = q.lower().strip()
        p.metrics = self.find_metrics(q)
        p.dims = self.find_dims(q)
        # words like "campaigns"/"restaurants" name the breakdown, not a count metric, when another metric is present
        if len(p.metrics) > 1:
            drop = {"campaigns": "campaign", "advertisers": "restaurant", "customers": "customer", "restaurants": "restaurant"}
            p.metrics = [k for k in p.metrics if not (k in drop and drop[k] in p.dims)] or p.metrics
        p.times = nlu.parse_times(q)
        # "from week 10 to week 11" with a change word means two periods to compare, not a range to sum
        split = []
        for t in p.times:
            if t.kind == "week" and len(t.weeks) > 1 and re.search(r"\b(?:change|changed|grow\w*|compar\w*|vs|versus|differ\w*|increase\w*|decrease\w*)\b", ql):
                last, first = t.weeks[-1], t.weeks[0]       # "from week 10 to week 11": current period first, base period second
                split += [nlu.TimeSpec("week", f"week {last}", weeks=(last,)), nlu.TimeSpec("week", f"week {first}", weeks=(first,))]
            else:
                split.append(t)
        p.times = split
        p.direction = nlu.ranking_direction(q)
        p.limit = nlu.top_n(q)
        p.how_much = bool(re.search(r"\bhow (?:much|many)\b|\bwhat (?:amount|number)\b", ql))
        p.which = bool(re.search(r"\b(?:which|what)\s+(?:\w+\s+){0,2}?(?:city|cuisine|restaurant|campaign|week|month|day|platform|payment method|app version|objective|wave)\b|"
                                 r"\b(?:lowest|highest|best|worst|most|least|top)\s+(?:\w+\s+){0,1}?(?:city|cuisine|restaurant|campaign|week|month|day|platform|payment method)\b", ql))
        p.want_change = bool(re.search(r"\b(?:fall|fell|drop|dropped|decline|declined|decrease|decreased|dip|dipped)\b|by how much", ql))
        p.compare = bool(re.search(r"\b(?:compare[sd]?|comparison|compared? (?:with|to)|vs\.?|versus|change[sd]?|changing|growth|grew|growing|increase[ds]?|differ\w*)\b", ql))
        p.share = bool(re.search(r"\b(?:share|percentage|percent|proportion|fraction)\b|%\s+of\b", ql))
        p.status_words = [s for s, pat in (("delivered", r"\bdelivered\b"), ("cancelled", r"\bcancel+ed\b"),
                                           ("payment_failed", r"\bpayment[- ]failed\b|\bfailed (?:at )?payment\b|\bfailed\b")) if re.search(pat, ql)]

        # filters from entities
        cities = nlu.find_cities(q, self.city_aliases)
        if cities:
            p.filters["city"] = cities
        for key, field_ in (("cuisines", "cuisine"), ("platforms", "platform"), ("payment_methods", "payment_method")):
            vals = nlu.find_values(q, self.sem[key])
            if field_ == "payment_method":
                vals = [v for v in vals if v.lower() != "card" or re.search(r"\bcard\b", ql)]
            if vals:
                p.filters[field_] = vals
        ids = nlu.find_ids(q)
        for k, v in ids.items():
            if v:
                p.filters[k] = v
        if re.search(r"\b(visibility)\b", ql):
            p.filters["objective"] = ["visibility"]
        if re.search(r"\b(wave 1|early cities|first wave|early wave)\b", ql):
            p.filters["rollout_wave"] = ["Wave 1 (early)"]
        if re.search(r"\b(wave 2|late cities|second wave|late wave)\b", ql):
            p.filters["rollout_wave"] = ["Wave 2 (late)"]

        # a dimension that is also fixed by a filter, e.g. "which week ... in Kolkata": keep dim, filter stays
        if "city" in p.filters and "city" in p.dims and len(p.filters["city"]) == 1 and not re.search(r"\bby city|per city|each city|which city|every city", ql):
            p.dims.remove("city")

        # "how many orders were cancelled / failed / delivered" -> a status filter, not a rate
        m = re.search(r"how many (?:\w+\s+){0,2}?(?:were |was |are |got )?(cancelled|canceled|failed|payment failed|payment_failed|delivered)", ql)
        if m or re.search(r"\b(cancelled|payment[- ]failed|delivered) orders\b", ql) and p.how_much:
            word = (m.group(1) if m else re.search(r"(cancelled|payment[- ]failed|delivered) orders", ql).group(1)).replace("canceled", "cancelled")
            status = "delivered" if "deliver" in word else ("cancelled" if "cancel" in word else "payment_failed")
            p.filters["status"] = [status]
            p.metrics = ["order_attempts"] if status != "delivered" else ["orders"]
            p.notes.append(f"Counting orders with status = {status}.")

        # share-of-total questions: "what share of orders are paid by UPI", "what percentage of orders were delivered"
        if p.share and len(p.metrics) == 1 and self.metrics[p.metrics[0]]["unit"] in ("count", "inr") and p.metrics[0] not in ("advertisers", "campaigns", "customers"):
            flt = dict(p.filters)
            if p.status_words and p.metrics[0] in ("orders", "order_attempts"):
                flt["status"] = [p.status_words[0]]
                p.metrics = ["order_attempts"]
            if flt and not p.dims:
                p.filters = flt
                p.share_mode = True

        # ---- unavailable data
        unavailable = [t for t in self.sem["unavailable_terms"] if re.search(rf"\b{re.escape(t)}\b", ql)]
        if unavailable and not p.metrics:
            p.status = "unavailable"
            p.message = (f"The dataset has no information on {', '.join(unavailable)}. It covers orders, Boost impressions/clicks/spend, "
                         "campaigns, restaurants, sessions, rain and festivals for 6 Apr - 4 Oct 2026, so I can't answer that without guessing.")
            p.suggestions = SUGGESTIONS
            return p
        # ---- out-of-range dates
        for t in p.times:
            if not t.overlaps_data():
                p.status = "unavailable"
                p.message = (f"I have no data for {t.label}: the dataset covers 6 Apr - 4 Oct 2026 (weeks 1-26). "
                             "Try a period inside that range.")
                p.suggestions = SUGGESTIONS
                return p
        if "week" in p.dims and any(t.kind == "week" and not (1 <= t.weeks[0] <= 26) for t in p.times):
            pass

        # ---- unsupported city/state names that look like entities? (ignored, caught by clarify below)
        if not p.metrics:
            p.status = "clarify"
            vague_perf = re.search(r"\b(perform\w*|doing|best|worst|top|bottom|good|bad|better|worse|compare|show me|how (?:are|is))\b", ql)
            p.try_llm = not (p.dims or vague_perf)
            if p.dims or vague_perf:
                p.message = ("Which metric do you mean? I can rank or break this down by GMV, orders, AOV, ad spend, CTR, conversion rate, "
                             "ROAS (as sales reports it), incremental ROAS or payment-failure rate. For example: "
                             "\"Which city has the highest CTR?\"")
            else:
                p.message = ("I couldn't tell which metric you're asking about. I know GMV, orders, AOV, cancellations, payment failures, "
                             "ad spend, impressions, clicks, CTR, conversion rate, ROAS and incremental ROAS. What would you like to see?")
            p.suggestions = SUGGESTIONS
            return p
        # ---- vague "performing best" with a metric absent handled above; vague time like "recently"
        if re.search(r"\b(recently|lately|these days|nowadays)\b", ql) and not p.times:
            p.status = "clarify"
            p.message = ("Which period do you mean by 'recently'? The data runs 6 Apr - 4 Oct 2026; for example last month (September), "
                         "last week (week 26) or the whole six months.")
            return p
        # "revenue" / "sales" are ambiguous words: we map them to GMV but say so
        if re.search(r"\b(revenue|sales)\b", ql) and "gmv" in p.metrics and not re.search(r"\b(ad|ads|advertising|boost|attributed)\b", ql):
            p.notes.append("'Revenue/sales' is interpreted as GMV (delivered order value). Ad revenue (what restaurants paid Tomato) is the ad spend metric.")
        return p


# --------------------------------------------------------------------------------- SQL building
def _sql_str(v: str) -> str:
    return "'" + v.replace("'", "''") + "'"


def _dim_cols(dim: str, model: str, sem: dict) -> tuple[list[str], list[str]]:
    """(select expressions, group-by expressions) for a dimension on a model; raises KeyError if unsupported."""
    cols = sem["models"][model]["dimensions"]
    if dim == "restaurant":
        if "restaurant_name" not in cols:
            raise KeyError(dim)
        return ["restaurant_id", "restaurant_name"], ["restaurant_id", "restaurant_name"]
    if dim == "day":
        c = sem["models"][model]["date_column"]
        return [f"{c} AS date"], [c]
    col = sem["dimensions"][dim].get("column", dim)
    if col not in cols:
        raise KeyError(dim)
    return [col], [col]


def _where(plan: Plan, model: str, sem: dict, time_specs) -> list[str]:
    conds = []
    cols = sem["models"][model]["dimensions"]
    date_col = sem["models"][model]["date_column"]
    for k, vals in plan.filters.items():
        if k not in cols:
            continue
        lst = ", ".join(_sql_str(v) for v in vals)
        conds.append(f"{k} IN ({lst})" if k != "status" else f"{k} IN ({lst})")
    for t in time_specs:
        conds.append(_time_cond(t, model, date_col))
    return [c for c in conds if c]


def _time_cond(t, model: str, date_col: str) -> str:
    if t.kind == "week":
        return "week IN (" + ", ".join(str(w) for w in t.weeks) + ")"
    if t.kind == "range":
        return f"{date_col} BETWEEN DATE '{t.start}' AND DATE '{t.end}'"
    if t.kind == "after_launch":
        return f"{date_col} >= (SELECT d.boost_launch_date FROM dim_city d WHERE d.city_name = {model}.city)" if model != "mart_ads_daily" else ""
    if t.kind == "before_launch":
        return f"{date_col} < (SELECT d.boost_launch_date FROM dim_city d WHERE d.city_name = {model}.city)"
    return ""


def build_sql(plan: Plan, question: str) -> tuple[str, dict]:
    """Return (sql, meta). meta carries presentation hints (kind, dims, metric keys...)."""
    sem = semantic()
    q = question.lower()
    metrics = plan.metrics
    models = []
    for k in metrics:
        mdl = sem["metrics"][k]["model"]
        if mdl not in models:
            models.append(mdl)
    dims = list(plan.dims)

    # "best" / "worst" on cost-type metrics flips direction
    direction = plan.direction
    if direction and metrics and metrics[0] in LOWER_IS_BETTER and re.search(r"\b(best|worst)\b", q) and not re.search(r"\b(highest|lowest|most|least)\b", q):
        direction = "asc" if re.search(r"\bbest\b", q) else "desc"
    plan.direction = direction
    time_specs = [t for t in plan.times if t.kind in ("week", "range")]
    flags = [t for t in plan.times if t.kind in ("after_launch", "before_launch")]

    # ---------------- share of total
    if plan.share_mode and len(models) == 1:
        model = models[0]
        keyname = metrics[0]
        expr = sem["metrics"][keyname]["sql"]
        part_where = _where(plan, model, sem, time_specs + flags)
        all_where = _where(Plan(filters={}), model, sem, time_specs + flags)
        pw = f" WHERE {' AND '.join(part_where)}" if part_where else ""
        aw = f" WHERE {' AND '.join(all_where)}" if all_where else ""
        sql = (f"SELECT a.v / NULLIF(b.v, 0) AS share, a.v AS part, b.v AS total FROM (SELECT {expr} AS v FROM {model}{pw}) a "
               f"CROSS JOIN (SELECT {expr} AS v FROM {model}{aw}) b")
        return sql, {"kind": "share", "metric": keyname, "dims": []}

    # ---------------- comparison between two periods
    if (plan.compare or len(time_specs) >= 2) and not dims and len(models) == 1 and (len(time_specs) >= 2 or (len(time_specs) == 1 and time_specs[0].kind == "week" and len(time_specs[0].weeks) == 1)):
        model = models[0]
        date_col = sem["models"][model]["date_column"]
        periods = time_specs[:2]
        if len(periods) == 1:
            w = periods[0].weeks[0]
            if w <= 1:
                raise ValueError("No earlier week to compare against.")
            periods = [periods[0], nlu.TimeSpec("week", f"week {w - 1}", weeks=(w - 1,))]
            plan.notes.append(f"Compared with the previous week (week {w - 1}).")
        a, b = periods
        keyname = metrics[0]
        expr = sem["metrics"][keyname]["sql"]
        base_where = _where(plan, model, sem, flags)
        pcase = "CASE " + " ".join(f"WHEN {_time_cond(t, model, date_col)} THEN {_sql_str(t.label)}" for t in (a, b)) + " END"
        ptime = "(" + " OR ".join(_time_cond(t, model, date_col) for t in (a, b)) + ")"
        where = " AND ".join(base_where + [ptime])
        la, lb = a.label, b.label
        sql = (f"WITH p AS (SELECT {pcase} AS period, {expr} AS value FROM {model} WHERE {where} GROUP BY 1) "
               f"SELECT MAX(value) FILTER (WHERE period = {_sql_str(la)}) AS \"{la}\", MAX(value) FILTER (WHERE period = {_sql_str(lb)}) AS \"{lb}\", "
               f"MAX(value) FILTER (WHERE period = {_sql_str(la)}) - MAX(value) FILTER (WHERE period = {_sql_str(lb)}) AS change, "
               f"MAX(value) FILTER (WHERE period = {_sql_str(la)}) / NULLIF(MAX(value) FILTER (WHERE period = {_sql_str(lb)}), 0) - 1 AS change_pct FROM p")
        return sql, {"kind": "compare", "metric": keyname, "periods": (la, lb), "dims": []}

    # ---------------- "which week had the lowest X ... and by how much did it fall"
    if dims == ["week"] and plan.want_change and plan.direction and len(models) == 1 and plan.limit in (None, 1):
        model = models[0]
        keyname = metrics[0]
        expr = sem["metrics"][keyname]["sql"]
        where = _where(plan, model, sem, time_specs + flags)
        w = f" WHERE {' AND '.join(where)}" if where else ""
        sql = (f"WITH w AS (SELECT week, {expr} AS value FROM {model}{w} GROUP BY week), "
               f"x AS (SELECT week, value, LAG(value) OVER (ORDER BY week) AS previous_week_value FROM w) "
               f"SELECT week, value AS {keyname}, previous_week_value, value - previous_week_value AS change, value / NULLIF(previous_week_value, 0) - 1 AS change_pct "
               f"FROM x ORDER BY value {plan.direction.upper()} LIMIT 1")
        return sql, {"kind": "week_extreme", "metric": keyname, "dims": ["week"]}

    # ---------------- standard (possibly multi-model) aggregation
    ctes, selects = [], []
    dim_select_names: list[str] = []
    for model in models:
        sel_dims, grp_dims = [], []
        for d in dims:
            try:
                s, g = _dim_cols(d, model, sem)
            except KeyError:
                raise ValueError(f"I can't break {', '.join(metrics)} down by {d}: that dimension isn't available for those metrics.")
            sel_dims += s
            grp_dims += g
        mkeys = [k for k in metrics if sem["metrics"][k]["model"] == model]
        where = _where(plan, model, sem, time_specs + flags)
        cols = sel_dims + [f"{sem['metrics'][k]['sql']} AS {k}" for k in mkeys]
        sql = f"SELECT {', '.join(cols)} FROM {model}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if grp_dims:
            sql += " GROUP BY " + ", ".join(grp_dims)
        ctes.append((model, mkeys, sql, sel_dims))
        dim_select_names = [c.split(" AS ")[-1] for c in sel_dims]

    primary = metrics[0]
    order, limit = "", plan.limit
    time_dims = [d for d in dims if d in ("week", "month", "day")]
    if dims:
        if plan.direction:
            order = f"ORDER BY {primary} {plan.direction.upper()}"
            if limit is None:
                singular = plan.which and not re.search(r"\b(top|bottom)\b", q) and not _plural_dim(q, dims)
                limit = 1 if singular else (None if time_dims else 5)
        elif not time_dims:
            order = f"ORDER BY {primary} DESC"
            limit = limit or 15
        if plan.direction and time_dims and limit is None and plan.which:
            limit = 1

    if len(ctes) == 1:
        model, mkeys, sql, sel = ctes[0]
        if time_dims and not plan.direction:
            d = time_dims[0]
            if d == "month":
                order = f"ORDER BY MIN({sem['models'][model]['date_column']})"
            else:
                order = "ORDER BY " + ("date" if d == "day" else "week")
        final = sql + (f" {order}" if order else "") + (f" LIMIT {limit}" if limit else "")
    else:
        names = [f"t{i}" for i in range(len(ctes))]
        with_ = ", ".join(f"{n} AS ({c[2]})" for n, c in zip(names, ctes))
        join = names[0]
        for n in names[1:]:
            join += f" FULL OUTER JOIN {n} USING ({', '.join(dim_select_names)})" if dim_select_names else f" CROSS JOIN {n}"
        cols = (dim_select_names + [k for k in metrics]) or ["*"]
        if time_dims and not plan.direction:
            order = "ORDER BY " + ("date" if time_dims[0] == "day" else time_dims[0])
        final = f"WITH {with_} SELECT {', '.join(cols)} FROM {join}" + (f" {order}" if order else "") + (f" LIMIT {limit}" if limit else "")
    return final, {"kind": "agg", "metrics": metrics, "dims": dims, "limit": limit, "direction": plan.direction}


def _plural_dim(q: str, dims: list[str]) -> bool:
    sem = semantic()
    for d in dims:
        for s in sem["dimensions"][d]["synonyms"]:
            if s.endswith("s") and re.search(rf"\b{re.escape(s)}\b", q):
                return True
    return False
