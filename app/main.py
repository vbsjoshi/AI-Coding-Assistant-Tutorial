"""FastAPI calculator API.

Endpoints
---------
GET  /health     liveness probe
POST /add        {a, b} -> sum
POST /subtract   {a, b} -> difference
POST /multiply   {a, b} -> product
POST /divide     {a, b} -> quotient (400 on divide by zero)
POST /power      {a, b} -> a ** b
POST /calculate  {expression} -> safe AST evaluation (no eval)
GET  /history    the last 20 successful calculations, most recent first

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import __version__
from app.history import history_store
from app.operations import (
    DivisionByZeroError,
    InvalidPowerError,
    Number,
    add,
    divide,
    multiply,
    power,
    subtract,
)
from app.parser import ExpressionError, evaluate
from app.schemas import (
    BinaryOperationRequest,
    BinaryOperationResponse,
    CalculateRequest,
    CalculateResponse,
    HealthResponse,
    history_entry_payload,
)

app = FastAPI(title="Calculator API", version=__version__)


@app.exception_handler(DivisionByZeroError)
async def _division_by_zero_handler(_request: Request, exc: DivisionByZeroError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(InvalidPowerError)
async def _invalid_power_handler(_request: Request, exc: InvalidPowerError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ExpressionError)
async def _expression_error_handler(_request: Request, exc: ExpressionError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def _validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """422s without echoing the offending input value.

    FastAPI's default error body embeds the raw input, which crashes
    (and leaks) when the input is a non-finite float such as ``1e999``
    or ``NaN``. Only loc/msg/type are returned here.
    """
    errors = [
        {"loc": ".".join(str(p) for p in err["loc"]), "msg": err["msg"], "type": err["type"]}
        for err in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


def _binary(operation: str, body: BinaryOperationRequest) -> BinaryOperationResponse:
    handlers: dict[str, callable] = {
        "add": add,
        "subtract": subtract,
        "multiply": multiply,
        "divide": divide,
        "power": power,
    }
    try:
        result: Number = handlers[operation](body.a, body.b)
    except (OverflowError, ValueError) as exc:
        # OverflowError: e.g. int**huge handled by the exponent bound, but
        # int results near Python's digit limit can still overflow here.
        # ValueError: non-finite results from any handler. Both are
        # client-correctable (400), never a 500.
        raise InvalidPowerError(str(exc)) from exc
    # Only successful calculations reach history.
    history_store.record(
        {"operation": operation, "a": body.a, "b": body.b, "result": result}
    )
    return BinaryOperationResponse(
        a=body.a, b=body.b, operation=operation, result=result
    )


@app.post("/add", response_model=BinaryOperationResponse)
async def add_endpoint(body: BinaryOperationRequest) -> BinaryOperationResponse:
    return _binary("add", body)


@app.post("/subtract", response_model=BinaryOperationResponse)
async def subtract_endpoint(body: BinaryOperationRequest) -> BinaryOperationResponse:
    return _binary("subtract", body)


@app.post("/multiply", response_model=BinaryOperationResponse)
async def multiply_endpoint(body: BinaryOperationRequest) -> BinaryOperationResponse:
    return _binary("multiply", body)


@app.post("/divide", response_model=BinaryOperationResponse)
async def divide_endpoint(body: BinaryOperationRequest) -> BinaryOperationResponse:
    return _binary("divide", body)


@app.post("/power", response_model=BinaryOperationResponse)
async def power_endpoint(body: BinaryOperationRequest) -> BinaryOperationResponse:
    return _binary("power", body)


@app.post("/calculate", response_model=CalculateResponse)
async def calculate_endpoint(body: CalculateRequest) -> CalculateResponse:
    result = evaluate(body.expression)  # ExpressionError -> 400 via handler
    history_store.record(
        {"operation": "calculate", "expression": body.expression, "result": result}
    )
    return CalculateResponse(expression=body.expression, result=result)


@app.get("/history")
async def history() -> list[dict]:
    return [history_entry_payload(entry).model_dump(exclude_none=True) for entry in history_store.all()]
