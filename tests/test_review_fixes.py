"""Tests for the senior review findings, written before the fixes:

1. Null byte in /calculate expression must be 400, not 500.
2. /power must reject unbounded exponents / oversized results (400),
   never hang or 500.
3. Non-finite results (Infinity from overflow) must be 400, never
   200 with invalid JSON.
4. Non-finite inputs (1e999, NaN, Infinity) must be rejected (422).
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.history import history_store
from app.main import app

client = TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _clean_history():
    history_store.clear()
    yield
    history_store.clear()


# --- 1. null byte -----------------------------------------------------------

def test_calculate_null_byte_returns_400():
    resp = client.post("/calculate", json={"expression": "1\x002"})
    assert resp.status_code == 400


def test_calculate_null_byte_is_not_recorded():
    client.post("/calculate", json={"expression": "1\x002"})
    assert client.get("/history").json() == []


# --- 2. /power bounds -------------------------------------------------------

@pytest.mark.parametrize(
    "payload",
    [
        {"a": 10, "b": 10000},  # 10001-digit result: exceeds int->str limit
        {"a": 2, "b": 1000000000},  # unbounded exponent: hang/OOM risk
        {"a": 10, "b": -1000000000},
        {"a": 2.0, "b": 10000},  # float overflow
    ],
)
def test_power_unbounded_exponent_returns_400(payload):
    resp = client.post("/power", json=payload)
    assert resp.status_code == 400


def test_power_within_bound_still_works():
    resp = client.post("/power", json={"a": 2, "b": 10})
    assert resp.status_code == 200
    assert resp.json()["result"] == 1024


# --- 3. non-finite results --------------------------------------------------

@pytest.mark.parametrize(
    "path,payload",
    [
        ("/multiply", {"a": 1e308, "b": 10}),
        ("/add", {"a": 1e308, "b": 1e308}),
        ("/subtract", {"a": -1e308, "b": 1e308}),
        ("/divide", {"a": 1e308, "b": 1e-308}),
        ("/power", {"a": 10.0, "b": 400}),
    ],
)
def test_binary_non_finite_result_returns_400(path, payload):
    resp = client.post(path, json=payload)
    assert resp.status_code == 400


@pytest.mark.parametrize(
    "expression",
    ["1e308 * 10", "1e308 + 1e308", "1e308 - -1e308", "1e308 / 1e-308", "1e999"],
)
def test_calculate_non_finite_result_returns_400(expression):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 400


def test_non_finite_result_is_valid_json_or_error():
    # A 200 must never carry a non-JSON value like Infinity / null-for-inf.
    resp = client.post("/multiply", json={"a": 1e308, "b": 10})
    assert resp.status_code == 400
    body = json.loads(resp.text)  # must parse as strict JSON
    assert "detail" in body


# --- 4. non-finite inputs ---------------------------------------------------

@pytest.mark.parametrize(
    "raw",
    [
        b'{"a": 1e999, "b": 1}',
        b'{"a": NaN, "b": 1}',
        b'{"a": Infinity, "b": 1}',
        b'{"a": 1, "b": -Infinity}',
        b'{"a": 1, "b": 1e999}',
    ],
)
def test_binary_non_finite_input_returns_422(raw):
    resp = client.post("/add", content=raw, headers={"Content-Type": "application/json"})
    assert resp.status_code == 422


def test_calculate_non_finite_constant_rejected():
    # 1e999 parses to inf as a float constant; must not return 200.
    resp = client.post("/calculate", json={"expression": "1e999"})
    assert resp.status_code == 400


# --- 5. integer result-digit bound ------------------------------------------

# 3000-digit operands: finite ints that would serialize, but a result
# over 4300 digits hits Python's int->str limit at JSON encoding time.
def test_power_huge_int_result_returns_400():
    resp = client.post("/power", json={"a": 999999999999999999999999999999, "b": 1000})
    assert resp.status_code == 400


def test_power_huge_int_result_not_recorded():
    client.post("/power", json={"a": 999999999999999999999999999999, "b": 1000})
    assert client.get("/history").status_code == 200
    assert client.get("/history").json() == []


@pytest.mark.parametrize(
    "path",
    ["/add", "/subtract", "/multiply"],
)
def test_binary_huge_int_operands_return_400(path):
    payload = {"a": 10**3000, "b": 10**3000}
    if path == "/subtract":
        payload = {"a": 10**3000, "b": -10**3000}  # difference also > 4300 digits
    assert client.post(path, json=payload).status_code == 400


def test_calculate_nested_pow_over_digit_bound_returns_400():
    # Inner 10**1000 is legal; (10**1000)**1000 = 10**1000000 has 1e6 digits.
    assert client.post("/calculate", json={"expression": "(10**1000)**1000"}).status_code == 400


# --- 6. OverflowError converting huge int to float ---------------------------

@pytest.mark.parametrize(
    "expression",
    ["10**1000/1", "10**1000 + 1.0", "10**1000 * 1.0", "10**1000 % 1.0"],
)
def test_calculate_huge_int_mixed_with_float_returns_400(expression):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 400


def test_binary_huge_int_mixed_with_float_returns_400():
    resp = client.post("/add", json={"a": 10**1000, "b": 1.0})
    assert resp.status_code == 400
