"""Pure binary arithmetic for the calculator API.

Results are plain ``int``/``float`` (no Decimal here, per the new app's
design): int inputs stay ints for ``+ - *`` and ``**`` with a
non-negative integer exponent, division always yields a float, and a
fractional exponent yields a float.
"""

from __future__ import annotations

import math
from typing import Union

Number = Union[int, float]

# Same bound as app/parser.py: keeps /power from hanging or producing
# results larger than Python's int<->str digit limit can serialize.
MAX_EXPONENT = 1000
# Int results wider than this are refused: JSON encoding them would
# exceed Python's int<->str digit limit (4300) and raise mid-response.
MAX_RESULT_DIGITS = 1000


class DivisionByZeroError(ZeroDivisionError):
    """Raised when a division or modulo by zero is requested."""


class InvalidPowerError(ValueError):
    """Raised for undefined or overflowing powers (e.g. 0 ** -1, 10.0 ** 400)."""


def _check_serializable(result: Number, operation: str, a: Number, b: Number) -> Number:
    """Refuse results that cannot be encoded as JSON.

    Non-finite floats are invalid JSON, and ints wider than
    ``MAX_RESULT_DIGITS`` would trip Python's int<->str digit limit when
    the response is serialized. Checking the digit count via
    ``bit_length`` avoids calling ``len(str(result))`` on huge ints.
    """
    if isinstance(result, float) and not math.isfinite(result):
        raise InvalidPowerError(f"{operation} result is not finite: {a} {operation} {b}")
    if isinstance(result, int) and result.bit_length() // 4 + 1 > MAX_RESULT_DIGITS:
        # bit_length // 4 + 1 bounds the decimal digit count from above
        # (digits <= floor(log10(2**bit_length)) + 1), so a result
        # passing this is safely serializable; one failing it is
        # rejected before reaching history or the wire.
        raise InvalidPowerError(
            f"{operation} result too large to serialize: {a} {operation} {b}"
        )
    return result


def add(a: Number, b: Number) -> Number:
    return _check_serializable(a + b, "+", a, b)


def subtract(a: Number, b: Number) -> Number:
    return _check_serializable(a - b, "-", a, b)


def multiply(a: Number, b: Number) -> Number:
    return _check_serializable(a * b, "*", a, b)


def divide(a: Number, b: Number) -> Number:
    if b == 0:
        raise DivisionByZeroError("division by zero")
    return _check_serializable(a / b, "/", a, b)


def power(a: Number, b: Number) -> Number:
    if abs(b) > MAX_EXPONENT:
        raise InvalidPowerError(f"exponent magnitude must be at most {MAX_EXPONENT}")
    if a == 0 and b < 0:
        raise InvalidPowerError("zero cannot be raised to a negative power")
    try:
        result = a**b
    except OverflowError as exc:  # float overflow, e.g. 10.0 ** 400
        raise InvalidPowerError(f"power result too large: {a} ** {b}") from exc
    if isinstance(result, complex):  # negative base, fractional exponent
        raise InvalidPowerError(f"power result is not a real number: {a} ** {b}")
    return _check_serializable(result, "**", a, b)
