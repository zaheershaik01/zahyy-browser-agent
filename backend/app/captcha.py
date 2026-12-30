"""CAPTCHA solving for two common kinds: arithmetic ("7 + 5 = ?") and short alphanumeric text.

Arithmetic is always computed locally with exact fractions; the LLM never does the math.
Image challenges are read several times (RapidOCR on differently prepared images plus a
vision LLM) and the readings vote, so one bad reading does not decide the answer.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction

from PIL import Image, ImageFilter, ImageOps

from . import ocr
from .llm import image_part, llm

WORD_OPERATORS = [
    (r"\bmultiplied\s+by\b", "*"),
    (r"\bdivided\s+by\b", "/"),
    (r"\btimes\b", "*"),
    (r"\bplus\b", "+"),
    (r"\badd(?:ed)?\s+to\b", "+"),
    (r"\bminus\b", "-"),
    (r"\bless\b", "-"),
    (r"\bover\b", "/"),
]
NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}
EXPRESSION_RE = re.compile(r"[\d(][\d\s.+\-*/()]*[+\-*/][\d\s.+\-*/()]*[\d)]")
TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|\.\d+|[()+*/-]")


class CaptchaError(ValueError):
    pass


# The default PP-OCR model is Chinese+English; on CAPTCHAs it sometimes reads operators
# as look-alike CJK characters.
LOOKALIKES = str.maketrans({"十": "+", "一": "-", "二": "=", "口": "0", "〇": "0"})


def normalize_math(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(LOOKALIKES).lower()
    text = text.replace("−", "-").replace("–", "-").replace("—", "-")
    text = text.replace("×", "*").replace("÷", "/").replace("✕", "*")
    for pattern, symbol in WORD_OPERATORS:
        text = re.sub(pattern, f" {symbol} ", text)
    for word, number in NUMBER_WORDS.items():
        text = re.sub(rf"\b{word}\b", str(number), text)
    # "3 x 4" / "3X4" means multiplication when x sits between numbers.
    text = re.sub(r"(?<=[\d)])\s*x\s*(?=[\d(])", "*", text)
    return text


def find_expression(text: str) -> str | None:
    """Pull the arithmetic expression out of text like 'Solve: 12 + 7 = ?'."""
    normalized = normalize_math(text)
    candidates = [m.group(0).strip() for m in EXPRESSION_RE.finditer(normalized)]
    return max(candidates, key=len) if candidates else None


def evaluate(expression: str) -> Fraction:
    """Exact recursive-descent evaluation of + - * / and parentheses. No eval()."""
    source = re.sub(r"\s+", "", expression).rstrip("=?")
    if not source or len(source) > 256:
        raise CaptchaError("Expression is empty or too long.")
    tokens = TOKEN_RE.findall(source)
    if "".join(tokens) != source:
        raise CaptchaError("Unsupported characters in arithmetic expression.")
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str | None:
        nonlocal pos
        token = peek()
        pos += 1
        return token

    def atom() -> Fraction:
        token = take()
        if token in ("+", "-"):
            value = atom()
            return -value if token == "-" else value
        if token == "(":
            value = expr()
            if take() != ")":
                raise CaptchaError("Missing closing parenthesis.")
            return value
        if token is None or not re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", token):
            raise CaptchaError("Expected a number.")
        return Fraction(token)

    def term() -> Fraction:
        value = atom()
        while peek() in ("*", "/"):
            op, rhs = take(), atom()
            if op == "/" and rhs == 0:
                raise CaptchaError("Division by zero.")
            value = value * rhs if op == "*" else value / rhs
        return value

    def expr() -> Fraction:
        value = term()
        while peek() in ("+", "-"):
            op, rhs = take(), term()
            value = value + rhs if op == "+" else value - rhs
        return value

    result = expr()
    if pos != len(tokens):
        raise CaptchaError("Unexpected token in expression.")
    return result


def format_number(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def solve_arithmetic_text(text: str) -> tuple[str, str]:
    """Return (expression, answer) for text containing a math challenge."""
    expression = find_expression(text)
    if not expression:
        raise CaptchaError("No arithmetic expression found.")
    return expression, format_number(evaluate(expression))


def clean_alphanumeric(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw)
    return re.sub(r"[^A-Za-z0-9]", "", text)


@dataclass
class CaptchaResult:
    kind: str
    answer: str
    confident: bool
    expression: str | None = None
    readings: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "answer": self.answer,
            "confident": self.confident,
            "expression": self.expression,
            "readings": self.readings,
        }


def _variants(image_bytes: bytes) -> list[tuple[str, bytes]]:
    """Prepare the challenge image a few ways; noisy CAPTCHAs read better after cleanup."""
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    if image.width * image.height > 4_000_000:
        raise CaptchaError("CAPTCHA image is too large.")
    scale = max(1, min(4, round(240 / max(1, image.height))))
    big = image.resize((image.width * scale, image.height * scale), Image.LANCZOS)
    gray = ImageOps.autocontrast(ImageOps.grayscale(big)).filter(ImageFilter.MedianFilter(3))
    binary = gray.point(lambda p: 255 if p > 140 else 0)

    def png(img: Image.Image) -> bytes:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    # Padding helps the text detector when characters touch the image edge.
    padded = ImageOps.expand(big, border=20, fill="white")
    return [("original", image_bytes), ("enlarged", png(padded)), ("cleaned", png(binary))]


async def _vision_reading(image_bytes: bytes, kind: str) -> str:
    instruction = (
        "This image is an arithmetic CAPTCHA. Transcribe ONLY the math expression exactly as shown "
        "(digits and operators), do not solve it."
        if kind == "arithmetic"
        else "This image is a text CAPTCHA. Transcribe ONLY the characters exactly as shown, preserving "
        "upper/lower case, with no spaces or explanation."
    )
    result = await llm.chat(
        [{"role": "user", "content": [{"type": "text", "text": instruction}, image_part(image_bytes)]}],
        vision=True,
        temperature=0,
        max_tokens=50,
    )
    return result.text.strip().strip("`").splitlines()[0] if result.text.strip() else ""


async def solve_image(image_bytes: bytes, kind: str = "auto", expected_length: int | None = None) -> CaptchaResult:
    """Read an image CAPTCHA several ways and return the majority answer."""
    readings: list[dict] = []
    for name, data in _variants(image_bytes):
        try:
            readings.append({"source": f"RapidOCR ({name})", "raw": await ocr.recognize_line(data)})
        except Exception as exc:  # noqa: BLE001
            readings.append({"source": f"RapidOCR ({name})", "raw": "", "error": str(exc)})
    try:
        # One detection-based pass too, for challenges that are not a single clean line.
        lines = sorted(await ocr.ocr_image(image_bytes), key=lambda l: l.left)
        readings.append({"source": "RapidOCR (detect)", "raw": " ".join(l.text for l in lines)})
    except Exception as exc:  # noqa: BLE001
        readings.append({"source": "RapidOCR (detect)", "raw": "", "error": str(exc)})

    if kind == "auto":
        kind = "arithmetic" if any(find_expression(r["raw"]) for r in readings if r["raw"]) else "alphanumeric"

    try:
        readings.append({"source": "Vision LLM", "raw": await _vision_reading(image_bytes, kind)})
    except Exception as exc:  # noqa: BLE001
        readings.append({"source": "Vision LLM", "raw": "", "error": str(exc)})

    answers: list[str] = []
    expressions: dict[str, str] = {}
    for reading in readings:
        raw = reading.get("raw") or ""
        try:
            if kind == "arithmetic":
                expression, answer = solve_arithmetic_text(raw)
                expressions[answer] = expression
            else:
                answer = clean_alphanumeric(raw)
                if not answer or (expected_length and len(answer) != expected_length):
                    raise CaptchaError("Unexpected length.")
            reading["answer"] = answer
            answers.append(answer)
        except CaptchaError as exc:
            reading["error"] = reading.get("error") or str(exc)

    if not answers:
        raise CaptchaError("Could not read the CAPTCHA from any OCR pass.")

    votes = Counter(answers)
    best, count = votes.most_common(1)[0]
    vision_answer = next((r.get("answer") for r in readings if r["source"] == "Vision LLM" and r.get("answer")), None)
    if count == 1 and vision_answer:
        best = vision_answer  # No agreement: trust the vision model, but flag it.
    return CaptchaResult(
        kind=kind,
        answer=best,
        confident=count >= 2,
        expression=expressions.get(best),
        readings=readings,
    )
