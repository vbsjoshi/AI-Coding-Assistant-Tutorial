# Calculator API

A simple calculator web service built with Python and [FastAPI](https://fastapi.tiangolo.com/).

Two apps live in this repo:

- `app/` — the main API: `GET /health`, `POST /add`, `/subtract`, `/multiply`,
  `/divide`, `/power` (JSON body `{a, b}`), `POST /calculate` (safe AST
  expression evaluator, no `eval`), and `GET /history` (last 20 calculations,
  in memory). This is the app the `Dockerfile` and `docker-compose.yml` run.
- `calculator/` — an earlier, simpler version (`GET`/`POST /calculate` with
  query/body parameters and `Decimal` arithmetic). Kept for reference.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/docs for the interactive Swagger UI.

### Docker

```powershell
docker compose up --build
# or: docker build -t calculator-api . ; docker run -p 8000:8000 calculator-api
```

The image uses `python:3.12-slim`, installs `requirements.txt` before
copying `app/` (layer caching), and runs as the non-root `appuser`.

## Usage (`app/`)

### Arithmetic endpoints

```powershell
curl -X POST http://127.0.0.1:8000/add `
  -H "Content-Type: application/json" -d '{"a": 2, "b": 3}'
# {"a":2,"b":3,"operation":"add","result":5}
```

Same shape for `/subtract`, `/multiply`, `/divide`, `/power`.
Operands must be JSON numbers (booleans and numeric strings are rejected
with `422`). Division by zero returns `400`.

### Expression endpoint

```powershell
curl -X POST http://127.0.0.1:8000/calculate `
  -H "Content-Type: application/json" -d '{"expression": "2+3*4"}'
# {"expression":"2+3*4","result":14}
```

Supports `+ - * / ** %`, unary `+`/`-`, and parentheses. The expression is
parsed with a strict AST whitelist in `app/parser.py` — no `eval`. Unsafe,
malformed, or uncomputable expressions return `400`.

### History

```powershell
curl http://127.0.0.1:8000/history
```

Returns the last 20 successful calculations (most recent first), kept in
memory only — a restart clears it. Failed requests are not recorded.

## Legacy `calculator/` app

```powershell
.\.venv\Scripts\python.exe -m uvicorn calculator.main:app --reload
```

`GET /calculate?a=2&b=3&operation=add` and `POST /calculate` with
`{a, b, operation}`. Operands may be JSON numbers or numeric strings.
Arithmetic uses `Decimal`, so `0.1 + 0.2` is exactly `0.3`. Division or
modulo by zero returns `400`; invalid parameters return `422`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
