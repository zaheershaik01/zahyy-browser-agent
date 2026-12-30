"""Playwright browser sessions: one isolated browser context per chat session.

Each step the page is "snapshotted": every visible interactive element gets a numeric id
(stored as a data-agent-id attribute) plus a short description (label, placeholder, value,
options). The LLM picks actions by id, which works on any site and any form without
site-specific selectors.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout

from .config import settings
from .safety import url_problem_async

log = logging.getLogger("browser")

BUSY_IDLE_SECONDS = 120  # A session idle this long may be closed to make room for a new visitor.
LOW_MEMORY_ARGS = [
    "--renderer-process-limit=1", "--disable-gpu", "--disable-extensions", "--disable-background-networking",
    "--disable-component-update", "--js-flags=--max-old-space-size=256",
]


class BrowserBusy(RuntimeError):
    """Every browser session is in active use."""

SNAPSHOT_JS = r"""
(maxElements) => {
  document.querySelectorAll('[data-agent-id]').forEach(e => e.removeAttribute('data-agent-id'));
  const selector = [
    'a[href]', 'button', 'input:not([type=hidden])', 'select', 'textarea', 'summary',
    '[role=button]', '[role=link]', '[role=checkbox]', '[role=radio]', '[role=tab]', '[role=switch]',
    '[role=menuitem]', '[role=option]', '[role=combobox]', '[role=textbox]', '[contenteditable=""]',
    '[contenteditable=true]', '[onclick]',
    'img[src*=captcha i]', 'img[id*=captcha i]', 'img[class*=captcha i]', 'img[alt*=captcha i]',
    'canvas[id*=captcha i]', 'canvas[class*=captcha i]', 'form img'
  ].join(',');
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const cut = (s, n) => { s = clean(s); return s.length > n ? s.slice(0, n) + '…' : s; };
  const isVisible = el => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0.05;
  };
  const textOf = el => el ? cut(el.innerText || el.textContent, 120) : '';
  const labelOf = el => {
    const aria = el.getAttribute('aria-label');
    if (aria) return cut(aria, 120);
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const t = by.split(/\s+/).map(id => textOf(document.getElementById(id))).join(' ');
      if (clean(t)) return cut(t, 120);
    }
    if (el.labels && el.labels.length) return textOf(el.labels[0]);
    const wrap = el.closest('label');
    if (wrap) return textOf(wrap);
    // Table/grid layouts: look at the previous cell or a nearby preceding text node.
    const cell = el.closest('td, th, [role=gridcell]');
    if (cell && cell.previousElementSibling) {
      const t = textOf(cell.previousElementSibling);
      if (t) return t;
    }
    let node = el;
    for (let depth = 0; depth < 3 && node; depth++, node = node.parentElement) {
      let sib = node.previousElementSibling;
      for (let i = 0; i < 2 && sib; i++, sib = sib.previousElementSibling) {
        const t = textOf(sib);
        if (t && t.length < 120) return t;
      }
    }
    return '';
  };
  const items = [];
  let id = 0;
  for (const el of document.querySelectorAll(selector)) {
    if (items.length >= maxElements) break;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const isChoice = tag === 'input' && (type === 'checkbox' || type === 'radio');
    // Custom-styled checkboxes hide the real input; keep it if its label is visible.
    const visible = isVisible(el) || (isChoice && el.labels && [...el.labels].some(isVisible));
    if (!visible || el.closest('[aria-hidden=true]')) continue;
    id += 1;
    el.setAttribute('data-agent-id', String(id));
    const r = el.getBoundingClientRect();
    const ownText = ['input', 'select', 'textarea', 'img', 'canvas'].includes(tag) ? '' : cut(el.innerText || el.value, 100);
    const item = {
      id, tag,
      type: type || undefined,
      role: el.getAttribute('role') || undefined,
      text: ownText,
      // Buttons and links describe themselves; only fields need a nearby label.
      label: (ownText ? el.getAttribute('aria-label') : labelOf(el)) || undefined,
      name: el.getAttribute('name') || undefined,
      placeholder: el.getAttribute('placeholder') || undefined,
      alt: el.getAttribute('alt') || undefined,
      href: tag === 'a' ? cut(el.getAttribute('href'), 80) : undefined,
      required: el.required || el.getAttribute('aria-required') === 'true' || undefined,
      disabled: el.disabled || undefined,
      inViewport: r.bottom > 0 && r.top < innerHeight,
    };
    if (tag === 'input' || tag === 'textarea') item.value = type === 'password' ? (el.value ? '••••' : '') : cut(el.value, 80);
    if (isChoice) item.checked = el.checked;
    if (tag === 'select') {
      item.value = cut(el.selectedOptions[0]?.text, 60);
      item.options = [...el.options].slice(0, 40).map(o => cut(o.text, 50));
    }
    if (el.isContentEditable) item.value = cut(el.innerText, 80);
    for (const k of Object.keys(item)) if (item[k] === undefined || item[k] === '') delete item[k];
    items.push(item);
  }
  const text = clean(document.body ? document.body.innerText : '').slice(0, 7000);
  return {
    url: location.href, title: document.title, elements: items, text,
    scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight, viewport: innerHeight },
  };
}
"""


def describe_element(e: dict[str, Any]) -> str:
    parts = [f"[{e['id']}] <{e['tag']}"]
    for key in ("type", "role", "name"):
        if key in e:
            parts.append(f' {key}="{e[key]}"')
    parts.append(">")
    for key in ("text", "label", "placeholder", "alt", "value", "href"):
        if e.get(key):
            parts.append(f' {key}="{e[key]}"')
    if "checked" in e:
        parts.append(f" checked={str(e['checked']).lower()}")
    if e.get("options"):
        parts.append(f" options={e['options']}")
    if e.get("required"):
        parts.append(" required")
    if e.get("disabled"):
        parts.append(" disabled")
    if not e.get("inViewport"):
        parts.append(" (offscreen)")
    return "".join(parts)


@dataclass
class Snapshot:
    url: str
    title: str
    elements: list[dict[str, Any]]
    text: str
    scroll: dict[str, int] = field(default_factory=dict)

    def element(self, element_id: int) -> dict[str, Any] | None:
        return next((e for e in self.elements if e["id"] == element_id), None)

    def for_prompt(self, max_text: int = 4000, max_elements: int = 90) -> str:
        lines = [f"URL: {self.url}", f"Title: {self.title}"]
        if self.scroll:
            lines.append(
                f"Scroll: {self.scroll.get('y', 0)}px of {self.scroll.get('height', 0)}px "
                f"(viewport {self.scroll.get('viewport', 0)}px)"
            )
        # Keep prompts small (free-tier token limits): form controls and on-screen elements first.
        def priority(e: dict[str, Any]) -> int:
            form_control = e["tag"] in ("input", "select", "textarea", "img", "canvas") or e.get("role") in (
                "combobox", "textbox", "checkbox", "radio",
            )
            return 0 if form_control or e.get("inViewport") else 1

        chosen = sorted(sorted(self.elements, key=priority)[:max_elements], key=lambda e: e["id"])
        lines.append("\nInteractive elements:")
        if chosen:
            lines.extend(describe_element(e) for e in chosen)
            hidden = len(self.elements) - len(chosen)
            if hidden > 0:
                lines.append(f"(+{hidden} more off-screen elements; scroll to reach them)")
        else:
            lines.append("(none)")
        text = self.text[:max_text] + (" …[truncated]" if len(self.text) > max_text else "")
        lines.append(f"\nVisible page text:\n{text or '(empty page)'}")
        return "\n".join(lines)


class ActionError(RuntimeError):
    pass


class BrowserSession:
    def __init__(self, session_id: str, context: BrowserContext, page: Page) -> None:
        self.id = session_id
        self.context = context
        self.page = page
        self.last_used = time.monotonic()
        self.last_snapshot: Snapshot | None = None
        self.dialogs: list[str] = []
        context.on("page", self._on_new_page)
        self._watch(page)

    def _watch(self, page: Page) -> None:
        page.on("dialog", lambda d: asyncio.ensure_future(self._on_dialog(d)))

    async def _on_dialog(self, dialog) -> None:
        self.dialogs.append(f"{dialog.type}: {dialog.message}")
        try:
            await dialog.accept()
        except PlaywrightError:
            pass

    def _on_new_page(self, page: Page) -> None:
        # Links that open a new tab: follow them, like a person would.
        self.page = page
        self._watch(page)

    def touch(self) -> None:
        self.last_used = time.monotonic()

    def locator(self, element_id: int):
        return self.page.locator(f'[data-agent-id="{int(element_id)}"]').first

    def element(self, element_id: int) -> dict[str, Any]:
        info = self.last_snapshot.element(int(element_id)) if self.last_snapshot else None
        if not info:
            raise ActionError(f"Element [{element_id}] does not exist on the current page snapshot.")
        return info

    async def settle(self, timeout: float = 4000) -> None:
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=timeout)
        except PlaywrightTimeout:
            pass
        try:
            await self.page.wait_for_load_state("networkidle", timeout=1500)
        except PlaywrightTimeout:
            pass

    async def snapshot(self) -> Snapshot:
        self.touch()
        await self.settle()
        for attempt in range(3):
            try:
                data = await self.page.evaluate(SNAPSHOT_JS, 180)
                break
            except PlaywrightError:
                if attempt == 2:
                    raise
                await asyncio.sleep(0.8)  # Page was mid-navigation; try again.
        self.last_snapshot = Snapshot(**data)
        return self.last_snapshot

    async def screenshot(self, quality: int = 60) -> bytes:
        return await self.page.screenshot(type="jpeg", quality=quality)

    # ---- actions -------------------------------------------------------------------

    async def goto(self, url: str) -> str:
        if not urlparse(url).scheme:
            url = "https://" + url
        problem = await url_problem_async(url)
        if problem:
            raise ActionError(problem)
        try:
            response = await self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except PlaywrightTimeout:
            return f"Opened {url} (page still loading)."
        status = response.status if response else "?"
        return f"Opened {self.page.url} (HTTP {status})."

    async def click(self, element_id: int) -> str:
        info = self.element(element_id)
        loc = self.locator(element_id)
        try:
            await loc.scroll_into_view_if_needed(timeout=3000)
            await loc.click(timeout=5000)
        except PlaywrightError:
            try:
                await loc.click(timeout=3000, force=True)
            except PlaywrightError:
                await loc.evaluate("el => el.click()")
        await self.settle()
        return f"Clicked [{element_id}] {info.get('text') or info.get('label') or info['tag']}."

    async def type_text(self, element_id: int, text: str, submit: bool = False) -> str:
        info = self.element(element_id)
        if info.get("type") == "file":
            raise ActionError("File inputs cannot be filled by the agent.")
        loc = self.locator(element_id)
        await loc.scroll_into_view_if_needed(timeout=3000)
        try:
            await loc.fill(str(text), timeout=5000)
        except PlaywrightError:
            await loc.click(timeout=3000)
            await self.page.keyboard.press("Control+A")
            await self.page.keyboard.type(str(text), delay=15)
        if submit:
            await loc.press("Enter")
            await self.settle()
        return f"Typed into [{element_id}]" + (" and pressed Enter." if submit else ".")

    async def select(self, element_id: int, option: str) -> str:
        info = self.element(element_id)
        loc = self.locator(element_id)
        if info["tag"] != "select":
            # Custom dropdowns: open them, then click the matching option text.
            await loc.click(timeout=5000)
            await asyncio.sleep(0.4)
            await self.page.get_by_text(option, exact=False).first.click(timeout=5000)
            return f"Chose '{option}' in custom dropdown [{element_id}]."
        options = info.get("options", [])
        wanted = option.strip().lower()
        match = next((o for o in options if o.strip().lower() == wanted), None) or next(
            (o for o in options if o.strip() and (wanted in o.lower() or o.strip().lower() in wanted)), None
        )
        try:
            if match:
                await loc.select_option(label=match, timeout=5000)
            else:
                await loc.select_option(value=option, timeout=5000)
        except PlaywrightError as exc:
            raise ActionError(f"No option matching '{option}'. Options: {options}") from exc
        await self.settle(2000)
        return f"Selected '{match or option}' in [{element_id}]."

    async def set_checked(self, element_id: int, checked: bool = True) -> str:
        info = self.element(element_id)
        loc = self.locator(element_id)
        if info["tag"] == "input" and info.get("type") in ("checkbox", "radio"):
            await loc.set_checked(checked, force=True, timeout=5000)
        elif bool(info.get("checked")) != checked:
            await loc.click(timeout=5000)
        return f"{'Checked' if checked else 'Unchecked'} [{element_id}]."

    async def fill_form(self, fields: list[dict[str, Any]]) -> str:
        """Fill many fields in one step, choosing the right action per field type."""
        results = []
        for entry in fields:
            try:
                element_id = int(entry["id"])
                value = entry.get("value", "")
                info = self.element(element_id)
                kind = info.get("type", "")
                if info["tag"] == "select" or (info.get("role") == "combobox" and info["tag"] != "input"):
                    results.append(await self.select(element_id, str(value)))
                elif kind in ("checkbox", "radio") or info.get("role") in ("checkbox", "radio", "switch"):
                    on = value if isinstance(value, bool) else str(value).lower() not in ("false", "no", "0", "off", "")
                    results.append(await self.set_checked(element_id, on))
                else:
                    results.append(await self.type_text(element_id, str(value)))
            except Exception as exc:  # noqa: BLE001 - report per-field failures and keep going.
                results.append(f"FAILED [{entry.get('id')}]: {exc}")
        return "\n".join(results)

    async def scroll(self, direction: str = "down", amount: int = 700) -> str:
        delta = -abs(amount) if direction == "up" else abs(amount)
        await self.page.mouse.wheel(0, delta)
        await asyncio.sleep(0.5)
        return f"Scrolled {direction}."

    async def press(self, key: str) -> str:
        await self.page.keyboard.press(key)
        await self.settle(2000)
        return f"Pressed {key}."

    async def back(self) -> str:
        await self.page.go_back(timeout=15000)
        await self.settle()
        return f"Went back to {self.page.url}."

    async def element_png(self, element_id: int) -> bytes:
        loc = self.locator(element_id)
        await loc.scroll_into_view_if_needed(timeout=3000)
        return await loc.screenshot(type="png", timeout=5000)

    async def close(self) -> None:
        try:
            await self.context.close()
        except PlaywrightError:
            pass


class BrowserManager:
    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._sessions: dict[str, BrowserSession] = {}
        self._lock = asyncio.Lock()
        self._reaper: asyncio.Task | None = None

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=settings.headless,
            args=["--disable-dev-shm-usage", "--no-sandbox", "--disable-blink-features=AutomationControlled"]
            + (LOW_MEMORY_ARGS if settings.low_memory else []),
        )
        self._reaper = asyncio.create_task(self._reap_idle())

    async def stop(self) -> None:
        if self._reaper:
            self._reaper.cancel()
        for session in list(self._sessions.values()):
            await session.close()
        self._sessions.clear()
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    @property
    def active_sessions(self) -> int:
        return len(self._sessions)

    async def get(self, session_id: str) -> BrowserSession:
        async with self._lock:
            session = self._sessions.get(session_id)
            if session and not session.page.is_closed():
                session.touch()
                return session
            if not self._browser:
                raise RuntimeError("Browser is not running.")
            if len(self._sessions) >= settings.max_sessions:
                # Never take the browser away from someone who is using it right now.
                oldest = min(self._sessions.values(), key=lambda s: s.last_used)
                if time.monotonic() - oldest.last_used < BUSY_IDLE_SECONDS:
                    raise BrowserBusy("Zahyy is busy with other visitors right now. Please try again in a minute or two.")
                await oldest.close()
                self._sessions.pop(oldest.id, None)
            context = await self._browser.new_context(
                viewport={"width": 1280, "height": 800},
                locale="en-US",
                accept_downloads=False,
                service_workers="block",
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            await context.route("**/*", _guard_request)
            page = await context.new_page()
            session = BrowserSession(session_id, context, page)
            self._sessions[session_id] = session
            return session

    async def close(self, session_id: str) -> None:
        async with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            await session.close()

    async def _reap_idle(self) -> None:
        while True:
            await asyncio.sleep(60)
            cutoff = time.monotonic() - settings.session_idle_seconds
            for session_id, session in list(self._sessions.items()):
                if session.last_used < cutoff:
                    log.info("Closing idle browser session %s", session_id)
                    await self.close(session_id)


async def _guard_request(route) -> None:
    """Block any request (page, frame, fetch, image) aimed at local/private networks."""
    url = route.request.url
    # Video/audio are never needed to read a page; low-memory hosts also skip web fonts.
    kind = route.request.resource_type
    if kind == "media" or (settings.low_memory and kind == "font"):
        await route.abort("blockedbyclient")
        return
    if url.startswith(("data:", "blob:", "about:")):
        await route.continue_()
        return
    problem = await url_problem_async(url)
    if problem:
        await route.abort("blockedbyclient")
    else:
        await route.continue_()


browser_manager = BrowserManager()
