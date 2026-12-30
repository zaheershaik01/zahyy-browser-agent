"""Start the backend: `python run.py` (add --reload while developing)."""

import asyncio
import os
import socket
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

# 8765 rather than the common 8000, so Zahyy does not clash with other local projects.
DEFAULT_PORT = "8765"

if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", DEFAULT_PORT))

    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(
                f"\nPort {port} is already in use by another program (maybe another project's server).\n"
                f"Close that program, or set a different PORT in .env (and VITE_BACKEND for the frontend).\n"
            )

    # Playwright launches the browser as a subprocess, which needs the Proactor loop on Windows.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload="--reload" in sys.argv,
        loop="asyncio",
        # Behind a hosting proxy, read the visitor's real IP so per-visitor limits work.
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        ws_max_size=2 * 1024 * 1024,  # Chat messages are small; refuse huge WebSocket frames.
        timeout_graceful_shutdown=10,
    )
