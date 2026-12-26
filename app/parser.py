"""Safe arithmetic expression evaluator built on the ``ast`` module.

The expression is parsed with :func:`ast.parse` and then walked by hand.
Only a strict whitelist of nodes is accepted:

- integer / float constants (no booleans, strings, or other literals)
- binary operators ``+ - * / ** %``
- unary ``+`` / ``-``
- parentheses, which appear only as structure in the AST

Names, calls, attributes, subscripts, comprehensions, comparisons, and
everything else are rejected. ``eval``/``exec`` are never used, so code
such as ``__import__('os').system(...)`` cannot run.

Guards against abuse: a maximum expression length, a maximum AST depth,
and an exponent bound so ``9**9**9`` cannot exhaust memory.
"""

from __future__ import annotations

import ast
import math
from typing import Union

Number = Union[int, float]

MAX_EXPRESSION_LENGTH = 200
MAX_DEPTH = 32
MAX_EXPONENT = 1000
# Int results wider than this are refused: JSON encoding them would
# exceed Python's int<->str digit limit (4300) and raise mid-response.
# Nested powers such as (10**1000)**1000 bypass the exponent bound.
MAX_RESULT_DIGITS = 1000


class ExpressionError(ValueError):
    """Raised for any expression that is unsafe, malformed, or uncomputable."""


def evaluate(expression: str) -> Number:
    """Evaluate an arithmetic expression and return an int or float.

    Raises:
        ExpressionError: empty/oversized expression, syntax error,
            non-whitelisted AST node, division/modulo by zero, overflow,
            or a non-real result.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ExpressionError("expression must be a non-empty string")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(
            f"expression too long (max {MAX_EXPRESSION_LENGTH} characters)"
        )
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"invalid expression syntax: {exc.msg}") from exc
    return _evaluate_node(tree.body, depth=0)


def _evaluate_node(node: ast.AST, depth: int) -> Number:
    if depth > MAX_DEPTH:
        raise ExpressionError("expression nested too deeply")
    if isinstance(node, ast.Constant):
        return _constant(node)
    if isinstance(node, ast.BinOp):
        return _binop(node, depth)
    if isinstance(node, ast.UnaryOp):
        return _unary_op(node, depth)
    raise ExpressionError(f"disallowed element in expression: {type(node).__name__}")


def _constant(node: ast.Constant) -> Number:
    value = node.value
    # bool is an int subclass; reject it explicitly along with str/bytes/None.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExpressionError(f"only numeric constants are allowed, got {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        # e.g. 1e999 parses to inf; a non-finite constant is not usable.
        raise ExpressionError(f"non-finite constant: {value!r}")
    return value


def _check_serializable(result: Number, expression: str) -> Number:
    """Refuse results that cannot be encoded as JSON.

    Non-finite floats are invalid JSON, and ints wider than
    ``MAX_RESULT_DIGITS`` would trip Python's int<->str digit limit when
    the response is serialized. The digit count is estimated via
    ``bit_length`` to avoid ``len(str(result))`` on huge ints.
    """
    if isinstance(result, float) and not math.isfinite(result):
        raise ExpressionError(f"result is not finite: {expression}")
    if isinstance(result, int) and result.bit_length() // 4 + 1 > MAX_RESULT_DIGITS:
        # bit_length // 4 + 1 bounds the decimal digit count from above,
        # so a passing result is safely serializable.
        raise ExpressionError(f"result too large to serialize: {expression}")
    return result


def _binop(node: ast.BinOp, depth: int) -> Number:
    left = _evaluate_node(node.left, depth + 1)
    right = _evaluate_node(node.right, depth + 1)
    op = node.op
    try:
        if isinstance(op, ast.Add):
            return _check_serializable(left + right, "addition")
        if isinstance(op, ast.Sub):
            return _check_serializable(left - right, "subtraction")
        if isinstance(op, ast.Mult):
            return _check_serializable(left * right, "multiplication")
        if isinstance(op, ast.Div):
            if right == 0:
                raise ExpressionError("division by zero")
            return _check_serializable(left / right, "division")
        if isinstance(op, ast.Mod):
            if right == 0:
                raise ExpressionError("modulo by zero")
            return _check_serializable(left % right, "modulo")
    except OverflowError as exc:
        # Converting a huge int to float (e.g. 10**1000 / 1) raises
        # OverflowError; that is a client error, not a 500.
        raise ExpressionError(f"result too large: {exc}") from exc
    if isinstance(op, ast.Pow):
        return _pow(left, right)
    raise ExpressionError(f"disallowed operator: {type(op).__name__}")


def _unary_op(node: ast.UnaryOp, depth: int) -> Number:
    value = _evaluate_node(node.operand, depth + 1)
    if isinstance(node.op, ast.UAdd):
        return +value
    if isinstance(node.op, ast.USub):
        return -value
    raise ExpressionError(f"disallowed unary operator: {type(node.op).__name__}")


def _pow(base: Number, exponent: Number) -> Number:
    if abs(exponent) > MAX_EXPONENT:
        raise ExpressionError(f"exponent magnitude must be at most {MAX_EXPONENT}")
    if base == 0 and exponent < 0:
        raise ExpressionError("zero cannot be raised to a negative power")
    try:
        result = base**exponent
    except (OverflowError, ZeroDivisionError) as exc:
        raise ExpressionError(f"power result too large: {base} ** {exponent}") from exc
    if isinstance(result, complex):  # negative base, fractional exponent
        raise ExpressionError(f"power result is not a real number: {base} ** {exponent}")
    return _check_serializable(result, f"{base} ** {exponent}")
