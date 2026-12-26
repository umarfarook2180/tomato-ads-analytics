"""Every query in sql/*.sql must execute against the warehouse and return rows."""
import re

import pytest

from agent.executor import run_query
from analytics.answers import SQL_FILE, parse_queries
from pipeline.db import get_connection


def _statements(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^\s*--.*$", "", text, flags=re.M)
    return [s.strip() for s in text.split(";") if s.strip()]


def test_business_question_queries_cover_all_15_and_run():
    qs = parse_queries(SQL_FILE)
    assert sorted(qs) == list(range(1, 16))
    con = get_connection().cursor()
    for n, spec in qs.items():
        df = con.execute(spec["sql"].rstrip(";")).df()
        assert len(df) >= 1 and spec["value_col"] in df.columns, f"Q{n}"


@pytest.mark.parametrize("i", range(8))
def test_analytical_queries_run(i):
    stmts = _statements(SQL_FILE.parent / "analytical_queries.sql")
    assert len(stmts) == 8
    # analytical queries go through the same validator + read-only executor as the analyst
    df = run_query(stmts[i]).df
    assert len(df) >= 1


def test_raw_did_matches_regression_direction():
    stmts = _statements(SQL_FILE.parent / "analytical_queries.sql")
    raw = run_query(stmts[3]).df.iloc[0, 0]
    assert 0.1 < raw < 0.6      # same sign/order of magnitude as the TWFE estimate (0.27)
