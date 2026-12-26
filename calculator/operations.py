"""Pure calculator arithmetic, kept separate from the web layer so it can
be unit-tested without HTTP.

Supported operations: ``add``, ``subtract``, ``multiply``, ``divide``,
``power`` and ``modulo``.
"""

from __future__ import annotations

from decimal import Decimal

# Decimal is used (not float) so 0.1 + 0.2 is exactly 0.3.
ZERO = Decimal("0")

OPERATIONS = ("add", "subtract", "multiply", "divide", "power", "modulo")

# Canonical operation name -> accepted aliases (symbols and synonyms).
ALIASES = {
    "add": ("add", "+", "addition"),
    "subtract": ("subtract", "-", "subtraction", "minus"),
    "multiply": ("multiply", "*", "x", "multiplication", "times"),
    "divide": ("divide", "/", "division"),
    "power": ("power", "**", "^", "pow"),
    "modulo": ("modulo", "%", "mod"),
}

_OPERATION_LOOKUP = {alias: name for name, aliases in ALIASES.items() for alias in aliases}


def normalize_operation(value: str) -> str:
    """Return the canonical operation name for ``value`` or raise ValueError."""
    key = value.strip().lower()
    try:
        return _OPERATION_LOOKUP[key]
    except KeyError:
        raise ValueError(
            f"unknown operation: {value!r} (supported: {', '.join(OPERATIONS)})"
        ) from None


class DivisionByZeroError(ZeroDivisionError):
    """Raised when a division or modulo by zero is requested."""


class ZeroToNegativePowerError(ValueError):
    """Raised for ``0`` raised to a negative power (undefined)."""


def _to_decimal(value: Decimal | int | float | str) -> Decimal:
    """Coerce an int/float/str/Decimal to Decimal via str() so binary
    float artefacts never leak in (e.g. Decimal(0.1) != Decimal('0.1'))."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def calculate(operation: str, a: Decimal | int | float | str, b: Decimal | int | float | str) -> Decimal:
    """Perform ``operation`` on ``a`` and ``b`` and return a Decimal.

    Raises:
        ValueError: unknown operation, or ``0`` to a negative power.
        DivisionByZeroError: division or modulo by zero.
    """
    op = normalize_operation(operation)
    x, y = _to_decimal(a), _to_decimal(b)

    if op == "add":
        return x + y
    if op == "subtract":
        return x - y
    if op == "multiply":
        return x * y
    if op == "divide":
        if y == ZERO:
            raise DivisionByZeroError("division by zero")
        return x / y
    if op == "power":
        if x == ZERO and y < ZERO:
            raise ZeroToNegativePowerError("zero cannot be raised to a negative power")
        # Only integral exponents are supported: Decimal ** fractional
        # exponents goes through float and loses the exactness we want.
        if y != y.to_integral_value():
            raise ValueError("power exponent must be a whole number")
        return x ** int(y)
    if op == "modulo":
        if y == ZERO:
            raise DivisionByZeroError("modulo by zero")
        return x % y

    raise ValueError(f"unknown operation: {operation!r} (supported: {', '.join(OPERATIONS)})")
