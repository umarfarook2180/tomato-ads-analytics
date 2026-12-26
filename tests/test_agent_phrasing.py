"""Phrasing-variation tests found by probing the analyst with questions it was not tuned on."""
import pytest

from agent.text_to_sql import ask


@pytest.mark.parametrize("q,expected", [
    ("How many restaurants are in Pune?", 120),
    ("how did ad spend change from week 10 to week 11", 0.826),
    ("How much did Chennai spend per click last month?", 9.77),
    ("Which payment method is most used?", "UPI"),
    ("What was the lowest week for ad spend?", 8),
    ("How many clicks did Boost get in August?", 270_662),
    ("What share of orders are paid by UPI?", 0.680),
    ("Compare GMV in June and July", -0.0332),
])
def test_phrasing_variations(q, expected):
    a = ask(q)
    assert a.status == "answered"
    if isinstance(expected, str):
        assert a.value == expected
    else:
        assert a.value == pytest.approx(expected, rel=0.01)


def test_incremental_roas_for_a_named_segment():
    a = ask("what is the incremental ROAS for pizza")
    assert a.kind == "recipe:incr_entity" and "Pizza" in a.text and "res_iroas_segments" in a.sql


def test_anomalies_can_be_scoped_to_a_city():
    a = ask("any anomalies in Kolkata?")
    assert "Kolkata" in a.text and a.value > 0 and "WHERE city IN ('Kolkata')" in a.sql
