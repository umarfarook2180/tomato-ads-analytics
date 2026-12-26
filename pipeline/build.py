"""Build the analytical warehouse: raw CSV -> staging -> dimensions -> facts -> marts -> tests -> parquet export.

Usage:  python -m pipeline.build            (uses data/raw)
        python -m pipeline.build --raw PATH
"""
from __future__ import annotations

import argparse
import time

import duckdb

from pipeline.config import (ATTRIBUTION_HOURS, BUILD_ORDER, DB_PATH, EXPORT_TABLES, MODELS_DIR, PROCESSED_DIR,
                             RAW_DIR)
from pipeline.data_tests import run_tests, summarize


def render(sql: str, raw_dir) -> str:
    return (sql.replace("{{RAW}}", str(raw_dir).replace("\\", "/"))
               .replace("{{ATTRIBUTION_HOURS}}", str(ATTRIBUTION_HOURS)))


def build(raw_dir=RAW_DIR, db_path=DB_PATH, verbose=True) -> duckdb.DuckDBPyConnection:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    t0 = time.time()
    seed = (MODELS_DIR / "seeds" / "city_alias.csv").as_posix()
    con.execute(f"create table city_alias as select * from read_csv('{seed}', header=true)")
    for layer, models in BUILD_ORDER.items():
        for m in models:
            sql = render((MODELS_DIR / layer / f"{m}.sql").read_text(encoding="utf-8"), raw_dir)
            # Staging models are materialised as tables too: the CSVs are parsed once, not on every reference.
            con.execute(f"create table {m} as {sql}")
            n = con.execute(f"select count(*) from {m}").fetchone()[0]
            if verbose:
                print(f"  built {layer:<10} {m:<22} {n:>10,} rows  ({time.time() - t0:5.1f}s)")
    return con


def export_parquet(con) -> None:
    for t in EXPORT_TABLES:
        con.execute(f"copy {t} to '{(PROCESSED_DIR / (t + '.parquet')).as_posix()}' (format parquet, compression zstd)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(RAW_DIR))
    ap.add_argument("--skip-tests", action="store_true")
    args = ap.parse_args()
    print("Building warehouse ...")
    con = build(args.raw)
    if not args.skip_tests:
        print("\nRunning data tests ...")
        res = run_tests(con)
        print(summarize(res))
        if any((not r.passed) and r.severity == "error" for r in res):
            raise SystemExit("Data tests failed")
    export_parquet(con)
    print("\nExported parquet to", PROCESSED_DIR)


if __name__ == "__main__":
    main()
