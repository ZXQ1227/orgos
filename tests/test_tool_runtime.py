import pytest

from orgos_api.tool_runtime import _calculate


def test_calculator_supports_bounded_arithmetic() -> None:
    assert _calculate("(12 + 8) * 2") == 40
    assert _calculate("-5 + 2.5") == -2.5


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('id')",
        "open('/etc/passwd').read()",
        "[x for x in range(10)]",
        "2 ** 99",
    ],
)
def test_calculator_rejects_non_arithmetic_or_excessive_expressions(expression: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        _calculate(expression)


def test_calculator_rejects_division_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        _calculate("1 / 0")
