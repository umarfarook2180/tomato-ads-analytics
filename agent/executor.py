"""Safe query execution: validate -> LIMIT -> run on a read-only cursor -> timeout via interrupt()."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

from agent.sql_validator import SQLValidationError, assert_safe
from pipeline.db import get_connection

SEMANTIC_PATH = Path(__file__).with_name("semantic_layer.yaml")
MAX_ROWS = 1000
TIMEOUT_SECONDS = 15.0


def load_semantic_layer() -> dict:
    return yaml.safe_load(SEMANTIC_PATH.read_text(encoding="utf-8"))


_SEM = None


def semantic() -> dict:
    global _SEM
    if _SEM is None:
        _SEM = load_semantic_layer()
    return _SEM


def allowed_tables() -> frozenset[str]:
    return frozenset(semantic()["models"].keys())


class QueryTimeout(RuntimeError):
    pass


@dataclass
class QueryResult:
    df: pd.DataFrame
    sql: str
    truncated: bool


def run_query(sql: str, max_rows: int = MAX_ROWS, timeout: float = TIMEOUT_SECONDS) -> QueryResult:
    """Run an already-planned SELECT. Raises SQLValidationError for anything the validator rejects."""
    assert_safe(sql, allowed_tables())
    cur = get_connection().cursor()
    timed_out = threading.Event()

    def _kill():
        timed_out.set()
        try:
            cur.interrupt()
        except Exception:
            pass

    timer = threading.Timer(timeout, _kill)
    timer.start()
    try:
        wrapped = f"SELECT * FROM ({sql.strip().rstrip(';')}) AS _q LIMIT {max_rows + 1}"
        df = cur.execute(wrapped).df()
    except Exception as e:
        if timed_out.is_set():
            raise QueryTimeout(f"Query exceeded the {timeout:.0f}s limit.") from e
        raise
    finally:
        timer.cancel()
        cur.close()
    truncated = len(df) > max_rows
    return QueryResult(df.head(max_rows), sql, truncated)
