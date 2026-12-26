"""FastAPI calculator.

Endpoints
---------
GET  /                     health / index
GET  /calculate?a=..&b=..&operation=..   query-parameter calculation
POST /calculate            JSON-body calculation
GET  /docs                 interactive API docs (Swagger UI)

Run it with::

    uvicorn calculator.main:app --reload

or from the project root::

    python -m calculator.main
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from calculator.operations import (
    DivisionByZeroError,
    ZeroToNegativePowerError,
    calculate,
)
from calculator.schemas import (
    CalculationRequest,
    CalculationResponse,
    normalize_operation,
)

app = FastAPI(
    title="Calculator API",
    description="Simple arithmetic over HTTP: GET query parameters or POST a JSON body.",
    version="0.1.0",
)


@app.exception_handler(DivisionByZeroError)
async def _division_by_zero_handler(_request: Request, exc: DivisionByZeroError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ZeroToNegativePowerError)
async def _zero_power_handler(_request: Request, exc: ZeroToNegativePowerError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def _validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Keep error bodies in the same shape as the domain errors ({"detail": ...})."""
    errors = [
        {"loc": ".".join(str(p) for p in err["loc"]), "msg": err["msg"], "type": err["type"]}
        for err in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/")
async def index() -> dict[str, object]:
    return {
        "name": "Calculator API",
        "docs": "/docs",
        "endpoints": ["GET /calculate", "POST /calculate"],
    }


def _run(operation: str, a: Decimal, b: Decimal) -> CalculationResponse:
    """Shared calculation path for both HTTP methods."""
    return CalculationResponse(
        a=a, b=b, operation=operation, result=calculate(operation, a, b)
    )


@app.get("/calculate", response_model=CalculationResponse)
async def calculate_get(
    a: Decimal = Query(..., description="First operand"),
    b: Decimal = Query(..., description="Second operand"),
    operation: str = Query(..., description="add, subtract, multiply, divide, power, modulo"),
) -> CalculationResponse:
    # An unknown operation is a client error, not a 500. Raise and let the
    # validation handler below turn it into a 422.
    try:
        op = normalize_operation(operation)
    except ValueError as exc:
        raise RequestValidationError(
            errors=[{"loc": ("query", "operation"), "msg": str(exc), "type": "value_error"}]
        ) from exc
    return _run(op, a, b)


@app.post("/calculate", response_model=CalculationResponse)
async def calculate_post(body: CalculationRequest) -> CalculationResponse:
    return _run(body.operation, body.a, body.b)


if __name__ == "__main__":  # pragma: no cover - manual entry point
    import uvicorn

    uvicorn.run("calculator.main:app", host="127.0.0.1", port=8000, reload=True)
