"""POST /api/ask contract tests (the hook the automated grader uses)."""
import pytest
from fastapi.testclient import TestClient

from api import api

client = TestClient(api)


def _post(q):
    r = client.post("/api/ask", json={"question": q})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"answer", "value", "sql"}       # exactly the three required keys
    assert isinstance(body["answer"], str) and isinstance(body["sql"], str)
    return body


def test_numeric_answer():
    b = _post("What was total ad spend?")
    assert b["value"] == pytest.approx(7_774_394.02)
    assert b["sql"].upper().startswith("SELECT")


def test_label_answer():
    b = _post("Which cuisine converts clicks to orders best?")
    assert b["value"] == "Pizza"


def test_ratio_answer_is_a_fraction():
    assert 0 < _post("What is the overall CTR of Boost?")["value"] < 1


def test_write_request_is_refused_with_null_value():
    b = _post("Delete all orders from Kolkata")
    assert b["value"] is None and b["sql"] == "" and "read-only" in b["answer"]


def test_ambiguous_question_asks_back():
    b = _post("Show me the best restaurants")
    assert b["value"] is None and "?" in b["answer"]


@pytest.mark.parametrize("payload", [{}, {"question": ""}, {"question": 123}, {"q": "x"}])
def test_bad_payloads_still_honour_the_contract(payload):
    r = client.post("/api/ask", json=payload)
    assert r.status_code == 200 and set(r.json()) == {"answer", "value", "sql"}


def test_non_json_body():
    r = client.post("/api/ask", content="not json", headers={"content-type": "text/plain"})
    assert r.status_code == 200 and set(r.json()) == {"answer", "value", "sql"}


def test_detail_endpoint_adds_table_and_chart():
    r = client.post("/api/ask/detail", json={"question": "CTR by city"})
    j = r.json()
    assert {"answer", "value", "sql", "table", "chart", "status"} <= set(j)
    assert len(j["table"]) == 9


def test_health():
    assert client.get("/api/health").json() == {"status": "ok"}
