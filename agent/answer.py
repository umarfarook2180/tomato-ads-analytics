"""Answer container and number formatting shared by all agent components."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class Answer:
    status: str                        # answered | clarify | refused | unavailable | error
    text: str
    value: float | str | None
    sql: str = ""
    table: pd.DataFrame | None = None
    chart: dict | None = None
    kind: str = ""
    notes: list[str] = field(default_factory=list)

    def to_api(self) -> dict:
        """Exactly the three keys the automated tests expect."""
        v = self.value
        if v is not None:
            try:
                import math
                if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                    v = None
            except Exception:
                pass
        return {"answer": self.text, "value": v, "sql": self.sql or ""}


def fmt_inr(x: float, decimals: int | None = None) -> str:
    if x is None:
        return "n/a"
    d = decimals if decimals is not None else (2 if abs(x) < 1000 and x != int(x) else 0)
    return f"₹{x:,.{d}f}"


def fmt_money_short(x: float) -> str:
    ax = abs(x)
    if ax >= 1e7:
        return f"₹{x / 1e7:,.2f} crore"
    if ax >= 1e5:
        return f"₹{x / 1e5:,.2f} lakh"
    return fmt_inr(x)


def fmt_by_unit(v, unit: str, signed: bool = False) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "n/a"
    sign = "+" if signed and v > 0 else ""
    if unit == "ratio":
        return f"{sign}{v:.2%}" if not signed else f"{v * 100:+.2f} pp"
    if unit == "x":
        return f"{sign}{v:.2f}x"
    if unit == "inr":
        s = fmt_inr(abs(float(v))) if v >= 0 else "-" + fmt_inr(abs(float(v)))
        return f"{sign}{s}"
    return f"{sign}{float(v):,.0f}"


def with_scale(v: float, unit: str) -> str:
    """Rupee amounts get a lakh/crore reading alongside the exact number."""
    s = fmt_by_unit(v, unit)
    if unit == "inr" and v is not None and abs(v) >= 1e5:
        return f"{s} ({fmt_money_short(v)})"
    return s
