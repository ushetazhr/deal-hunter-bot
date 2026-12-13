"""Single shared persistent browser context for browser scrapers.

The Facebook, Threads, and Shopee scrapers share one Chromium profile
(``./browser_profiles/meta_session``). An ``asyncio.Lock`` serialises access
so two workers never fight over the same user-data directory.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

from scrapers.base import AuthExpiredError

logger = logging.getLogger(__name__)


class BrowserManager:
    """Owns the single Playwright persistent context used by scrapers."""

    def __init__(self, profile_dir: str | Path = "./browser_profiles/meta_session") -> None:
        self.profile_dir = Path(profile_dir)
        self._lock = asyncio.Lock()
        self._playwright: Optional[Playwright] = None
        self._context: Optional[BrowserContext] = None

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    async def _apply_stealth(self, page: Page) -> None:
        try:
            from playwright_stealth import Stealth

            await Stealth().apply_stealth_async(page)
        except Exception as exc:  # Anti-detection is best-effort, never fatal.
            logger.debug("playwright-stealth not applied: %s", exc)

    async def _launch_context(self) -> BrowserContext:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        if self._playwright is None:
            self._playwright = await async_playwright().start()

        chromium = self._playwright.chromium
        context = await chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=True,
            locale="id-ID",
            viewport={"width": 1365, "height": 768},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        return context

    async def _ensure_context(self) -> BrowserContext:
        if self._context is not None:
            return self._context
        self._context = await self._launch_context()
        return self._context

    async def _drop_dead_context(self) -> None:
        """Forget a dead persistent context so the next acquire relaunches it."""
        context, self._context = self._context, None
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass

    async def acquire_page(self) -> Page:
        """Create a page inside the shared context (call inside ``lock``).

        Self-healing: if the cached context died (Chromium closed/crashed),
        drop it and relaunch once instead of failing every later scan.
        """
        context = await self._ensure_context()
        try:
            page = await context.new_page()
        except Exception as exc:
            if "Target page, context or browser has been closed" not in str(exc):
                raise
            logger.warning("Browser context died; relaunching persistent context")
            await self._drop_dead_context()
            context = await self._ensure_context()
            page = await context.new_page()
        await self._apply_stealth(page)
        return page

    async def close(self) -> None:
        if self._context is not None:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    @staticmethod
    async def assert_not_login_wall(page: Page, *markers: str) -> None:
        """Raise AuthExpiredError when the page is a login/checkpoint wall.

        Hard signals (URL path / page title) are conclusive on their own.
        Bare body text is only a weak signal: marketplace headers always
        contain a "Masuk" / "Log in" link, which previously produced
        false-positive AUTH_EXPIRED states on healthy search pages.
        Body text therefore counts only when it looks like an actual
        login form (password field) or a standalone login prompt, never
        a lone header link. ``markers`` are kept for call-site compat.
        """
        url = (page.url or "").lower()
        wall_markers = (
            "/login",
            "checkpoint",
            "login.php",
            "accounts/login",
            "authwall",
        )
        if any(marker in url for marker in wall_markers):
            raise AuthExpiredError(f"Login wall detected at {page.url}")

        title = ""
        try:
            title = (await page.title()).lower()
        except Exception:
            title = ""
        if title and (
            "log in" in title or "masuk" in title or "sign in" in title
        ):
            raise AuthExpiredError("Login wall content detected")

        text = ""
        try:
            # Cheap text probe; failures here are not fatal.
            text = await page.inner_text("body", timeout=3000)
        except Exception:
            text = ""
        lowered = text.lower()
        # A real wall shows a password field or an imperative login prompt
        # ("please log in to continue", "masuk untuk melanjutkan"); a
        # one-word header link ("Masuk", "Log in") in an otherwise normal
        # page must not trip this. Body text therefore counts only with a
        # strong prompt phrase or a password field, never a lone marker.
        if markers:
            if "password" in lowered or "kata sandi" in lowered:
                raise AuthExpiredError("Login wall content detected")
            strong_phrases = (
                "log in to continue",
                "please log in",
                "please sign in",
                "sign in to continue",
                "must log in",
                "you need to log in",
                "log in to facebook",
                "masuk untuk melanjutkan",
                "login untuk melanjutkan",
                "silakan masuk",
                "anda harus masuk",
            )
            if any(phrase in lowered for phrase in strong_phrases):
                raise AuthExpiredError("Login wall content detected")
