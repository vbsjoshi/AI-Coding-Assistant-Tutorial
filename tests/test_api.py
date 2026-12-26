"""Tests for the app/ FastAPI calculator: health, arithmetic, /calculate,
history, validation, and security (no eval, no code execution)."""

import ast
import pathlib

import pytest
from fastapi.testclient import TestClient

from app.history import history_store
from app.main import app
from app.parser import ExpressionError, evaluate

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_history():
    """Every test starts from an empty history."""
    history_store.clear()
    yield
    history_store.clear()


# --- GET /health ------------------------------------------------------------

def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# --- binary arithmetic endpoints -------------------------------------------

@pytest.mark.parametrize(
    "path,a,b,expected",
    [
        ("/add", 2, 3, 5),
        ("/add", 2.5, 0.5, 3.0),
        ("/subtract", 2, 3, -1),
        ("/multiply", 2.5, 4, 10.0),
        ("/multiply", -2, 3, -6),
        ("/divide", 7, 2, 3.5),
        ("/divide", 10, 4, 2.5),
        ("/power", 2, 3, 8),
        ("/power", 2, -1, 0.5),
        ("/power", 0, 0, 1),
        ("/power", 9, 0.5, 3.0),
    ],
)
def test_binary_operations(path, a, b, expected):
    resp = client.post(path, json={"a": a, "b": b})
    assert resp.status_code == 200
    body = resp.json()
    assert body["a"] == a and body["b"] == b
    assert body["operation"] == path.lstrip("/")
    assert body["result"] == expected


def test_divide_by_zero_returns_400():
    resp = client.post("/divide", json={"a": 1, "b": 0})
    assert resp.status_code == 400
    assert "division by zero" in resp.json()["detail"]
    assert client.get("/history").json() == []  # failures are not recorded


def test_divide_zero_by_zero_returns_400():
    assert client.post("/divide", json={"a": 0, "b": 0}).status_code == 400


def test_power_zero_to_negative_returns_400():
    assert client.post("/power", json={"a": 0, "b": -1}).status_code == 400


def test_power_overflow_returns_400():
    assert client.post("/power", json={"a": 10.0, "b": 400}).status_code == 400


def test_power_negative_base_fractional_exponent_returns_400():
    assert client.post("/power", json={"a": -2, "b": 0.5}).status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"a": True, "b": 2},      # bool is not a number
        {"a": "5", "b": 2},       # numeric string rejected (strict)
        {"a": 1, "b": "2"},
        {"a": None, "b": 2},
        {"a": 1},                 # missing b
        {"b": 2},                 # missing a
        {"a": [1], "b": 2},
    ],
)
def test_binary_strict_validation_returns_422(payload):
    assert client.post("/add", json=payload).status_code == 422


def test_binary_wrong_method_returns_405():
    assert client.get("/add").status_code == 405


# --- POST /calculate: safe AST parser --------------------------------------

@pytest.mark.parametrize(
    "expression,expected",
    [
        ("2+3*4", 14),          # precedence
        ("(2+3)*4", 20),
        ("2**3", 8),
        ("-5", -5),
        ("+5", 5),
        ("--5", 5),
        ("10/4", 2.5),
        ("10%3", 1),
        ("7-2", 5),
        ("2.5*4", 10.0),
        ("2**3**2", 512),       # right-associative, like Python
        ("3*(4+5)/9", 3.0),
        ("0.1+0.2", pytest.approx(0.3)),
    ],
)
def test_calculate_expressions(expression, expected):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 200
    assert resp.json()["expression"] == expression
    assert resp.json()["result"] == expected


@pytest.mark.parametrize(
    "expression",
    [
        "1/0", "1%0",            # division / modulo by zero
        "0**-1", "(-2)**0.5",    # undefined / non-real power
        "9**9**9",               # exponent guard
        "1 +", "", "   ",        # syntax errors / empty
        "__import__('os').system('echo pwned')",  # code execution attempts
        "open('/etc/passwd')",
        "x + 1",                 # names
        "[1, 2]", "'hello'",     # containers / strings
        "1 == 1",                # comparisons
        "1; import os",          # statements
        "True", "None",          # non-numeric constants
        "lambda: 1", "(1, 2)",
        "1" * 201,               # over MAX_EXPRESSION_LENGTH
        "-" * 40 + "1",  # too deeply nested (unary chain; parens add no AST depth)
        "1 << 2", "1 & 2", "~1",  # unsupported operators
    ],
)
def test_calculate_rejects_unsafe_or_bad_expressions(expression):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 400
    assert client.get("/history").json() == []  # failures are not recorded


def test_calculate_non_string_expression_returns_422():
    assert client.post("/calculate", json={"expression": 42}).status_code == 422
    assert client.post("/calculate", json={}).status_code == 422


def test_parser_evaluate_unit():
    assert evaluate("2+3*4") == 14
    assert evaluate("-(2+3)") == -5
    with pytest.raises(ExpressionError):
        evaluate("__import__('os')")
    with pytest.raises(ExpressionError):
        evaluate("1/0")


def test_no_eval_or_exec_anywhere_in_app():
    """Security invariant: the app must never use eval/exec."""
    app_dir = pathlib.Path(__file__).resolve().parent.parent / "app"
    for source_file in app_dir.glob("*.py"):
        tree = ast.parse(source_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}, (
                    f"{source_file.name} calls {node.func.id}()"
                )


# --- GET /history -----------------------------------------------------------

def test_history_empty_initially():
    resp = client.get("/history")
    assert resp.status_code == 200
    assert resp.json() == []


def test_history_records_binary_and_calculate_most_recent_first():
    client.post("/add", json={"a": 1, "b": 2})
    client.post("/calculate", json={"expression": "3*3"})
    entries = client.get("/history").json()
    assert len(entries) == 2
    assert entries[0]["operation"] == "calculate"
    assert entries[0]["expression"] == "3*3"
    assert entries[0]["result"] == 9
    assert entries[1]["operation"] == "add"
    assert entries[1]["a"] == 1 and entries[1]["b"] == 2
    assert entries[1]["result"] == 3
    assert "timestamp" in entries[0]


def test_history_capped_at_20():
    for i in range(21):
        client.post("/add", json={"a": i, "b": 0})
    entries = client.get("/history").json()
    assert len(entries) == 20
    # The first call (a=0) was evicted; the newest is first.
    assert entries[0]["a"] == 20
    assert entries[-1]["a"] == 1
