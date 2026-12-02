"""A very small expression language for recipe quantities. No attribute access, no builtins."""

import ast
import math
import operator
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

_BINARY: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "min": min,
    "max": max,
    "ceil": lambda v: Decimal(math.ceil(v)),
}


class FormulaError(Exception):
    pass


def evaluate(text: str, names: Mapping[str, Any]) -> Any:
    """Numbers are Decimal throughout; booleans pass through for ``when`` conditions."""

    def walk(node: ast.AST) -> Any:
        match node:
            case ast.Constant(value=bool() as value):
                return value
            case ast.Constant(value=int() | float() as value):
                return Decimal(str(value))
            case ast.Name(id=name) if name in names:
                value = names[name]
                if isinstance(value, int | float) and not isinstance(value, bool):
                    return Decimal(str(value))
                return value
            case ast.BinOp(left=left, op=op, right=right) if type(op) in _BINARY:
                return _BINARY[type(op)](walk(left), walk(right))
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return not walk(operand)
            case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in _FUNCTIONS:
                return _FUNCTIONS[name](*[walk(a) for a in args])
            case _:
                raise FormulaError(f"not allowed in a formula: {ast.unparse(node)}")

    try:
        return walk(ast.parse(text, mode="eval").body)
    except (SyntaxError, TypeError, ArithmeticError) as error:
        raise FormulaError(f"{text}: {error}") from error
