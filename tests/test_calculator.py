"""Tests for the calculator arithmetic and its HTTP API (GET and POST)."""

import pytest
from fastapi.testclient import TestClient

from calculator.main import app
from calculator.operations import (
    DivisionByZeroError,
    ZeroToNegativePowerError,
    calculate,
)

client = TestClient(app)


# --- pure arithmetic -------------------------------------------------------

@pytest.mark.parametrize(
    "operation,a,b,expected",
    [
        ("add", 2, 3, "5"),
        ("subtract", 2, 3, "-1"),
        ("multiply", 2.5, 4, "10"),
        ("divide", 7, 2, "3.5"),
        ("power", 2, 3, "8"),
        ("power", 2, -1, "0.5"),
        ("modulo", 7, 3, "1"),
        ("add", "0.1", "0.2", "0.3"),  # Decimal: no float artefact
        ("ADD", 1, 2, "3"),  # case-insensitive
        (" + ", 1, 2, "3"),  # symbol alias + whitespace
    ],
)
def test_calculate(operation, a, b, expected):
    from decimal import Decimal

    assert calculate(operation, a, b) == Decimal(expected)


def test_calculate_divide_by_zero():
    with pytest.raises(DivisionByZeroError):
        calculate("divide", 1, 0)


def test_calculate_modulo_by_zero():
    with pytest.raises(DivisionByZeroError):
        calculate("modulo", 1, 0)


def test_calculate_zero_to_negative_power():
    with pytest.raises(ZeroToNegativePowerError):
        calculate("power", 0, -1)


def test_calculate_fractional_power_rejected():
    with pytest.raises(ValueError, match="whole number"):
        calculate("power", 2, "0.5")


def test_calculate_unknown_operation():
    with pytest.raises(ValueError, match="unknown operation"):
        calculate("square", 2, 3)


# --- HTTP API --------------------------------------------------------------

def test_index():
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["name"] == "Calculator API"


def test_get_calculate():
    resp = client.get("/calculate", params={"a": 2, "b": 3, "operation": "add"})
    assert resp.status_code == 200
    assert resp.json() == {"a": 2, "b": 3, "operation": "add", "result": 5}


def test_get_calculate_decimal_result():
    resp = client.get("/calculate", params={"a": 7, "b": 2, "operation": "divide"})
    assert resp.status_code == 200
    assert resp.json()["result"] == 3.5


def test_get_calculate_symbol_alias():
    resp = client.get("/calculate", params={"a": "0.1", "b": "0.2", "operation": "+"})
    assert resp.status_code == 200
    assert resp.json()["result"] == pytest.approx(0.3)


def test_post_calculate():
    resp = client.post("/calculate", json={"a": 10, "b": 4, "operation": "divide"})
    assert resp.status_code == 200
    assert resp.json() == {"a": 10, "b": 4, "operation": "divide", "result": 2.5}


def test_post_calculate_string_numbers():
    resp = client.post("/calculate", json={"a": "2.5", "b": "4", "operation": "multiply"})
    assert resp.status_code == 200
    assert resp.json()["result"] == 10


def test_get_divide_by_zero_returns_400():
    resp = client.get("/calculate", params={"a": 1, "b": 0, "operation": "divide"})
    assert resp.status_code == 400
    assert "division by zero" in resp.json()["detail"]


def test_post_divide_by_zero_returns_400():
    resp = client.post("/calculate", json={"a": 1, "b": 0, "operation": "divide"})
    assert resp.status_code == 400


def test_get_unknown_operation_returns_422():
    resp = client.get("/calculate", params={"a": 1, "b": 2, "operation": "square"})
    assert resp.status_code == 422
    assert "unknown operation" in str(resp.json()["detail"])


def test_post_unknown_operation_returns_422():
    resp = client.post("/calculate", json={"a": 1, "b": 2, "operation": "square"})
    assert resp.status_code == 422


def test_get_missing_parameter_returns_422():
    resp = client.get("/calculate", params={"a": 1, "operation": "add"})
    assert resp.status_code == 422


def test_post_non_numeric_returns_422():
    resp = client.post("/calculate", json={"a": "hello", "b": 2, "operation": "add"})
    assert resp.status_code == 422


def test_post_missing_field_returns_422():
    resp = client.post("/calculate", json={"a": 1, "operation": "add"})
    assert resp.status_code == 422


def test_get_wrong_method_not_allowed():
    assert client.put("/calculate", json={"a": 1, "b": 2, "operation": "add"}).status_code == 405
