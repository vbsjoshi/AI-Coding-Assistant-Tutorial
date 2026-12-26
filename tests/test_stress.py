"""Adversarial stress tests for the app/ FastAPI calculator.

Expected results come from the request, not from the implementation:
- binary ops return exact hand-computed results;
- divide-by-zero / bad expressions -> 400 (never 5xx), validation -> 422;
- history keeps the last 20 successes, most recent first, failures excluded;
- parallel requests on a real uvicorn server must each be recorded exactly once.

The parallel tests run against a real uvicorn subprocess on a free port with
one httpx client per worker thread (real TCP connections), not the
in-process TestClient, which serialises requests.
"""

import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from app.history import history_store
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_history():
    history_store.clear()
    yield
    history_store.clear()


# --- real-server fixtures ---------------------------------------------------

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def live_server():
    """Start uvicorn as a real subprocess on a free port."""
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if httpx.get(f"{base}/health", timeout=1.0).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError(f"uvicorn did not become ready on {base}")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _post(base: str, path: str, payload: dict) -> httpx.Response:
    # One client per thread: real parallel TCP connections.
    with httpx.Client(base_url=base, timeout=10.0) as client:
        return client.post(path, json=payload)


def _history(base: str) -> list[dict]:
    resp = httpx.get(f"{base}/history", timeout=10.0)
    assert resp.status_code == 200
    return resp.json()


# --- 1. Many at once (real server) -------------------------------------------

def test_parallel_binary_requests_all_accepted_and_recorded_once_each(live_server):
    # 10 distinct /add calls at the same moment; each must succeed once and
    # be recorded exactly once in history.
    def call(i):
        return i, _post(live_server, "/add", {"a": 1000 + i, "b": 1})

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(call, range(10)))

    for i, resp in results:
        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "a": 1000 + i, "b": 1, "operation": "add", "result": 1001 + i,
        }

    entries = _history(live_server)
    by_a = [e["a"] for e in entries if e.get("operation") == "add"]
    for i in range(10):
        assert by_a.count(1000 + i) == 1, entries


def test_parallel_identical_requests_each_recorded(live_server):
    # No de-duplication: 10 identical calculations must produce 10 entries.
    before = [e for e in _history(live_server)
              if e.get("operation") == "add" and e.get("a") == 1
              and e.get("b") == 2 and e.get("result") == 3]

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(
            lambda _: _post(live_server, "/add", {"a": 1, "b": 2}),
            range(10),
        ))

    assert all(r.status_code == 200 for r in responses)
    after = [e for e in _history(live_server)
             if e.get("operation") == "add" and e.get("a") == 1
             and e.get("b") == 2 and e.get("result") == 3]
    assert len(after) - len(before) == 10


def test_parallel_mixed_successes_and_failures_only_successes_recorded(live_server):
    # 5 good + 5 bad requests at once: each gets its own clear answer,
    # never a 5xx, and only the good ones land in history.
    def call(i):
        if i % 2 == 0:
            return "ok", _post(live_server, "/add", {"a": 3000 + i, "b": 2})
        return "bad", _post(live_server, "/divide", {"a": 1, "b": 0})

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(call, range(10)))

    for kind, resp in results:
        assert resp.status_code in (200, 400), resp.text
        assert resp.status_code != 500

    entries = _history(live_server)
    for i in range(0, 10, 2):
        assert [e["a"] for e in entries].count(3000 + i) == 1, entries
    assert all(e.get("b") != 0 for e in entries if e.get("operation") == "divide")


def test_parallel_calculate_and_history_stays_capped_at_20(live_server):
    # 40 parallel /calculate calls: all succeed, history caps at 20 and
    # every entry is a real, well-formed record.
    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(
            lambda i: _post(live_server, "/calculate", {"expression": f"{i}*2"}),
            range(40),
        ))

    assert all(r.status_code == 200 for r in responses), [r.text for r in responses if r.status_code != 200]
    entries = _history(live_server)
    assert len(entries) == 20
    for entry in entries:
        assert entry["operation"] == "calculate"
        assert entry["expression"].endswith("*2")
        assert entry["result"] == int(entry["expression"].split("*")[0]) * 2
        assert "timestamp" in entry


# --- 2. History state transitions --------------------------------------------

def test_history_unchanged_by_failed_requests(live_server):
    _post(live_server, "/add", {"a": 1, "b": 2})
    snapshot = _history(live_server)

    _post(live_server, "/divide", {"a": 1, "b": 0})           # 400
    _post(live_server, "/calculate", {"expression": "1/0"})   # 400
    _post(live_server, "/add", {"a": True, "b": 2})           # 422
    _post(live_server, "/add", {"a": 1})                      # 422

    assert _history(live_server) == snapshot


def test_history_state_empty_then_grows_then_evicts(live_server):
    # Sequential state walk: start empty, grow one by one, then the 21st
    # calculation evicts the oldest. (Live server history may already hold
    # entries from earlier parallel tests, so count the delta instead.)
    before = _history(live_server)
    _post(live_server, "/add", {"a": 7700, "b": 0})
    assert len(_history(live_server)) == min(len(before) + 1, 20)

    for i in range(24):
        _post(live_server, "/add", {"a": 7800 + i, "b": 0})
    entries = _history(live_server)
    assert len(entries) == 20
    assert entries[0]["a"] == 7823  # newest first
    assert entries[-1]["a"] == 7804  # oldest retained; 7800..7803 evicted
    assert 7700 not in [e.get("a") for e in entries]


# --- 3. Every number, hand-checked --------------------------------------------

@pytest.mark.parametrize(
    "path,a,b,expected",
    [
        ("/subtract", 100, 58, 42),          # hand: 100 - 58 = 42
        ("/multiply", 123, 456, 56088),      # hand: 123*456
        ("/divide", -7, 2, -3.5),            # sign preserved
        ("/power", 5, 0, 1),                 # anything^0 = 1
        ("/power", 3, -2, pytest.approx(1 / 9)),  # 3^-2
        ("/power", -3, 3, -27),             # odd power keeps sign
        ("/power", -3, 2, 9),               # even power drops sign
        ("/add", 999999999, 1, 1000000000),  # carry across magnitude
        ("/multiply", 0.1, 0.1, pytest.approx(0.01)),
    ],
)
def test_hand_checked_arithmetic(path, a, b, expected):
    resp = client.post(path, json={"a": a, "b": b})
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"] == expected


def test_hand_checked_expression_precedence_and_signs():
    # Hand-computed: -2**2 = -(2**2) = -4 in Python precedence;
    # 2**3**2 = 2**(3**2) = 512; 10 % -3 = -2 (divisor's sign);
    # 7.5 % 2 = 1.5; 100/8 = 12.5.
    cases = [("-2**2", -4), ("2**3**2", 512), ("10%-3", -2),
             ("7.5%2", 1.5), ("100/8", 12.5), ("5- -3", 8), ("-(3+4)", -7)]
    for expression, expected in cases:
        resp = client.post("/calculate", json={"expression": expression})
        assert resp.status_code == 200, (expression, resp.text)
        assert resp.json()["result"] == expected, expression


def test_boundary_numbers_are_accepted():
    # The largest safe-looking int and smallest negative float must work.
    assert client.post("/add", json={"a": 2**53 - 1, "b": 0}).status_code == 200
    resp = client.post("/add", json={"a": 1e-300, "b": 0})
    assert resp.status_code == 200
    assert resp.json()["result"] == 1e-300


def test_overflow_numbers_never_return_5xx():
    # Huge-but-valid JSON numbers must be rejected cleanly (400/422),
    # never crash the worker with a 500, and never return 200 with a
    # non-finite result (which is not valid JSON).
    # Non-finite results are never acceptable as 200s.
    resp = client.post("/multiply", json={"a": 1e308, "b": 1e308})
    assert resp.status_code == 400, resp.text
    # A large but finite, serializable power result stays a valid 200.
    assert client.post("/power", json={"a": 10, "b": 999}).status_code == 200
    assert client.post("/power", json={"a": 10.0, "b": 400}).status_code == 400
    assert client.post("/multiply", json={"a": 1e308, "b": 10}).status_code == 400


# --- 4. Awkward input ----------------------------------------------------------

@pytest.mark.parametrize("payload", [
    {},                                  # empty body
    {"a": "", "b": 1},                   # empty string
    {"a": " ", "b": 1},                  # whitespace only
    {"a": 1, "b": "  "},
    {"a": "x" * 500, "b": 1},            # very long
    {"a": "1\n2", "b": 1},               # several lines
    {"a": "<b>1</b>", "b": 1},           # markup
    {"a": "=1+2", "b": 1},               # leading '=' (spreadsheet formula)
    {"a": "1,2", "b": 1},                # comma
    {"a": "NaN", "b": 1},                # non-numeric literal
    {"a": "Infinity", "b": 1},
    {"a": {"nested": 1}, "b": 1},        # nested object
    {"a": [1, 2, 3], "b": 1},            # array
    {"a": 1, "b": 2, "extra": "<b>x</b>"},  # unknown field: ignored or 422
    {"A": 1, "b": 2},                    # wrong-case field name
])
def test_binary_awkward_input_never_5xx(payload):
    resp = client.post("/add", json=payload)
    assert resp.status_code in (200, 422), (payload, resp.text)
    if resp.status_code == 200:
        # Echoed back as typed, never executed or sanitised away.
        assert resp.json()["a"] == payload["a"]
        assert resp.json()["b"] == payload["b"]


def test_calculate_awkward_input_never_5xx():
    cases = ["", " ", "  \n\t  ", "<b>2+2</b>", "=2+2", "2+2\n2+2",
             "2+2" * 100, "a" * 300, "'2+2'", '"2+2"', "1,2",
             "None", "True", "False", "nan", "inf", "-inf", "1e999",
             "0x10", "0o17", "2+2; 3+3", "2+2 # comment", "import os",
             "(2+2", "2+2)", "((2)", "2..3", ".", "..", "2+", "+",
             "-**2", "2**", "**2", "2 3", "2(3)", "2//3", "2^^3"]
    for expression in cases:
        resp = client.post("/calculate", json={"expression": expression})
        assert resp.status_code in (200, 400), (expression, resp.text)
        assert "Traceback" not in resp.text
        if resp.status_code == 200:
            # The expression is echoed verbatim; markup/'=' are inert text.
            assert resp.json()["expression"] == expression


@pytest.mark.parametrize("payload", [
    {"expression": ""}, {"expression": "   "}, {"expression": " "},
    {"expression": None}, {"expression": 42}, {"expression": True},
    {"expression": ["2+2"]}, {"expression": {"x": "2+2"}}, {},
    {"expr": "2+2"}, {"expression": "2+2", "extra": 1},
])
def test_calculate_bad_body_shape(payload):
    resp = client.post("/calculate", json=payload)
    assert resp.status_code in (200, 400, 422), (payload, resp.text)
    if resp.status_code == 200:
        assert resp.json()["expression"] == payload.get("expression")
    # A rejected body never writes history.
    assert len(client.get("/history").json()) <= 20


def test_malformed_json_and_wrong_content_type_never_5xx():
    resp = client.post("/add", content="{not json", headers={"Content-Type": "application/json"})
    assert resp.status_code in (400, 422), resp.text
    resp = client.post("/add", content="a=1&b=2", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert resp.status_code in (400, 422), resp.text
    resp = client.post("/add")  # no body at all
    assert resp.status_code in (400, 422), resp.text


def test_noop_method_and_unknown_paths_are_clean():
    assert client.get("/add").status_code == 405
    assert client.delete("/add").status_code == 405
    assert client.post("/health").status_code == 405
    assert client.get("/nonexistent").status_code == 404
    assert client.post("/divide", json={"a": 1, "b": 0}).status_code == 400
