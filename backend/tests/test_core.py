from fractions import Fraction

import pytest

from app import captcha
from app.safety import looks_like_final_submit, url_problem


@pytest.mark.parametrize(
    "text, expression, answer",
    [
        ("12 + 7 = ?", "12 + 7", "19"),
        ("Solve: 9 × 3 =", "9 * 3", "27"),
        ("What is 15 minus 4?", "15 - 4", "11"),
        ("What is seven plus five", "7 + 5", "12"),
        ("(2+3)*4", "(2+3)*4", "20"),
        ("10 / 4 = ？", "10 / 4", "2.5"),
        ("6 x 7", "6*7", "42"),
    ],
)
def test_arithmetic_text(text, expression, answer):
    found, result = captcha.solve_arithmetic_text(text)
    assert found.replace(" ", "") == expression.replace(" ", "")
    assert result == answer


def test_evaluate_rejects_code():
    with pytest.raises(captcha.CaptchaError):
        captcha.evaluate("__import__('os')")
    with pytest.raises(captcha.CaptchaError):
        captcha.evaluate("1/0")
    assert captcha.evaluate("-3 + 2*(4-1)") == Fraction(3)


def test_alphanumeric_cleanup():
    assert captcha.clean_alphanumeric(" Eg X-F W8 ") == "EgXFW8"


@pytest.mark.parametrize(
    "url, blocked",
    [
        ("https://example.com", False),
        ("http://localhost:8000", True),
        ("http://127.0.0.1/admin", True),
        ("http://169.254.169.254/latest/meta-data", True),
        ("http://10.0.0.5", True),
        ("file:///etc/passwd", True),
        ("http://printer.local", True),
    ],
)
def test_url_guard(url, blocked):
    assert (url_problem(url) is not None) == blocked


def test_submit_detection():
    assert looks_like_final_submit({"tag": "button", "text": "Submit application"})
    assert looks_like_final_submit({"tag": "input", "type": "submit"})
    assert not looks_like_final_submit({"tag": "button", "text": "Next"})
    assert not looks_like_final_submit({"tag": "a", "text": "Sign up for news"})
