"""Document reading: selectable PDF text via PyMuPDF, scanned pages and images via RapidOCR.

RapidOCR runs PaddleOCR's PP-OCR models on ONNX Runtime: free, open source (Apache-2.0),
CPU-only and small enough for free hosting tiers.
"""

from __future__ import annotations

import asyncio
import gc
import io
import logging
import threading
from dataclasses import dataclass

import numpy as np
import pymupdf
from PIL import Image, ImageOps

MIN_TEXT_CHARS = 40  # A PDF page with less selectable text than this is treated as scanned.
RENDER_DPI = 220
MAX_PAGES = 40
MAX_SIDE = 4000  # Phone photos are downscaled to this; OCR does not need more and it saves memory.
Image.MAX_IMAGE_PIXELS = 120_000_000

_engine = None
_engine_lock = threading.Lock()
_run_lock = threading.Lock()  # One OCR call at a time: keeps memory flat and the engine thread-safe.


def _get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            from rapidocr import RapidOCR

            _engine = RapidOCR()
            logging.getLogger("RapidOCR").setLevel(logging.WARNING)
        return _engine


def warm_up() -> None:
    """Load the OCR models once at startup so the first request is not slow."""
    _get_engine()


def release() -> None:
    """Free the OCR models (about 100 MB). Low-memory hosts call this after each document."""
    global _engine
    with _engine_lock, _run_lock:
        _engine = None
    gc.collect()


@dataclass
class Line:
    text: str
    score: float
    top: float
    left: float
    height: float


@dataclass
class Page:
    number: int
    method: str  # "text-layer" or "ocr"
    text: str
    confidence: float | None = None


def _load_image(image_bytes: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - corrupt, truncated or unsupported image
        raise ValueError("This image could not be opened. It may be damaged or in an unsupported format.") from exc
    if max(image.size) > MAX_SIDE:
        image.thumbnail((MAX_SIDE, MAX_SIDE))
    return image


def _ocr_sync(image_bytes: bytes) -> list[Line]:
    image = _load_image(image_bytes)
    engine = _get_engine()
    with _run_lock:
        result = engine(np.array(image))
    if result is None or result.txts is None:
        return []
    lines = []
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        lines.append(Line(text=text, score=float(score), top=min(ys), left=min(xs), height=max(ys) - min(ys)))
    return lines


async def ocr_image(image_bytes: bytes) -> list[Line]:
    return await asyncio.to_thread(_ocr_sync, image_bytes)


def _recognize_line_sync(image_bytes: bytes) -> str:
    # Recognition only (no text detection): reads a single-line strip such as a CAPTCHA
    # left to right in one pass, instead of splitting wobbly characters into boxes.
    image = _load_image(image_bytes)
    engine = _get_engine()
    with _run_lock:
        result = engine(np.array(image), use_det=False, use_cls=False)
    return " ".join(result.txts or ()) if result is not None else ""


async def recognize_line(image_bytes: bytes) -> str:
    return await asyncio.to_thread(_recognize_line_sync, image_bytes)


def lines_to_text(lines: list[Line]) -> str:
    """Rebuild reading order: group boxes into rows by vertical position, then left to right."""
    rows: list[list[Line]] = []
    for line in sorted(lines, key=lambda l: l.top):
        if rows and abs(rows[-1][0].top - line.top) < max(8.0, rows[-1][0].height * 0.6):
            rows[-1].append(line)
        else:
            rows.append([line])
    return "\n".join("  ".join(l.text for l in sorted(row, key=lambda l: l.left)) for row in rows)


def _confidence(lines: list[Line]) -> float | None:
    return round(sum(l.score for l in lines) / len(lines), 3) if lines else None


async def read_document(data: bytes, suffix: str) -> list[Page]:
    """Read a PDF or image straight from memory; nothing is written to disk."""
    if suffix.lower() == ".pdf":
        return await _read_pdf(data)
    lines = await ocr_image(data)
    return [Page(number=1, method="ocr", text=lines_to_text(lines), confidence=_confidence(lines))]


async def _read_pdf(data: bytes) -> list[Page]:
    pages: list[Page] = []
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("This PDF could not be opened. It may be damaged.") from exc
    with doc:
        if doc.needs_pass and not doc.authenticate(""):
            raise ValueError("This PDF is password-protected. Remove the password and upload it again.")
        for index, page in enumerate(doc):
            if index >= MAX_PAGES:
                break
            text = page.get_text("text").strip()
            if len(text) >= MIN_TEXT_CHARS:
                pages.append(Page(number=index + 1, method="text-layer", text=text))
                continue
            png = page.get_pixmap(dpi=RENDER_DPI).tobytes("png")
            lines = await ocr_image(png)
            pages.append(Page(number=index + 1, method="ocr", text=lines_to_text(lines), confidence=_confidence(lines)))
    return pages
