"""Natural-language understanding helpers: entities, time expressions, ranking words.

Pure functions, no database access, so they are cheap to unit-test.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

DATA_START = date(2026, 4, 6)
DATA_END = date(2026, 10, 4)
REF_DATE = DATA_END

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9


def week_start(n: int) -> date:
    return DATA_START + timedelta(days=7 * (n - 1))


def week_of(d: date) -> int:
    return (d - DATA_START).days // 7 + 1


@dataclass
class TimeSpec:
    kind: str                         # 'range' | 'week' | 'after_launch' | 'before_launch'
    label: str
    start: date | None = None
    end: date | None = None
    weeks: tuple[int, ...] = ()
    assumption: str = ""

    def overlaps_data(self) -> bool:
        if self.kind == "week":
            return any(1 <= w <= 26 for w in self.weeks)
        if self.kind == "range" and self.start and self.end:
            return not (self.end < DATA_START or self.start > DATA_END)
        return True


def _month_range(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


_MONTH_WORDS = "|".join(sorted(MONTHS, key=len, reverse=True))


def parse_times(q: str) -> list[TimeSpec]:
    """Return every time expression found, in order of appearance."""
    q = q.lower()
    found: list[tuple[int, TimeSpec]] = []

    def add(pos, spec):
        found.append((pos, spec))

    # weeks: "week 21", "wk 21", "weeks 20 and 21", "week 20-21"
    for m in re.finditer(r"\b(?:week|wk)s?\s*(?:no\.?\s*|number\s*)?(\d{1,2})(?:\s*(?:to|-|–|and|&)\s*(?:week\s*)?(\d{1,2}))?", q):
        a = int(m.group(1))
        b = m.group(2)
        if b and re.search(r"\b(to|-|–)\b", m.group(0)):
            weeks = tuple(range(a, int(b) + 1))
            add(m.start(), TimeSpec("week", f"weeks {a}-{b}", weeks=weeks))
        else:
            add(m.start(), TimeSpec("week", f"week {a}", weeks=(a,)))
            if b:
                add(m.start() + 1, TimeSpec("week", f"week {int(b)}", weeks=(int(b),)))
    # months (with optional year)
    for m in re.finditer(rf"\b({_MONTH_WORDS})\b(?:\s*,?\s*(2026))?", q):
        name = m.group(1)
        if name in ("may", "mar") and not re.search(rf"(?:in|during|of|for|from|to|and|till|until|vs|versus|than|with)\s+{name}\b|{name}\s+2026|{name}\s*(?:month|gmv|spend|sales|orders|vs|versus|and)", q):
            continue
        if re.search(rf"\b{name}\b\s*\d{{1,2}}(?:st|nd|rd|th)?\b", q) and not m.group(2):
            continue   # "august 24" is a date, handled below
        if re.search(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{name}\b", q):
            continue   # "24 august" is a date, handled below
        mo = MONTHS[name]
        s, e = _month_range(2026, mo)
        add(m.start(), TimeSpec("range", f"{calendar.month_name[mo]} 2026", s, e))
    # quarters
    for m in re.finditer(r"\bq([1-4])\b(?:\s*(?:of\s*)?(?:fy)?2026)?", q):
        qn = int(m.group(1))
        s = date(2026, 3 * (qn - 1) + 1, 1)
        e = _month_range(2026, 3 * qn)[1]
        add(m.start(), TimeSpec("range", f"Q{qn} 2026", s, e))
    # explicit dates
    for m in re.finditer(r"\b(2026-\d{2}-\d{2})\b", q):
        d = date.fromisoformat(m.group(1))
        add(m.start(), TimeSpec("range", d.isoformat(), d, d))
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_WORDS})\b(?:\s+2026)?|\b({_MONTH_WORDS})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s*(?:,|\s)?\d{{4}})", q):
        if m.group(1):
            day, mo = int(m.group(1)), MONTHS[m.group(2)]
        else:
            day, mo = int(m.group(4)), MONTHS[m.group(3)]
        try:
            d = date(2026, mo, day)
        except ValueError:
            continue
        add(m.start(), TimeSpec("range", d.strftime("%d %b %Y"), d, d))
    # relative expressions anchored on the last day of data
    ref = REF_DATE
    rel = [
        (r"\b(?:last|previous|prior)\s+month\b", lambda: (_month_range(*((ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12))), "last month")),
        (r"\b(?:this|current)\s+month\b", lambda: ((ref.replace(day=1), ref), "this month")),
        (r"\b(?:last|previous|prior)\s+week\b", lambda: ((week_start(week_of(ref)), week_start(week_of(ref)) + timedelta(days=6)), "last week")),
        (r"\b(?:this|current)\s+week\b", lambda: ((week_start(week_of(ref)), ref), "this week")),
        (r"\byesterday\b", lambda: ((ref, ref), "yesterday")),
        (r"\b(?:last|past)\s+(\d{1,3})\s+days\b", None),
        (r"\b(?:last|past)\s+(\d{1,2})\s+weeks\b", None),
        (r"\b(?:last|previous)\s+quarter\b", lambda: ((date(2026, 7, 1), date(2026, 9, 30)), "last quarter")),
    ]
    for pat, fn in rel:
        for m in re.finditer(pat, q):
            if fn is None:
                n = int(m.group(1))
                days = n if "days" in pat else n * 7
                s, e = ref - timedelta(days=days - 1), ref
                add(m.start(), TimeSpec("range", f"the last {n} {'days' if 'days' in pat else 'weeks'}", s, e,
                                        assumption=f"relative to the latest data date ({ref:%d %b %Y})"))
            else:
                (s, e), label = fn()
                if label == "last month":
                    # "last month" = the calendar month before the month of the latest data
                    pass
                note = f"'{label}' is taken relative to the latest data date ({ref:%d %b %Y})"
                if label == "last month":
                    lab = f"{calendar.month_name[s.month]} {s.year}"
                    add(m.start(), TimeSpec("range", lab, s, e, assumption=f"{note}, i.e. {lab}"))
                else:
                    add(m.start(), TimeSpec("range", label if label not in ("this month",) else f"{calendar.month_name[ref.month]} {ref.year} so far", s, e, assumption=note))
    # launch-relative
    if re.search(r"\b(after|post|since)\s+(the\s+)?(boost\s+)?(launch|rollout)\b|\bpost-launch\b", q):
        add(0, TimeSpec("after_launch", "after Boost launch"))
    if re.search(r"\b(before|pre|prior to)\s+(the\s+)?(boost\s+)?(launch|rollout)\b|\bpre-launch\b", q):
        add(0, TimeSpec("before_launch", "before Boost launch"))
    # de-duplicate (e.g. a month matched twice) and order by position
    seen, out = set(), []
    for pos, spec in sorted(found, key=lambda t: t[0]):
        key = (spec.kind, spec.label)
        if key in seen:
            continue
        seen.add(key)
        out.append(spec)
    return out


# ---------------------------------------------------------------- ranking words
DESC_WORDS = r"\b(highest|most|top|best|largest|biggest|maximum|max|greatest|leading)\b"
ASC_WORDS = r"\b(lowest|least|worst|bottom|smallest|minimum|min|fewest|weakest)\b"


def ranking_direction(q: str) -> str | None:
    q = q.lower()
    d, a = re.search(DESC_WORDS, q), re.search(ASC_WORDS, q)
    if d and a:
        return "desc" if d.start() < a.start() else "asc"
    if d:
        return "desc"
    if a:
        return "asc"
    return None


def top_n(q: str) -> int | None:
    m = re.search(r"\b(?:top|bottom|lowest|highest|best|worst)\s+(\d{1,3})\b", q.lower())
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d{1,3})\s+(?:highest|lowest|best|worst|top|bottom)\b", q.lower())
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- entities
def find_cities(q: str, aliases: dict[str, str]) -> list[str]:
    ql = q.lower()
    out = []
    for alias in sorted(aliases, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", ql):
            ql = re.sub(rf"\b{re.escape(alias)}\b", " ", ql)
            c = aliases[alias]
            if c not in out:
                out.append(c)
    return out


def find_values(q: str, values: list[str]) -> list[str]:
    ql = q.lower()
    out = []
    for v in sorted(values, key=len, reverse=True):
        if re.search(rf"\b{re.escape(v.lower())}\b", ql):
            ql = re.sub(rf"\b{re.escape(v.lower())}\b", " ", ql)
            out.append(v)
    return out


def find_ids(q: str) -> dict[str, list[str]]:
    return {
        "restaurant_id": [m.upper() for m in re.findall(r"\b(R[A-Za-z]{3}\d{3})\b", q, flags=re.I)],
        "campaign_id": [m.upper() for m in re.findall(r"\b(CMP\d{4})\b", q, flags=re.I)],
    }
