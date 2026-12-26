"""Database access: opens the analytical warehouse read-only and (if needed) rebuilds it from the shipped parquet files.

Deployment story: the repo ships compact parquet exports (data/processed/*.parquet and data/processed/results/*.parquet)
instead of the 130 MB raw CSVs.  On first start we load them into a DuckDB file; afterwards the file is reused.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import duckdb

from pipeline.config import DB_PATH, PROCESSED_DIR

_lock = threading.Lock()
_con: duckdb.DuckDBPyConnection | None = None


def _db_is_complete(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        c = duckdb.connect(str(path), read_only=True)
        have = {r[0] for r in c.execute("select table_name from information_schema.tables").fetchall()}
        c.close()
        return {"mart_orders", "res_answers", "res_incrementality_summary"} <= have
    except duckdb.IOException:
        return True          # locked by another process: it exists and is in use - never rebuild over it
    except Exception:
        return False


def build_from_parquet(path: Path = DB_PATH) -> None:
    """Create the DuckDB file from data/processed/**/*.parquet (one table per file), atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(PROCESSED_DIR.glob("*.parquet")) + sorted((PROCESSED_DIR / "results").glob("*.parquet"))
    if not files:
        raise FileNotFoundError("No parquet files found; run `python -m pipeline.build` and `python -m analytics.run_all` first.")
    tmp = path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    for f in files:
        con.execute(f"create table {f.stem} as select * from read_parquet('{f.as_posix()}')")
    con.close()
    os.replace(tmp, path)


def get_connection() -> duckdb.DuckDBPyConnection:
    """Process-wide read-only connection. Callers should use `.cursor()` per request."""
    global _con
    with _lock:
        if _con is None:
            if not _db_is_complete(DB_PATH):
                build_from_parquet()
            c = duckdb.connect(str(DB_PATH), read_only=True)
            c.execute("SET memory_limit = '320MB'")                  # fits small free-tier instances
            c.execute("SET threads = 2")
            c.execute("SET enable_external_access = false")     # no file/network access from SQL, ever
            c.execute("SET lock_configuration = true")
            _con = c
        return _con
