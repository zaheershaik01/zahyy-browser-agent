"""A built-in practice form with real arithmetic and alphanumeric CAPTCHAs.

It gives the agent a safe, permitted target for demonstrating form filling and CAPTCHA
solving (on your own site), and it validates the submission so success is verifiable.
"""

from __future__ import annotations

import io
import random
import secrets
import time
from html import escape

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from PIL import Image, ImageDraw, ImageFilter, ImageFont

router = APIRouter(prefix="/demo", include_in_schema=False)

# No 0/O/1/l/I, and no letters whose upper and lower case look alike (c, o, p, s, u, v, w, x, z).
ALPHABET = "ABDEFGHJKLMNQRTYabdefghkmnqrty2346789"
_challenges: dict[str, dict] = {}


def _new_challenge() -> str:
    token = secrets.token_urlsafe(12)
    a, b = random.randint(2, 19), random.randint(2, 9)
    op = random.choice(["+", "-", "x"])
    answer = a + b if op == "+" else a - b if op == "-" else a * b
    _challenges[token] = {
        "math": f"{a} {op} {b} = ?",
        "math_answer": str(answer),
        "text": "".join(random.choice(ALPHABET) for _ in range(6)),
        "created": time.time(),
    }
    # Forget challenges older than 30 minutes.
    for key in [k for k, v in _challenges.items() if time.time() - v["created"] > 1800]:
        _challenges.pop(key, None)
    return token


def _render(text: str, wobble: bool) -> bytes:
    font = ImageFont.load_default(size=34)
    width = 34 + 26 * len(text)
    image = Image.new("RGB", (width, 64), (243, 244, 248))
    draw = ImageDraw.Draw(image)
    for _ in range(6):
        draw.line(
            [(random.randint(0, width), random.randint(0, 64)), (random.randint(0, width), random.randint(0, 64))],
            fill=(random.randint(150, 210),) * 3,
            width=1,
        )
    x = 16
    for char in text:
        y = 12 + (random.randint(-5, 5) if wobble else 0)
        draw.text((x, y), char, font=font, fill=(random.randint(20, 70), random.randint(20, 70), random.randint(60, 120)))
        x += 26 if char != " " else 12
    for _ in range(140):
        draw.point((random.randint(0, width - 1), random.randint(0, 63)), fill=(random.randint(120, 200),) * 3)
    buf = io.BytesIO()
    image.filter(ImageFilter.SMOOTH).save(buf, format="PNG")
    return buf.getvalue()


@router.get("/captcha/{token}/{kind}.png")
async def captcha_image(token: str, kind: str) -> Response:
    challenge = _challenges.get(token)
    if not challenge or kind not in ("math", "text"):
        return Response(status_code=404)
    return Response(_render(challenge[kind], wobble=kind == "text"), media_type="image/png", headers={"Cache-Control": "no-store"})


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Practice Registration Form</title>
<style>
body{{font-family:system-ui,Segoe UI,sans-serif;background:#f4f5f9;color:#1d2433;margin:0;padding:32px 16px}}
main{{max-width:640px;margin:auto;background:#fff;border-radius:14px;padding:28px 32px;box-shadow:0 8px 30px #0001}}
h1{{margin:0 0 4px;font-size:24px}} p.sub{{color:#5b6477;margin:0 0 22px}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} label{{display:block;font-size:14px;font-weight:600;margin:14px 0 6px}}
input[type=text],input[type=email],input[type=tel],input[type=date],select,textarea{{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid #cfd5e2;border-radius:8px;font:inherit}}
.inline label{{display:inline-flex;gap:6px;font-weight:400;margin-right:16px}} fieldset{{border:1px dashed #cfd5e2;border-radius:10px;margin-top:20px;padding:6px 16px 16px}}
.cap{{display:flex;align-items:center;gap:12px}} .cap img{{border-radius:6px;border:1px solid #d9deea}}
button{{margin-top:22px;background:#4f46e5;color:#fff;border:0;border-radius:8px;padding:12px 22px;font-size:15px;font-weight:600;cursor:pointer}}
.msg{{padding:14px 16px;border-radius:10px;margin-bottom:18px}} .ok{{background:#e8f8ee;color:#166534}} .bad{{background:#fdecec;color:#991b1b}}
@media (max-width:560px){{.row{{grid-template-columns:1fr}}}}
</style></head><body><main>
{message}
<h1>Practice Registration Form</h1>
<p class="sub">A demo form for testing browser agents. Nothing is stored.</p>
<form method="post" action="/demo/form">
<input type="hidden" name="token" value="{token}">
<div class="row"><div><label for="first">First name *</label><input id="first" name="first_name" type="text" required></div>
<div><label for="last">Last name *</label><input id="last" name="last_name" type="text" required></div></div>
<div class="row"><div><label for="email">Email *</label><input id="email" name="email" type="email" required></div>
<div><label for="phone">Mobile number</label><input id="phone" name="phone" type="tel" placeholder="10-digit mobile"></div></div>
<div class="row"><div><label for="dob">Date of birth</label><input id="dob" name="dob" type="date"></div>
<div><label for="state">State</label><select id="state" name="state"><option value="">Select state</option>
<option>Andhra Pradesh</option><option>Delhi</option><option>Karnataka</option><option>Kerala</option><option>Maharashtra</option>
<option>Tamil Nadu</option><option>Telangana</option><option>Uttar Pradesh</option><option>West Bengal</option></select></div></div>
<label>Gender</label><div class="inline"><label><input type="radio" name="gender" value="female">Female</label>
<label><input type="radio" name="gender" value="male">Male</label><label><input type="radio" name="gender" value="other">Other</label></div>
<label>Interests</label><div class="inline"><label><input type="checkbox" name="interests" value="ai">AI &amp; ML</label>
<label><input type="checkbox" name="interests" value="web">Web development</label><label><input type="checkbox" name="interests" value="cloud">Cloud</label>
<label><input type="checkbox" name="interests" value="security">Security</label></div>
<label for="address">Address</label><textarea id="address" name="address" rows="2"></textarea>
<fieldset><legend>Verification</legend>
<label for="math">Solve the math problem</label><div class="cap"><img id="math-captcha" src="/demo/captcha/{token}/math.png" alt="math captcha">
<input id="math" name="math_answer" type="text" style="max-width:140px" required></div>
<label for="code">Type the characters shown</label><div class="cap"><img id="text-captcha" src="/demo/captcha/{token}/text.png" alt="text captcha">
<input id="code" name="text_answer" type="text" style="max-width:180px" required></div></fieldset>
<label class="inline"><label><input type="checkbox" name="terms" value="yes" required>I agree to the terms</label></label>
<button type="submit">Submit registration</button>
</form></main></body></html>"""


@router.get("/form", response_class=HTMLResponse)
async def form_page() -> str:
    return PAGE.format(token=_new_challenge(), message="")


@router.post("/form", response_class=HTMLResponse)
async def form_submit(request: Request, token: str = Form(""), math_answer: str = Form(""), text_answer: str = Form("")) -> str:
    form = await request.form()
    challenge = _challenges.pop(token, None)
    problems = []
    if not challenge:
        problems.append("The CAPTCHA expired. Please try again.")
    else:
        if math_answer.strip() != challenge["math_answer"]:
            problems.append(f"Math CAPTCHA was wrong (expected {challenge['math_answer']}).")
        if text_answer.strip() != challenge["text"]:
            problems.append(f"Text CAPTCHA was wrong (expected {escape(challenge['text'])}).")
    if problems:
        message = f'<div class="msg bad"><b>Submission rejected.</b><br>{"<br>".join(problems)}</div>'
    else:
        values = "".join(
            f"<li><b>{escape(k)}</b>: {escape(', '.join(form.getlist(k)))}</li>"
            for k in dict.fromkeys(form.keys())
            if k not in ("token", "math_answer", "text_answer")
        )
        message = f'<div class="msg ok"><b>✓ Registration submitted successfully.</b> Both CAPTCHAs were correct.<ul>{values}</ul></div>'
    return PAGE.format(token=_new_challenge(), message=message)
