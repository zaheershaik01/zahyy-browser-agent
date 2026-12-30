"""Guards that matter once the agent is reachable from the internet.

- Navigation is limited to public http(s) sites: localhost, private ranges and cloud
  metadata endpoints are blocked, including hostnames that resolve to them (SSRF).
- Clicks that look like final submissions/payments can require the user's approval.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from functools import lru_cache
from urllib.parse import urlparse

from .config import settings

BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata", "instance-data"}

SUBMIT_WORDS = re.compile(
    r"\b(submit|send|pay|purchase|buy|place order|checkout|confirm|register|sign up|apply|book|delete|transfer)\b",
    re.I,
)


@lru_cache(maxsize=2048)
def _resolves_to_private(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False  # Unresolvable hosts fail on their own; nothing to protect.
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if not ip.is_global:
            return True
    return False


def _browser_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Read the host the way browsers do (WHATWG URL spec): "2130706433", "127.1", "0x7f.0.0.1"
    and "0177.0.0.1" all mean 127.0.0.1 to Chromium, so they must be checked as addresses too."""
    parts = host.split(".")
    if parts and parts[-1] == "":
        parts.pop()
    if not 1 <= len(parts) <= 4:
        return None
    numbers = []
    for part in parts:
        try:
            if part.lower().startswith("0x"):
                numbers.append(int(part[2:] or "0", 16))
            elif len(part) > 1 and part.startswith("0"):
                numbers.append(int(part[1:], 8))
            else:
                numbers.append(int(part, 10))
        except ValueError:
            return None
    *head, last = numbers
    if any(n > 255 for n in head) or last >= 256 ** (5 - len(numbers)):
        return None
    value = last
    for i, n in enumerate(head):
        value += n << (8 * (3 - i))
    return ipaddress.IPv4Address(value)


def url_problem(url: str) -> str | None:
    """Return a human-readable reason the URL is not allowed, or None if it is fine."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return "That is not a valid URL."
    if parsed.scheme not in ("http", "https"):
        return "Only http and https websites can be opened."
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return "The URL has no host name."
    if settings.allow_private_network or url.startswith(f"{settings.self_origin}/demo/"):
        return None  # The built-in practice form is the one local page the agent may open.
    if host in BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        return "Local and internal addresses are blocked."
    numeric = _browser_ipv4(host)
    if numeric is not None:
        return None if numeric.is_global else "Private network addresses are blocked."
    try:
        if not ipaddress.ip_address(host.strip("[]")).is_global:
            return "Private network addresses are blocked."
        return None
    except ValueError:
        pass
    if _resolves_to_private(host):
        return "This host resolves to a private network address, so it is blocked."
    return None


async def url_problem_async(url: str) -> str | None:
    return await asyncio.to_thread(url_problem, url)


def looks_like_final_submit(element: dict) -> bool:
    """Heuristic: does clicking this element probably submit, pay or delete something?"""
    if element.get("type") == "submit":
        return True
    text = " ".join(str(element.get(k) or "") for k in ("text", "label", "name", "value"))
    clickable = element.get("tag") in ("button", "input") or element.get("role") == "button"
    return clickable and bool(SUBMIT_WORDS.search(text))
