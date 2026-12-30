"""FastAPI entry point: REST endpoints for documents/CAPTCHA and a WebSocket for the live agent."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import captcha, demo, documents, ocr
from .agent import Agent, RunOptions, Turn
from .browser import BrowserBusy, browser_manager
from .config import settings
from .llm import llm
from .search import web_search

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await browser_manager.start()
    if not settings.low_memory:
        asyncio.create_task(asyncio.to_thread(ocr.warm_up))
    health = asyncio.create_task(llm.health_loop())
    log.info("Providers: %s", [(p["label"], p["role"], p["configured"]) for p in llm.status()])
    yield
    health.cancel()
    await browser_manager.stop()
    await llm.close()


app = FastAPI(title="Zahyy Browser Agent", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(demo.router)

BUSY = "The AI service is busy right now. Please try again in a minute."

# The page may only load its own scripts; styles/fonts also from Google Fonts; images from data URLs.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


@app.middleware("http")
async def protect(request: Request, call_next):
    # Refuse oversized uploads before the body is read (the multipart parser would spool it to disk).
    length = request.headers.get("content-length")
    if request.method == "POST" and length and length.isdigit() and int(length) > (settings.max_upload_mb + 1) * 1024 * 1024:
        return JSONResponse({"detail": f"File is larger than {settings.max_upload_mb} MB."}, status_code=413)
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if not request.url.path.startswith("/demo"):
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response


# ---- protection -------------------------------------------------------------------

def _key_ok(key: str | None) -> bool:
    return not settings.access_key or (key is not None and secrets.compare_digest(key, settings.access_key))


_hits: dict[str, deque] = defaultdict(deque)


def _rate_limited(client: str, limit: int = 40, window: float = 60.0) -> bool:
    now = time.monotonic()
    hits = _hits[client]
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= limit:
        return True
    hits.append(now)
    if len(_hits) > 10_000:
        # Keep a day of history: the daily task quota shares this table.
        for key in [k for k, v in _hits.items() if not v or now - v[-1] > 86400]:
            del _hits[key]
    return False


async def guard(request: Request) -> None:
    if not _key_ok(request.headers.get("x-access-key")):
        raise HTTPException(401, "Access key required.")
    if _rate_limited(request.client.host if request.client else "unknown"):
        raise HTTPException(429, "Too many requests. Please slow down.")


# ---- REST ---------------------------------------------------------------------------

# HEAD too: uptime monitors (e.g. UptimeRobot) check with HEAD requests by default.
@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health() -> dict[str, Any]:
    return {"status": "ok", "app": "zahyy", "auth_required": bool(settings.access_key), "max_steps": settings.max_steps}


@app.post("/api/auth/check", dependencies=[Depends(guard)])
async def auth_check() -> dict[str, bool]:
    return {"ok": True}


@app.post("/api/documents", dependencies=[Depends(guard)])
async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB.")
    try:
        doc = await documents.ingest(file.filename or "upload", data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - never answer an upload with a bare 500
        log.exception("Could not read upload %s", file.filename)
        raise HTTPException(422, "This file could not be read. Try a clearer scan, or save it as PDF/PNG/JPG.") from exc
    return doc.summary()


class ExtractBody(BaseModel):
    instruction: str = ""


@app.post("/api/documents/{doc_id}/extract", dependencies=[Depends(guard)])
async def extract_document(doc_id: str, body: ExtractBody) -> dict[str, Any]:
    doc = documents.get(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    try:
        return await documents.extract_fields(doc, body.instruction[:2000])
    except Exception as exc:  # noqa: BLE001
        log.exception("Document extraction failed")
        raise HTTPException(502, BUSY) from exc


class AskBody(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


@app.post("/api/documents/{doc_id}/ask", dependencies=[Depends(guard)])
async def ask_document(doc_id: str, body: AskBody) -> dict[str, Any]:
    doc = documents.get(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    try:
        return await documents.answer(doc, body.question)
    except Exception as exc:  # noqa: BLE001
        log.exception("Document question failed")
        raise HTTPException(502, BUSY) from exc


@app.post("/api/captcha/solve", dependencies=[Depends(guard)])
async def solve_captcha(
    file: UploadFile | None = File(None),
    text: str = Form(""),
    kind: str = Form("auto"),
    expected_length: int | None = Form(None),
) -> dict[str, Any]:
    if expected_length is not None and not 1 <= expected_length <= 12:
        raise HTTPException(400, "expected_length must be between 1 and 12.")
    try:
        if file is not None:
            data = await file.read(5 * 1024 * 1024 + 1)
            if len(data) > 5 * 1024 * 1024:
                raise HTTPException(400, "CAPTCHA image must be under 5 MB.")
            return (await captcha.solve_image(data, kind, expected_length)).as_dict()
        if text.strip():
            expression, answer = captcha.solve_arithmetic_text(text[:200])
            return {"kind": "arithmetic", "answer": answer, "expression": expression, "confident": True, "readings": []}
    except captcha.CaptchaError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RecursionError, ArithmeticError, ValueError) as exc:
        raise HTTPException(422, "Could not solve that expression.") from exc
    raise HTTPException(400, "Send an image file or a text expression.")


@app.get("/api/search", dependencies=[Depends(guard)])
async def search(q: str = Query(..., min_length=1, max_length=300)) -> dict[str, Any]:
    try:
        engine, results = await web_search(q)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"engine": engine, "results": results}


# ---- WebSocket agent ----------------------------------------------------------------

class Connection:
    """Bridges one browser tab's WebSocket to one Agent, including human-in-the-loop prompts."""

    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.session_id = uuid.uuid4().hex
        self.pending_reply: asyncio.Future[str] | None = None
        self.pending_approval: asyncio.Future[bool] | None = None
        self.task: asyncio.Task | None = None
        self.muted = False
        self.agent = Agent(self.session_id, self.send, self.ask_user, self.approve)

    async def send(self, event: dict[str, Any]) -> None:
        if self.muted:
            return
        try:
            await self.ws.send_json(event)
        except (RuntimeError, WebSocketDisconnect):
            pass

    async def ask_user(self, question: str) -> str:
        self.pending_reply = asyncio.get_running_loop().create_future()
        await self.send({"type": "ask_user", "question": question})
        try:
            return await asyncio.wait_for(self.pending_reply, timeout=600)
        except asyncio.TimeoutError:
            return "(no reply — the user did not answer in time)"
        finally:
            self.pending_reply = None

    async def approve(self, description: str) -> bool:
        self.pending_approval = asyncio.get_running_loop().create_future()
        await self.send({"type": "approval_request", "description": description})
        try:
            return await asyncio.wait_for(self.pending_approval, timeout=600)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_approval = None

    async def run_task(self, goal: str, options: RunOptions) -> None:
        try:
            await self.agent.run(goal, options)
        except asyncio.CancelledError:
            await self.send({"type": "final", "answer": "Stopped.", "stopped": True, "steps": 0})
        except BrowserBusy as exc:
            await self.send({"type": "final", "answer": str(exc), "failed": True, "steps": 0})
        except Exception as exc:  # noqa: BLE001
            log.exception("Agent run crashed: %s", exc)
            await self.send({"type": "final", "answer": "Something went wrong on the server. Please try again.", "failed": True, "steps": 0})

    async def handle(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "task":
            if self.task and not self.task.done():
                await self.send({"type": "error", "message": "A task is already running. Stop it first."})
                return
            ws_host = self.ws.client.host if self.ws.client else "unknown"
            if _rate_limited(f"task:{ws_host}", limit=12, window=60):
                await self.send({"type": "error", "message": "Too many tasks. Please wait a minute."})
                return
            daily = settings.daily_tasks_per_visitor
            if daily and _rate_limited(f"day:{ws_host}", limit=daily, window=86400):
                await self.send({"type": "error", "message": "You have reached today's limit for this demo. Please come back tomorrow."})
                return
            text = str(message.get("text", "")).strip()[:4000]
            if not text:
                return
            opts = message.get("options")
            opts = opts if isinstance(opts, dict) else {}
            try:
                requested = int(opts.get("max_steps") or settings.max_steps)
            except (TypeError, ValueError):
                requested = settings.max_steps
            doc_ids = opts.get("doc_ids")
            options = RunOptions(
                max_steps=max(1, min(requested, settings.max_steps)),
                require_approval=settings.force_approval or bool(opts.get("require_approval", True)),
                doc_ids=[str(d)[:64] for d in doc_ids][:5] if isinstance(doc_ids, list) else [],
            )
            self.task = asyncio.create_task(self.run_task(text, options))
        elif kind == "reply" and self.pending_reply and not self.pending_reply.done():
            self.pending_reply.set_result(str(message.get("text", ""))[:4000])
        elif kind == "approval" and self.pending_approval and not self.pending_approval.done():
            self.pending_approval.set_result(bool(message.get("approved")))
        elif kind == "stop":
            self.stop()
        elif kind in ("reset", "restore"):
            # New chat (or reopening an old one) ends whatever is running and starts clean.
            # The stopped task stays silent so its "Stopped" reply cannot land in the next chat.
            self.stop()
            if self.task and not self.task.done():
                self.muted = True
                await asyncio.wait({self.task}, timeout=10)
                self.muted = False
            self.agent.turns.clear()
            await browser_manager.close(self.session_id)
            self.agent.browser = None
            if kind == "restore":
                turns = message.get("turns")
                for turn in (turns if isinstance(turns, list) else [])[-6:]:
                    if not isinstance(turn, dict):
                        continue
                    goal, answer = str(turn.get("goal", ""))[:2000], str(turn.get("answer", ""))[:4000]
                    if goal and answer:
                        self.agent.turns.append(Turn(goal=goal, answer=answer))
            await self.send({"type": "reset_done"})

    def stop(self) -> None:
        self.agent.cancelled = True
        for future in (self.pending_reply, self.pending_approval):
            if future and not future.done():
                future.cancel()
        if self.task and not self.task.done():
            self.task.cancel()

    async def close(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
        await browser_manager.close(self.session_id)


def _origin_ok(ws: WebSocket) -> bool:
    """Stop other websites from driving the agent through the visitor's browser (CSWSH)."""
    origin = ws.headers.get("origin")
    if not origin:
        return True  # Not a browser; the access key (if set) still applies.
    return origin in settings.cors_origins or urlparse(origin).netloc == ws.headers.get("host", "")


async def _authenticate(ws: WebSocket) -> bool:
    if not settings.access_key:
        return True
    client = ws.client.host if ws.client else "unknown"
    if _rate_limited(f"ws-auth:{client}", limit=20, window=60):
        return False
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, RuntimeError):
        return False
    key = first.get("key") if isinstance(first, dict) and first.get("type") == "auth" else None
    return isinstance(key, str) and _key_ok(key)


_open_sockets: dict[str, int] = defaultdict(int)


@app.websocket("/ws/agent")
async def agent_socket(ws: WebSocket) -> None:
    if not _origin_ok(ws):
        log.warning("Rejected WebSocket from origin %s", ws.headers.get("origin"))
        await ws.close(code=4403)
        return
    visitor = ws.client.host if ws.client else "unknown"
    if _open_sockets[visitor] >= settings.max_connections_per_visitor:
        await ws.close(code=4429)  # Too many open tabs from one visitor.
        return
    await ws.accept()
    if not await _authenticate(ws):
        await ws.close(code=4401)
        return
    _open_sockets[visitor] += 1
    try:
        await _serve(ws)
    finally:
        _open_sockets[visitor] -= 1
        if _open_sockets[visitor] <= 0:
            _open_sockets.pop(visitor, None)


async def _serve(ws: WebSocket) -> None:
    connection = Connection(ws)
    await connection.send({"type": "hello", "session": connection.session_id})
    try:
        while True:
            try:
                message = json.loads(await ws.receive_text())
            except ValueError:
                continue  # Ignore malformed frames.
            await connection.handle(message)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        await connection.close()


# ---- built frontend (production) --------------------------------------------------

if settings.frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=settings.frontend_dist / "assets"), name="assets")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        candidate = (settings.frontend_dist / path).resolve()
        if path and candidate.is_file() and settings.frontend_dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(settings.frontend_dist / "index.html")
