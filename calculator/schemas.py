"""Request/response models for the calculator API.

Numbers arrive as JSON numbers or strings and are validated into
``Decimal`` so the results stay exact. The operation is normalised
(lower-cased, stripped) before validation.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BaseModel, Field, field_serializer, field_validator

from calculator.operations import normalize_operation

__all__ = ["CalculationRequest", "CalculationResponse", "normalize_operation"]


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):  # bool is an int subclass; reject it explicitly
        raise ValueError("boolean is not a valid number")
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"not a valid number: {value!r}") from exc
    raise ValueError(f"not a valid number: {value!r}")


class CalculationRequest(BaseModel):
    """Body of ``POST /calculate``."""

    a: Annotated[Decimal, Field(description="First operand")]
    b: Annotated[Decimal, Field(description="Second operand")]
    operation: Annotated[str, Field(description="add, subtract, multiply, divide, power, modulo")]

    _validate_a = field_validator("a", mode="before")(classmethod(lambda cls, v: _to_decimal(v)))
    _validate_b = field_validator("b", mode="before")(classmethod(lambda cls, v: _to_decimal(v)))

    @field_validator("operation", mode="before")
    @classmethod
    def _normalize_operation(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("operation must be a string")
        return normalize_operation(value)


class CalculationResponse(BaseModel):
    """Body returned by ``GET /calculate`` and ``POST /calculate``."""

    a: Decimal
    b: Decimal
    operation: str
    result: Decimal

    @field_serializer("a", "b", "result", when_used="json")
    @classmethod
    def _serialize_number(cls, value: Decimal) -> int | float:
        # Emit real JSON numbers, not strings: integer-looking values as
        # ints (2, not 2.0), everything else as floats.
        return int(value) if value == value.to_integral_value() else float(value)
