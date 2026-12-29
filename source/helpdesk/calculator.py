"""A small, safe calculator the model uses instead of doing maths itself."""

import ast
import operator
from datetime import date

MAX_LENGTH = 1000
BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class CalculationError(ValueError):
    pass


def _average(values: list[float]) -> float:
    return sum(values) / len(values)


def _count_if(values: list[float], symbol: str, limit: float) -> int:
    tests = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq}
    if symbol not in tests:
        raise CalculationError(f"Unknown comparison '{symbol}'")
    return sum(1 for v in values if tests[symbol](v, limit))


def _days_between(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


FUNCTIONS = {
    "sum": sum,
    "average": _average,
    "min": min,
    "max": max,
    "count": len,
    "count_if": _count_if,
    "abs": abs,
    "round": round,
    "days_between": _days_between,
}


def _evaluate(node: ast.AST):
    match node:
        case ast.Expression(body=body):
            return _evaluate(body)
        case ast.Constant(value=value) if type(value) in (int, float, str):
            return value
        case ast.List(elts=items):
            return [_evaluate(item) for item in items]
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            return -_evaluate(operand)
        case ast.BinOp(left=left, op=op, right=right) if type(op) in BINARY:
            a, b = _evaluate(left), _evaluate(right)
            if not all(isinstance(x, (int, float)) for x in (a, b)):
                raise CalculationError("Arithmetic needs numbers")
            return BINARY[type(op)](a, b)
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in FUNCTIONS:
            return FUNCTIONS[name](*[_evaluate(a) for a in args])
    raise CalculationError(f"Not allowed in a calculation: {ast.unparse(node)}")


def calculate(expression: str) -> float:
    """Evaluate arithmetic, or raise CalculationError with a message the model can act on."""
    if len(expression) > MAX_LENGTH:
        raise CalculationError("The expression is too long")
    try:
        result = _evaluate(ast.parse(expression.strip(), mode="eval"))
    except CalculationError:
        raise
    except ZeroDivisionError as e:
        raise CalculationError("Division by zero") from e
    except (SyntaxError, TypeError, ValueError, OverflowError, RecursionError) as e:
        raise CalculationError(f"Invalid expression: {e}") from e
    if not isinstance(result, (int, float)):
        raise CalculationError("The result must be a single number")
    return round(result, 6)
