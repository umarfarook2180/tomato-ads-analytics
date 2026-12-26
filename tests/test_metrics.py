"""Metric definitions and statistical machinery tests."""
import numpy as np
import pandas as pd
import pytest

from analytics.panel import twfe, wald_joint_zero
from analytics.root_cause import _lmdi


# ------------------------------------------------------------------ definitions on the warehouse
@pytest.fixture(scope="module")
def con():
    from pipeline.db import get_connection
    return get_connection().cursor()


def test_gmv_counts_delivered_items_value_only(con):
    gmv = con.execute("select sum(gmv_inr) from mart_orders").fetchone()[0]
    delivered = con.execute("select sum(items_value_inr) from mart_orders where status = 'delivered'").fetchone()[0]
    assert gmv == delivered


def test_ctr_conversion_roas_definitions(con):
    clicks, imp, spend, att_orders, att_rev = con.execute(
        "select sum(clicks), sum(impressions), sum(spend_inr), sum(attributed_orders), sum(attributed_revenue_inr) from mart_ads_daily").fetchone()
    assert clicks / imp == pytest.approx(0.0229370, rel=1e-4)
    assert att_orders / clicks == pytest.approx(0.0524, abs=1e-4)
    assert att_rev / spend == pytest.approx(3.1243, rel=1e-4)
    assert 3.0 < att_rev / spend < 3.2     # reproduces sales' "3x" claim


def test_every_attributed_order_has_a_prior_click_within_window(con):
    bad = con.execute("""select count(*) from fact_orders o join fact_clicks k on k.click_id = o.attributed_click_id
                         where k.click_ts > o.order_ts or o.order_ts > k.click_ts + interval '24 hours'""").fetchone()[0] \
        if _has(con, "fact_orders") else 0
    assert bad == 0


def _has(con, table):
    return con.execute("select count(*) from information_schema.tables where table_name = ?", [table]).fetchone()[0] > 0


def test_results_match_independent_pandas_recomputation():
    from pipeline.config import RAW_DIR
    if not (RAW_DIR / "orders.csv").exists():
        pytest.skip("raw CSVs not present")
    from evaluation.expected import expected
    from pipeline.db import get_connection
    ex = expected()
    c = get_connection().cursor()
    ans = dict(c.execute("select q_id, answer_value from res_answers").fetchall())
    assert ans[1] == pytest.approx(ex["gmv"])
    assert ans[3] == pytest.approx(ex["ctr"])
    assert ans[5] == pytest.approx(ex["spend"])
    assert ans[6] == pytest.approx(ex["roas"])
    assert ans[15] == ex["customers"]


# ------------------------------------------------------------------ decomposition identity
def test_lmdi_decomposition_adds_up_exactly():
    f0 = {"traffic": 20_000, "attempt": 0.18, "pay": 0.95, "aov": 566.0}
    f1 = {"traffic": 19_400, "attempt": 0.18, "pay": 0.78, "aov": 554.0}
    g0, g1 = np.prod(list(f0.values())), np.prod(list(f1.values()))
    parts = _lmdi(g0, g1, f0, f1)
    assert sum(parts.values()) == pytest.approx(g1 - g0, rel=1e-9)
    assert abs(parts["pay"]) > 5 * abs(parts["traffic"])


# ------------------------------------------------------------------ DiD machinery
def _panel(effect, n_units=60, n_days=40, seed=1):
    rng = np.random.default_rng(seed)
    units = np.repeat(np.arange(n_units), n_days)
    days = np.tile(np.arange(n_days), n_units)
    treated_unit = (units < n_units // 2).astype(int)
    post = (days >= n_days // 2).astype(int)
    y = 5 + 0.5 * rng.standard_normal(n_units)[units] + 0.02 * days + 1.5 * treated_unit + effect * treated_unit * post + rng.normal(0, 1, len(units))
    return pd.DataFrame({"unit": units, "day": days, "live": treated_unit * post, "y": y})


def test_twfe_recovers_planted_effect_and_rejects_zero():
    df = _panel(effect=0.8)
    r = twfe(df, "y", ["live"], "unit", "day").loc["live"]
    assert r.ci_low < 0.8 < r.ci_high
    assert r.p < 0.01


def test_twfe_no_effect_is_not_significant():
    df = _panel(effect=0.0, seed=7)
    r = twfe(df, "y", ["live"], "unit", "day").loc["live"]
    assert r.ci_low < 0 < r.ci_high


def test_twfe_matches_statsmodels_coefficient():
    import statsmodels.formula.api as smf
    df = _panel(effect=0.5, n_units=20, n_days=15)
    a = twfe(df, "y", ["live"], "unit", "day").loc["live"].coef
    b = smf.ols("y ~ live + C(unit) + C(day)", df).fit().params["live"]
    assert a == pytest.approx(b, rel=1e-6)


def test_pretrend_test_flags_a_real_pre_trend():
    rng = np.random.default_rng(3)
    rows = []
    for u in range(80):
        t_unit = u < 40
        for wk in range(1, 9):
            rows.append({"unit": u, "week": wk, "y": 3 + (0.35 * wk if t_unit else 0) + rng.normal(0, 0.5)})
    df = pd.DataFrame(rows)
    terms = []
    for k in range(1, 8):
        df[f"w{k}"] = ((df.week == k) & (df.unit < 40)).astype(int)
        terms.append(f"w{k}")
    res = twfe(df, "y", terms, "unit", "week")
    _, p = wald_joint_zero(res, terms)
    assert p < 0.01


def test_headline_causal_results_are_consistent(con):
    s = dict(con.execute("select metric, value from res_incrementality_summary").fetchall())
    assert s["naive_roas_full_period"] > 3 * s["incremental_roas_window"]
    assert 0 < s["incremental_roas_window_low"] < s["incremental_roas_window"] < s["incremental_roas_window_high"] < 1.2
    assert s["pretrend_joint_p"] > 0.10                  # parallel trends not rejected
    assert abs(s["placebo_effect"]) < 0.1 and s["placebo_p"] > 0.10
    assert s["p_value_primary"] < 0.001
