"""Regression tests for the 2026-12-13 worker-health failures.

Root causes under test (from worker_health + scraper source):
- Facebook: ERR_TOO_MANY_REDIRECTS landed as generic ERROR; should be a
  distinct blocked/auth state with a retry, not a raw Playwright crash.
- OLX: ``r.json()`` on an anti-bot HTML page raised SyntaxError; should
  degrade to "endpoint returned non-JSON (bot wall)" instead of crashing.
- Shopee/Threads: the substring "masuk" in the page header tripped a
  false-positive login wall; a real login page must still be caught.
- Tokopedia: wait_until="networkidle" + ERR_HTTP2_PROTOCOL_ERROR killed
  the search; should use domcontentloaded and retry once on transient
  navigation errors.
"""

from __future__ import annotations

import pytest

from scrapers.base import AuthExpiredError
from scrapers.browser_manager import BrowserManager
from scrapers.facebook import FacebookScraper
from scrapers.olx import OlxScraper
from scrapers.tokopedia import TokopediaScraper


class _RecorderDB:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def update_worker_health(self, platform, status, error, items_found):
        self.calls.append((platform, status, error, items_found))


class _FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False


class _LoginWallPage:
    """Header says 'Masuk' but the page is a real search page."""

    url = "https://shopee.co.id/search?keyword=samsung+s22+plus"

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "Masuk Daftar  Keranjang  Samsung S22 Plus harga promo Rp3.500.000"

    async def title(self) -> str:
        return "Jual Samsung S22 Plus | Shopee Indonesia"


class _RealLoginPage:
    url = "https://www.facebook.com/login.php?next=https%3A%2F%2Fwww.facebook.com%2Fmarketplace%2Fsearch"

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "Log in to Facebook Masuk untuk melanjutkan"

    async def title(self) -> str:
        return "Log in to Facebook"


@pytest.mark.asyncio
async def test_header_masuk_link_is_not_a_login_wall() -> None:
    # Real search page whose header contains the word "masuk" must pass.
    await BrowserManager.assert_not_login_wall(
        _LoginWallPage(), "log in", "masuk", "sign in"
    )


@pytest.mark.asyncio
async def test_real_login_page_is_still_a_login_wall() -> None:
    with pytest.raises(AuthExpiredError):
        await BrowserManager.assert_not_login_wall(
            _RealLoginPage(), "log in", "masuk", "sign in"
        )


class _HtmlApiPage:
    """OLX anti-bot: page loads, API fallback returns HTML, not JSON."""

    def __init__(self) -> None:
        self.url = ""
        self._handlers: list = []

    def on(self, event: str, handler) -> None:
        if event == "response":
            self._handlers.append(handler)

    async def goto(self, url: str, **kwargs) -> None:
        self.url = url  # no API response captured -> payload stays None

    async def evaluate(self, script: str, arg=None):
        # Mirrors r.json() on '<!DOCTYPE html>...' in the browser.
        raise RuntimeError("SyntaxError: Unexpected token '<', \"<!DOCTYPE \"... is not valid JSON")

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "normal marketplace page"

    async def close(self) -> None:
        return None


class _FakeManager:
    def __init__(self, page) -> None:
        self._page = page
        self.lock = _FakeLock()

    async def acquire_page(self):
        return self._page


@pytest.mark.asyncio
async def test_olx_html_api_response_degrades_to_blocked_not_crash() -> None:
    db = _RecorderDB()
    scraper = OlxScraper(db=db, browser_manager=_FakeManager(_HtmlApiPage()))

    listings = await scraper.search("samsung s22 plus", {})

    assert listings == []
    statuses = [c[1] for c in db.calls]
    assert "ERROR" not in statuses, db.calls
    errors = " ".join(c[2] for c in db.calls)
    assert "SyntaxError" not in errors
    assert "non-json" in errors.lower() or "blocked" in errors.lower() or "bot" in errors.lower()


class _RedirectLoopPage:
    url = ""

    async def goto(self, url: str, **kwargs):
        raise RuntimeError(
            "Page.goto: net::ERR_TOO_MANY_REDIRECTS at https://www.facebook.com/marketplace/search/?query=samsung%20s22%20plus"
        )

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return ""

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_facebook_redirect_loop_records_blocked_with_retry() -> None:
    db = _RecorderDB()
    page = _RedirectLoopPage()
    scraper = FacebookScraper(db=db, browser_manager=_FakeManager(page))

    listings = await scraper.search("samsung s22 plus", {})

    assert listings == []
    errors = " ".join(c[2] for c in db.calls)
    assert "redirect" in errors.lower()
    assert "login" in errors.lower() or "re-login" in errors.lower() or "checkpoint" in errors.lower()


class _FlakyTokopediaPage:
    """First goto dies with HTTP/2 protocol error; retry succeeds."""

    def __init__(self) -> None:
        self.url = ""
        self.goto_calls = 0
        self.wait_untils: list[str] = []
        self._handlers: list = []

    def on(self, event: str, handler) -> None:
        if event == "response":
            self._handlers.append(handler)

    async def goto(self, url: str, **kwargs) -> None:
        self.goto_calls += 1
        self.wait_untils.append(str(kwargs.get("wait_until", "")))
        if self.goto_calls == 1:
            raise RuntimeError(
                "Page.goto: net::ERR_HTTP2_PROTOCOL_ERROR at https://www.tokopedia.com/search?q=samsung"
            )
        self.url = url

    async def evaluate(self, script: str, arg=None):
        return {
            "data": {
                "products": [
                    {
                        "id": "789",
                        "name": "Samsung S22 Plus 256GB",
                        "price": "Rp4.200.000",
                        "shop": {"name": "GadgetStore", "location": "Jakarta"},
                        "uri": "https://www.tokopedia.com/item/789",
                    }
                ]
            }
        }

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "normal marketplace page"

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_tokopedia_retries_http2_error_and_avoids_networkidle() -> None:
    db = _RecorderDB()
    page = _FlakyTokopediaPage()
    scraper = TokopediaScraper(db=db, browser_manager=_FakeManager(page))

    listings = await scraper.search("samsung s22 plus", {})

    assert len(listings) == 1
    assert page.goto_calls >= 2, "transient navigation error must be retried once"
    assert "networkidle" not in page.wait_untils
