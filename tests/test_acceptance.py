"""Acceptance tests, written from the request (not from the implementation).

Covers only what the request promises: health, the five binary operations,
/calculate with a safe parser (no eval), strict numeric validation, 400 on
divide-by-zero, and the last-20 in-memory history. There are no users,
roles, organisations or records in this request, so those refusal cases do
not apply; the equivalent refusals here are bad input, wrong methods and
unsafe expressions.
"""

import ast
import pathlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.history import history_store
from app.main import app

client = TestClient(app)
ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clean_history():
    history_store.clear()
    yield
    history_store.clear()


def test_health_reports_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path,a,b,expected",
    [
        ("/add", 7, 2, 9),
        ("/subtract", 7, 2, 5),
        ("/multiply", 7, 2, 14),
        ("/divide", 7, 2, 3.5),
        ("/power", 2, 3, 8),
        ("/add", 2.5, 0.5, 3.0),
        ("/divide", 10, 4, 2.5),
        ("/power", 2, -1, 0.5),
    ],
)
def test_binary_operations_return_hand_checked_results(path, a, b, expected):
    resp = client.post(path, json={"a": a, "b": b})
    assert resp.status_code == 200
    body = resp.json()
    assert body["a"] == a and body["b"] == b
    assert body["operation"] == path.lstrip("/")
    assert body["result"] == expected


def test_zero_and_one_boundaries():
    assert client.post("/add", json={"a": 0, "b": 0}).json()["result"] == 0
    assert client.post("/multiply", json={"a": 1, "b": 1}).json()["result"] == 1
    assert client.post("/power", json={"a": 0, "b": 0}).json()["result"] == 1
    assert client.post("/divide", json={"a": 5, "b": 5}).json()["result"] == 1.0


def test_divide_by_zero_and_zero_over_zero_return_400_and_leave_no_history():
    assert client.post("/divide", json={"a": 1, "b": 0}).status_code == 400
    assert client.post("/divide", json={"a": 0, "b": 0}).status_code == 400
    assert client.get("/history").json() == []


def test_power_zero_to_negative_and_overflow_return_400():
    assert client.post("/power", json={"a": 0, "b": -1}).status_code == 400
    assert client.post("/power", json={"a": 10.0, "b": 400}).status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"a": True, "b": 2},   # boolean is not a number
        {"a": "5", "b": 2},    # numeric string must not be coerced
        {"a": 1, "b": "2"},
        {"a": None, "b": 2},
        {"a": 1},              # missing b
        {"b": 2},              # missing a
    ],
)
def test_strict_validation_rejects_non_numbers_and_missing_fields(payload):
    assert client.post("/add", json=payload).status_code == 422
    assert client.get("/history").json() == []


def test_calculate_respects_precedence_and_parentheses():
    cases = [("2+3*4", 14), ("(2+3)*4", 20), ("2**3", 8), ("-5", -5), ("10/4", 2.5)]
    for expression, expected in cases:
        resp = client.post("/calculate", json={"expression": expression})
        assert resp.status_code == 200, expression
        assert resp.json() == {"expression": expression, "result": expected}


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('echo pwned')",
        "open('/etc/passwd')",
        "x + 1",
        "[1, 2]",
        "'hello'",
        "1 == 1",
        "1; import os",
        "lambda: 1",
    ],
)
def test_calculate_rejects_code_execution_and_non_arithmetic(expression):
    resp = client.post("/calculate", json={"expression": expression})
    assert resp.status_code == 400
    assert client.get("/history").json() == []


@pytest.mark.parametrize("expression", ["1/0", "1%0", "0**-1"])
def test_calculate_rejects_division_modulo_by_zero(expression):
    assert client.post("/calculate", json={"expression": expression}).status_code == 400


@pytest.mark.parametrize("expression", ["", "   ", "1 +"])
def test_calculate_rejects_empty_and_syntax_error_expressions(expression):
    assert client.post("/calculate", json={"expression": expression}).status_code == 400


def test_duplicate_request_creates_a_second_history_entry():
    payload = {"a": 1, "b": 2}
    assert client.post("/add", json=payload).status_code == 200
    assert client.post("/add", json=payload).status_code == 200
    entries = client.get("/history").json()
    assert len(entries) == 2
    assert all(e["operation"] == "add" and e["result"] == 3 for e in entries)


def test_history_is_empty_before_any_calculation():
    resp = client.get("/history")
    assert resp.status_code == 200
    assert resp.json() == []


def test_history_is_most_recent_first_across_operations():
    client.post("/add", json={"a": 1, "b": 2})
    client.post("/calculate", json={"expression": "3*3"})
    entries = client.get("/history").json()
    assert len(entries) == 2
    assert entries[0]["operation"] == "calculate" and entries[0]["result"] == 9
    assert entries[1]["operation"] == "add" and entries[1]["result"] == 3


def test_history_caps_at_exactly_20_and_evicts_the_oldest():
    for i in range(20):  # exactly the limit: nothing evicted yet
        client.post("/add", json={"a": i, "b": 0})
    entries = client.get("/history").json()
    assert len(entries) == 20 and entries[-1]["a"] == 0
    client.post("/add", json={"a": 20, "b": 0})  # 21st call evicts the first
    entries = client.get("/history").json()
    assert len(entries) == 20
    assert entries[0]["a"] == 20 and entries[-1]["a"] == 1


def test_failed_requests_never_enter_history():
    client.post("/add", json={"a": 1, "b": 1})
    client.post("/divide", json={"a": 1, "b": 0})       # 400
    client.post("/add", json={"a": "x", "b": 1})        # 422
    client.post("/calculate", json={"expression": "1/0"})  # 400
    entries = client.get("/history").json()
    assert len(entries) == 1 and entries[0]["result"] == 2


def test_concurrent_requests_at_the_cap_all_recorded_once():
    def post(i):
        # One client per thread: TestClient is not safe to share concurrently.
        return TestClient(app).post("/add", json={"a": i, "b": 0}).status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        assert list(pool.map(post, range(20))) == [200] * 20
    entries = client.get("/history").json()
    assert len(entries) == 20
    assert sorted(e["a"] for e in entries) == list(range(20))  # none lost/duplicated


def test_concurrent_requests_over_the_cap_never_exceed_20():
    def post(i):
        return TestClient(app).post("/add", json={"a": i, "b": 0}).status_code

    with ThreadPoolExecutor(max_workers=30) as pool:
        assert list(pool.map(post, range(30))) == [200] * 30
    assert len(client.get("/history").json()) == 20


def test_wrong_method_and_unknown_route_are_refused():
    assert client.get("/add").status_code == 405
    assert client.get("/nonexistent").status_code == 404


def test_no_eval_or_exec_anywhere_in_app_source():
    app_dir = ROOT / "app"
    for source_file in app_dir.glob("*.py"):
        tree = ast.parse(source_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}, (
                    f"{source_file.name} calls {node.func.id}()"
                )


def test_dockerfile_uses_python312_slim_nonroot_and_layer_caching():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in text
    assert "USER appuser" in text
    assert text.index("COPY requirements.txt") < text.index("COPY app/")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "build:" in compose and "8000:8000" in compose
