"""Uploaded documents: OCR once on upload, then reuse the text for extraction, Q&A and form filling."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import ocr
from .config import settings
from .llm import EventHook, llm

ALLOWED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
MAX_CONTEXT_CHARS = 24000
MAX_DOCUMENTS = 200  # Oldest documents are forgotten first.


@dataclass
class Document:
    id: str
    name: str
    pages: list[ocr.Page]
    created: float = field(default_factory=time.time)
    fields: dict | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(f"--- Page {p.number} ---\n{p.text}" for p in self.pages)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "pages": [asdict(p) for p in self.pages],
            "characters": len(self.text),
            "fields": self.fields,
        }


_documents: dict[str, Document] = {}


def get(doc_id: str) -> Document | None:
    return _documents.get(doc_id)


async def ingest(filename: str, data: bytes) -> Document:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError(f"Unsupported file type {suffix or '(none)'}. Upload a PDF or an image.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ValueError(f"File is larger than {settings.max_upload_mb} MB.")
    if not data:
        raise ValueError("The file is empty.")
    doc_id = uuid.uuid4().hex[:12]
    # The file is read in memory and never stored; only its text is kept (in memory).
    try:
        pages = await ocr.read_document(data, suffix)
    finally:
        if settings.low_memory:
            ocr.release()
    for page in pages:
        page.text = _clean(page.text)
    doc = Document(id=doc_id, name=Path(filename).name, pages=pages)
    _documents[doc_id] = doc
    while len(_documents) > MAX_DOCUMENTS:
        _documents.pop(next(iter(_documents)))
    return doc


def _clean(text: str) -> str:
    # Drop characters that cannot be sent as UTF-8 JSON (broken PDF fonts can produce them).
    return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "")


async def extract_fields(doc: Document, instruction: str = "", on_event: EventHook | None = None) -> dict:
    """Turn OCR text into structured key/value data (invoice totals, ID numbers, dates...)."""
    task = instruction.strip() or (
        "Identify the document type and extract every meaningful field (names, dates, IDs, "
        "addresses, amounts, line items, totals) as clean key/value pairs."
    )
    result = await llm.chat(
        [
            {
                "role": "system",
                "content": "You extract structured data from OCR text. OCR may contain errors; fix obvious "
                "ones but never invent values. Reply with a JSON object: "
                '{"document_type": str, "fields": {key: value}, "tables": [ {"title": str, "rows": [ {col: value} ]} ], '
                '"notes": str}.',
            },
            {"role": "user", "content": f"Task: {task}\n\nOCR text:\n{doc.text[:MAX_CONTEXT_CHARS]}"},
        ],
        json_mode=True,
        temperature=0,
        on_event=on_event,
    )
    doc.fields = result.json()
    return doc.fields


async def answer(doc: Document, question: str) -> dict:
    result = await llm.chat(
        [
            {
                "role": "system",
                "content": "Answer questions using only the provided document text. If the answer is not in "
                "the document, say so. Quote exact values. Use Markdown.",
            },
            {"role": "user", "content": f"Document '{doc.name}':\n{doc.text[:MAX_CONTEXT_CHARS]}\n\nQuestion: {question}"},
        ],
        temperature=0.1,
    )
    return {"answer": result.text}


def context_for_agent(doc: Document, limit: int = 6000) -> str:
    body = doc.text[:limit]
    extra = f"\nExtracted fields: {json.dumps(doc.fields, ensure_ascii=False)[:2000]}" if doc.fields else ""
    return f"Document '{doc.name}' (id {doc.id}):\n{body}{extra}"
