"""Run every analysis and persist results as res_* tables (and parquet) so all surfaces quote the same numbers.

Usage: python -m analytics.run_all
"""
from __future__ import annotations

import time

import duckdb
import pandas as pd

from analytics import answers, incrementality, root_cause
from pipeline.config import DB_PATH, PROCESSED_DIR

RESULTS_DIR = PROCESSED_DIR / "results"


def save(con, tables: dict[str, pd.DataFrame]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df = df.copy()
        con.register("_tmp_df", df)
        con.execute(f"create or replace table {name} as select * from _tmp_df")
        con.unregister("_tmp_df")
        con.execute(f"copy {name} to '{(RESULTS_DIR / (name + '.parquet')).as_posix()}' (format parquet, compression zstd)")


def main() -> None:
    con = duckdb.connect(str(DB_PATH))
    t0 = time.time()
    results: dict[str, pd.DataFrame] = {}

    print("M3 incrementality ...")
    results.update(incrementality.run_all(con))
    print("M4 week-21 root cause ...")
    results.update(root_cause.run_all(con))
    print("M2 business questions ...")
    ans, sens = answers.build_answers(con)
    results["res_answers"] = ans
    results["res_attribution_sensitivity"] = sens
    save(con, results)         # persist core results first: the bonus modules read res_iroas_segments from the warehouse

    print("Bonus: budget optimizer, forecast, anomaly alerts ...")
    from analytics import anomalies, forecasting, optimizer
    bonus: dict[str, pd.DataFrame] = {}
    bonus.update(optimizer.run_all(con))
    bonus.update(forecasting.run_all(con))
    bonus.update(anomalies.run_all(con))
    save(con, bonus)
    results.update(bonus)

    print(f"Saved {len(results)} result tables in {time.time() - t0:.0f}s")
    con.close()


if __name__ == "__main__":
    main()
