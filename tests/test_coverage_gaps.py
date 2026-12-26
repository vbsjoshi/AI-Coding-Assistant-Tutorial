"""Coverage-gap tests, written from the request alone (not from reading
coverage output): the remaining parser branches that a user can reach
through POST /calculate, plus history unit behaviour.

The overflow/non-finite power guards in app/parser.py are exercised here
through the same door as a user: a POST /calculate with an expression
whose power result overflows a float (e.g. 10.0 ** 400 -> inf).
"""

import pytest
from fastapi.testclient import TestClient

from app.history import HistoryStore
from app.main import app
from app.parser import ExpressionError, evaluate

client = TestClient(app)


# --- /calculate: power overflow guards (parser lines 116-117, 121) ---------

@pytest.mark.parametrize(
    "expression",
    [
        "10.0 ** 400",     # float overflow -> OverflowError, caught in _pow
        "2.0 ** 10000",    # also over the exponent bound, still a clean 400
        "(-10.0) ** 401",  # odd negative-base float power -> inf
        "10 ** 1001",      # exponent bound, clean 400
    ],
)
def test_calculate_power_overflow_returns_400_not_5xx(expression):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 400
    assert resp.json()["detail"]


def test_calculate_large_but_finite_power_succeeds():
    # Just inside the exponent bound and still finite: must succeed.
    resp = client.post("/calculate", json={"expression": "2.0 ** 1000"})
    assert resp.status_code == 200
    assert resp.json()["result"] == 2.0**1000


def test_parser_overflow_guards_raise_expression_error():
    with pytest.raises(ExpressionError):
        evaluate("10.0 ** 400")
    with pytest.raises(ExpressionError):
        evaluate("10 ** 1001")


def test_parser_non_numeric_and_non_string_inputs_rejected():
    # Direct calls with values the HTTP layer would normally screen first;
    # the parser itself must still refuse them.
    with pytest.raises(ExpressionError):
        evaluate(42)  # type: ignore[arg-type]
    with pytest.raises(ExpressionError):
        evaluate("True")


# --- history store unit behaviour -------------------------------------------

def test_history_store_maxlen_eviction_and_order():
    store = HistoryStore(maxlen=3)
    for i in range(5):
        store.record({"operation": "add", "a": i, "b": 0, "result": i})
    entries = store.all()
    assert len(entries) == 3
    assert [entry["a"] for entry in entries] == [4, 3, 2]  # newest first
    assert all("timestamp" in entry for entry in entries)


def test_history_store_clear():
    store = HistoryStore(maxlen=3)
    store.record({"operation": "add", "a": 1, "b": 1, "result": 2})
    store.clear()
    assert store.all() == []
