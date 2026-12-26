"""Run the held-out phrasing set and append the result to docs/accuracy_evaluation.md.

Usage: python -m evaluation.run_heldout
"""
from __future__ import annotations

import pandas as pd

from agent.text_to_sql import ask
from evaluation.heldout import cases
from evaluation.run_eval import close
from pipeline.config import ROOT

FIRST_PASS = ("First run, before any fixes: **20/27 (74%)**. Failures were: a 'did Boost get ...' question misrouted to the incrementality recipe; "
              "'share of orders paid by UPI' and 'percentage of orders delivered' (share-of-total not supported); 'Compare GMV in June and July' "
              "(compare keyword not recognised); 'ROAS by city' / 'Which month had the highest GMV' (headline value was a number / null instead of the label); "
              "'Top 3 restaurants by ad spend' (headline value). Each root cause was fixed generally (not by special-casing the question), then the set was re-run.")


def main() -> None:
    rows = []
    for c in cases():
        a = ask(c["q"])
        if c["kind"] == "num":
            ok = a.status == "answered" and close(a.value, c["exp"], c["tol"])
        else:
            ok = a.status == "answered" and str(c["exp"]).lower() in str(a.value).lower()
        ok = ok and all(t.lower() in a.text.lower() for t in c["contains"])
        rows.append({"question": c["q"], "expected": c["exp"], "actual": a.value, "status": a.status, "pass": ok})
    df = pd.DataFrame(rows)
    lines = ["", "## Held-out phrasing set (written after the planner was tuned)", "",
             f"{FIRST_PASS}", "", f"**After fixes: {int(df['pass'].sum())}/{len(df)} ({df['pass'].mean():.0%})** - but this set has now been used for debugging, so treat it as a development set "
             "too; real accuracy on unseen phrasing will be lower.", "", "| Question | Expected | Actual | Pass |", "|---|---|---|---|"]
    for r in df.itertuples():
        e = f"{r.expected:,.4f}" if isinstance(r.expected, float) else str(r.expected)
        a = f"{r.actual:,.4f}" if isinstance(r.actual, float) else str(r.actual)
        lines.append(f"| {r.question} | {e} | {a} | {'✅' if r.pass_ else '❌'} |" if False else f"| {r.question} | {e} | {a} | {'✅' if r[5] else '❌'} |")
    path = ROOT / "docs" / "accuracy_evaluation.md"
    txt = path.read_text(encoding="utf-8")
    txt = txt.split("\n## Held-out phrasing set")[0].rstrip() + "\n" + "\n".join(lines) + "\n"
    path.write_text(txt, encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
