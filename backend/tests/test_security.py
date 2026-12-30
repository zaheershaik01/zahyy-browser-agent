"""Security regression tests: SSRF guard, WebSocket origin/auth, headers and input limits."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import main, safety
from app.config import settings


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8765/api/health",
        "http://localhost/",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://2130706433/",  # 127.0.0.1 written as a number
        "http://127.1/",
        "http://0x7f.0.0.1/",
        "http://0177.0.0.1/",
        "http://0xA9FEA9FE/",  # 169.254.169.254 in hex
        "http://[::ffff:127.0.0.1]/",
        "http://metadata.google.internal/",
        "http://printer.local/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/",
    ],
)
def test_private_and_non_http_urls_are_blocked(url):
    assert safety.url_problem(url) is not None


def test_public_url_is_allowed():
    assert safety.url_problem("https://93.184.215.14/") is None


@pytest.fixture
def client():
    # No `with`: the lifespan (Chromium, OCR warm-up) is not needed for these checks.
    return TestClient(main.app)


def test_health_reveals_nothing_internal(client):
    body = client.get("/api/health").json()
    assert set(body) == {"status", "app", "auth_required", "max_steps"}


def test_security_headers_and_no_api_docs(client):
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = client.get(path)
        # 404 in development; with a built frontend the SPA fallback answers with index.html instead.
        assert response.status_code == 404 or response.headers["content-type"].startswith("text/html")


def test_oversized_upload_is_refused_before_reading(client):
    too_big = str((settings.max_upload_mb + 2) * 1024 * 1024)
    response = client.post("/api/documents", headers={"content-length": too_big}, content=b"x")
    assert response.status_code == 413


def test_websocket_from_another_website_is_rejected(client):
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws/agent", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert closed.value.code == 4403


def test_websocket_ignores_malformed_messages(client):
    with client.websocket_connect("/ws/agent", headers={"origin": "http://localhost:5173"}) as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_text("not json")
        ws.send_json(["not", "a", "dict"])
        ws.send_json({"type": "task", "text": "", "options": {"max_steps": "lots", "doc_ids": "x"}})
        ws.send_json({"type": "restore", "turns": ["bad", {"goal": "g", "answer": "a"}]})
        assert ws.receive_json()["type"] == "reset_done"  # Still connected and answering.


def test_websocket_needs_the_access_key_in_the_first_message(client, monkeypatch):
    monkeypatch.setattr(main, "settings", type(settings)(**{**settings.__dict__, "access_key": "s3cret"}))
    main._hits.clear()
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws/agent?key=s3cret", headers={"origin": "http://localhost:5173"}) as ws:
            ws.send_json({"type": "auth", "key": "wrong"})
            ws.receive_json()
    assert closed.value.code == 4401
    with client.websocket_connect("/ws/agent", headers={"origin": "http://localhost:5173"}) as ws:
        ws.send_json({"type": "auth", "key": "s3cret"})
        assert ws.receive_json()["type"] == "hello"


def _with(monkeypatch, **changes):
    monkeypatch.setattr(main, "settings", type(settings)(**{**settings.__dict__, **changes}))
    main._hits.clear()


def test_daily_task_limit_per_visitor(client, monkeypatch):
    _with(monkeypatch, daily_tasks_per_visitor=2)
    main._rate_limited("day:testclient", limit=2, window=86400)
    main._rate_limited("day:testclient", limit=2, window=86400)
    with client.websocket_connect("/ws/agent", headers={"origin": "http://localhost:5173"}) as ws:
        ws.receive_json()
        ws.send_json({"type": "task", "text": "hello"})
        message = ws.receive_json()
        assert message["type"] == "error" and "today's limit" in message["message"]


def test_daily_counters_survive_table_cleanup():
    main._hits.clear()
    main._rate_limited("day:someone", limit=5, window=86400)
    for i in range(10_001):
        main._hits[f"filler{i}"]  # noqa: B018 - create empty entries to trigger cleanup
    main._rate_limited("other", limit=5, window=60)
    assert "day:someone" in main._hits


def test_too_many_tabs_from_one_visitor_are_refused(client, monkeypatch):
    _with(monkeypatch, max_connections_per_visitor=1)
    with client.websocket_connect("/ws/agent", headers={"origin": "http://localhost:5173"}) as first:
        first.receive_json()
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/ws/agent", headers={"origin": "http://localhost:5173"}) as second:
                second.receive_json()
        assert closed.value.code == 4429


def test_busy_sessions_are_not_taken_from_active_users(monkeypatch):
    import asyncio
    import time

    from app import browser

    class Fake:
        def __init__(self, sid):
            self.id, self.last_used = sid, time.monotonic()

    manager = browser.BrowserManager()
    manager._browser = object()
    manager._sessions = {"busy": Fake("busy")}
    monkeypatch.setattr(browser, "settings", type(settings)(**{**settings.__dict__, "max_sessions": 1}))
    with pytest.raises(browser.BrowserBusy):
        asyncio.run(manager.get("newcomer"))


def test_web_content_is_marked_untrusted():
    from app import agent

    assert "untrusted DATA" in agent.SYSTEM_PROMPT
    source = Path(agent.__file__).read_text(encoding="utf-8")
    assert "untrusted website content" in source


def test_ocr_models_can_be_released():
    from app import ocr

    ocr._engine = object()
    ocr.release()
    assert ocr._engine is None


def test_uptime_monitors_can_check_with_head(client):
    # UptimeRobot sends HEAD by default; a 405 here shows the site as "down".
    assert client.head("/api/health").status_code == 200
