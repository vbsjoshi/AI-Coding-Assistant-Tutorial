"""Pydantic request/response models.

Strict numeric validation: operands must be JSON numbers only.
Booleans, strings, and nulls are rejected (Pydantic returns 422).
"""

from __future__ import annotations

from typing import Any

import math

from pydantic import BaseModel, ConfigDict, StrictFloat, StrictInt, field_validator, model_validator

from app.operations import Number

# A JSON number only: StrictInt/StrictFloat union, no coercion from str/bool.
StrictNumber = StrictInt | StrictFloat


def _require_finite(value: object) -> object:
    """Reject inf/nan inputs (e.g. raw ``1e999`` / ``NaN`` / ``Infinity``).

    Pydantic parses those into non-finite floats by default; a calculator
    input must be a finite number.
    """
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("value must be a finite number")
    return value


class BinaryOperationRequest(BaseModel):
    """Body of POST /add, /subtract, /multiply, /divide, /power."""

    model_config = ConfigDict(strict=True)

    a: StrictNumber
    b: StrictNumber

    @model_validator(mode="after")
    def _finite(self) -> "BinaryOperationRequest":
        # Run after the fields are coerced to float/int so inf/nan are
        # checked on the parsed value (before-mode sees raw JSON tokens
        # whose repr can itself overflow the JSON error serializer).
        for name in ("a", "b"):
            _require_finite(getattr(self, name))
        return self


class CalculateRequest(BaseModel):
    """Body of POST /calculate."""

    model_config = ConfigDict(strict=True)

    expression: str


class BinaryOperationResponse(BaseModel):
    a: Number
    b: Number
    operation: str
    result: Number


class CalculateResponse(BaseModel):
    expression: str
    result: Number


class HealthResponse(BaseModel):
    status: str


class HistoryEntry(BaseModel):
    """One history record; binary ops carry a/b, /calculate carries the expression."""

    timestamp: str
    operation: str
    a: Number | None = None
    b: Number | None = None
    expression: str | None = None
    result: Number

    model_config = ConfigDict(strict=True)


def history_entry_payload(entry: dict[str, Any]) -> HistoryEntry:
    """Validate a stored history dict into the public response shape."""
    return HistoryEntry(**entry)
