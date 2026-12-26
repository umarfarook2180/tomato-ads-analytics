"""M1 tests: the dbt-style data tests declared in models/schema.yml, plus structural checks on the star schema."""
import pytest

from pipeline.config import DB_PATH
from pipeline.data_tests import collect_tests, run_tests, summarize


@pytest.fixture(scope="module")
def con():
    import duckdb
    if not DB_PATH.exists():
        pytest.skip("warehouse not built: run `python -m pipeline.build`")
    c = duckdb.connect(str(DB_PATH), read_only=True)
    have = {r[0] for r in c.execute("select table_name from information_schema.tables").fetchall()}
    if "fact_orders" not in have:
        pytest.skip("fact tables missing (parquet-only deployment DB); run `python -m pipeline.build`")
    yield c
    c.close()


def test_schema_yml_declares_unique_not_null_relationship_tests():
    kinds = {t[2] for t in collect_tests()}
    assert {"unique", "not_null", "relationships", "accepted_values", "accepted_range", "unique_combination", "expression"} <= kinds


def test_all_error_severity_tests_pass(con):
    results = run_tests(con)
    failed = [r for r in results if not r.passed and r.severity == "error"]
    assert not failed, summarize(failed)


def test_known_data_quality_warnings_are_exactly_the_documented_ones(con):
    warns = {(r.model, r.column): r.failures for r in run_tests(con) if not r.passed and r.severity != "error"}
    assert warns == {("fact_orders", "customer_id"): 397, ("fact_clicks", "is_before_campaign_start"): 368}


def test_star_schema_grain_and_keys(con):
    q = lambda s: con.execute(s).fetchone()[0]
    assert q("select count(*) from dim_city") == 9
    assert q("select count(*) from dim_restaurant") == 1080
    assert q("select count(*) from dim_campaign") == 411
    assert q("select count(*) from dim_date") == 182
    assert q("select count(*) from fact_orders") == 811_935          # 813,135 raw - 1,200 duplicates
    assert q("select count(distinct order_id) from fact_orders") == 811_935
    assert q("select count(*) from fact_clicks") == 804_876
    assert q("select count(*) from mart_city_day") == 9 * 182
    assert q("select count(*) from mart_restaurant_day") == 1080 * 182


def test_city_aliases_are_cleaned(con):
    names = {r[0] for r in con.execute("select distinct city_name from dim_city").fetchall()}
    assert names == {"Ahmedabad", "Bengaluru", "Chennai", "Delhi", "Hyderabad", "Jaipur", "Kolkata", "Mumbai", "Pune"}
    assert con.execute("select count(*) from mart_orders where city in ('Bangalore','Bombay','Calcutta','New Delhi')").fetchone()[0] == 0


def test_launch_dates_match_first_observed_campaign_activity(con):
    rows = con.execute("""select c.city_name, c.boost_launch_date, min(cm.start_date) first_start
                          from dim_city c join dim_restaurant r using (city_id) join dim_campaign cm using (restaurant_id) group by all""").fetchall()
    for city, launch, first_start in rows:
        assert first_start >= launch, f"{city}: campaign before launch date"
        assert (first_start - launch).days <= 1, f"{city}: first campaign start {first_start} far from launch {launch}"
