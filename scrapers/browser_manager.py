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
        """Raise AuthExpiredError when the page is a login/checkpoint wall."""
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

        if markers:
            text = ""
            try:
                # Cheap text probe; failures here are not fatal.
                text = await page.inner_text("body", timeout=3000)
            except Exception:
                text = ""
            lowered = text.lower()
            if any(marker.lower() in lowered for marker in markers):
                raise AuthExpiredError("Login wall content detected")
