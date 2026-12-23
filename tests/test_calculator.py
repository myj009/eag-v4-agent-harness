import pytest

from agent_app.calculator import calculate
from agent_app.tools import ToolError


@pytest.mark.parametrize(("expression", "expected"), [
    ("  0.1 + 0.2  ", 0.3),
    ("2 * (4.5 + 3)", 15),
    ("-8 / +2", -4),
])
def test_calculator_returns_numbers(expression, expected):
    assert calculate(expression) == {"value": expected}


@pytest.mark.parametrize("expression", ["1 / 0", "2 ** 5", "sum([2, 3])", "'text'", "(" * 140])
def test_calculator_rejects_unsupported_expressions(expression):
    with pytest.raises(ToolError, match=".") as error:
        calculate(expression)
    assert error.value.code == "invalid_expression"
