"""dbt-style test runner: reads models/schema.yml and executes each test against the warehouse.

Each test is turned into a SQL query that returns the *failing* rows; a test passes when it returns 0 rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from pipeline.config import ATTRIBUTION_HOURS, MODELS_DIR


@dataclass
class TestResult:
    model: str
    column: str | None
    test: str
    severity: str
    failures: int
    sql: str

    @property
    def passed(self) -> bool:
        return self.failures == 0

    @property
    def status(self) -> str:
        if self.passed:
            return "PASS"
        return "FAIL" if self.severity == "error" else "WARN"


def _norm(test) -> tuple[str, dict]:
    """Tests can be written as `unique` or as `{name: {args}}`; return (name, args)."""
    if isinstance(test, str):
        return test, {}
    (name, args), = test.items()
    return name, (args or {})


def _sql_for(model: str, column: str | None, name: str, args: dict) -> str:
    if name == "unique":
        return f"select {column}, count(*) c from {model} group by 1 having count(*) > 1"
    if name == "not_null":
        return f"select * from {model} where {column} is null"
    if name == "relationships":
        return (f"select m.{column} from {model} m left join {args['to']} t on t.{args['field']} = m.{column} "
                f"where m.{column} is not null and t.{args['field']} is null")
    if name == "accepted_values":
        vals = ", ".join(f"'{v}'" for v in args["values"])
        return f"select * from {model} where {column} is not null and {column} not in ({vals})"
    if name == "accepted_range":
        conds = []
        if "min" in args:
            conds.append(f"{column} < {args['min']}")
        if "max" in args:
            conds.append(f"{column} > {args['max']}")
        return f"select * from {model} where {' or '.join(conds)}"
    if name == "unique_combination":
        cols = ", ".join(args if isinstance(args, list) else args["columns"])
        return f"select {cols}, count(*) c from {model} group by all having count(*) > 1"
    if name in ("expression", "expression_col"):
        pred = args["predicate"] if isinstance(args, dict) else args
        return f"select * from {model} where not coalesce(({pred}), false)"
    raise ValueError(f"Unknown test type: {name}")


def collect_tests() -> list[tuple[str, str | None, str, str, str]]:
    cfg = yaml.safe_load((Path(MODELS_DIR) / "schema.yml").read_text(encoding="utf-8"))
    out = []
    for model in cfg["models"]:
        m = model["name"]
        for t in model.get("tests", []):
            if isinstance(t, dict) and list(t)[0] == "unique_combination":
                name, args = "unique_combination", {"columns": t["unique_combination"]}
                sev = "error"
            elif isinstance(t, dict) and list(t)[0] == "expression":
                name, args, sev = "expression", {"predicate": t["expression"]}, "error"
            else:
                name, args = _norm(t)
                sev = args.get("severity", "error") if isinstance(args, dict) else "error"
            out.append((m, None, name, sev, _sql_for(m, None, name, args)))
        for col in model.get("columns", []):
            for t in col.get("tests", []):
                name, args = _norm(t)
                sev = args.get("severity", "error") if isinstance(args, dict) else "error"
                if name == "expression_col":
                    args = {"predicate": args["predicate"]}
                out.append((m, col["name"], name, sev, _sql_for(m, col["name"], name, args)))
    return out


def run_tests(con) -> list[TestResult]:
    results = []
    for model, column, name, sev, sql in collect_tests():
        sql = sql.replace("{{ATTRIBUTION_HOURS}}", str(ATTRIBUTION_HOURS))
        n = con.execute(f"select count(*) from ({sql})").fetchone()[0]
        results.append(TestResult(model, column, name, sev, n, sql))
    return results


def summarize(results: list[TestResult]) -> str:
    lines = []
    for r in results:
        tgt = f"{r.model}.{r.column}" if r.column else r.model
        lines.append(f"[{r.status}] {tgt:<42} {r.test:<20} failing_rows={r.failures}")
    p = sum(r.passed for r in results)
    w = sum((not r.passed) and r.severity != "error" for r in results)
    f = sum((not r.passed) and r.severity == "error" for r in results)
    lines.append(f"\n{len(results)} tests: {p} passed, {w} warnings, {f} failed")
    return "\n".join(lines)
