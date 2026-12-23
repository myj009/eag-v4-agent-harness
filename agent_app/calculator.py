import ast
import operator
from decimal import Decimal, DecimalException, localcontext

from pydantic import Field

from .tools import Tool, ToolArguments, ToolError


class CalculatorArguments(ToolArguments):
    expression: str = Field(min_length=1, max_length=120, description="Arithmetic, e.g. 2 * (4.5 + 3).")


_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _evaluate(node: ast.AST, expression: str) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return Decimal(ast.get_source_segment(expression, node))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.left, expression), _evaluate(node.right, expression))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_evaluate(node.operand, expression))
    raise ToolError("invalid_expression", "Use numbers, parentheses, addition, subtraction, multiplication, or division.")


def calculate(expression: str) -> dict:
    expression = expression.strip()
    if len(expression) > 120:
        raise ToolError("invalid_expression", "Keep the expression to 120 characters.")
    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 80:
            raise ToolError("invalid_expression", "The expression has too many operations.")
        with localcontext() as context:
            context.Emax = 100
            context.Emin = -100
            result = _evaluate(tree.body, expression)
        if not result.is_finite() or (result and not -100 <= result.adjusted() <= 100):
            raise ToolError("invalid_expression", "The result is outside the calculator range.")
    except (SyntaxError, DecimalException, ValueError) as exc:
        if isinstance(exc, ToolError):
            raise
        raise ToolError("invalid_expression", "Check the arithmetic expression and avoid dividing by zero.") from None
    return {"value": int(result) if result == result.to_integral_value() else float(result)}


CALCULATOR = Tool(
    name="calculate",
    description="Evaluate basic arithmetic exactly before reporting a numeric total.",
    arguments=CalculatorArguments,
    handler=calculate,
)
