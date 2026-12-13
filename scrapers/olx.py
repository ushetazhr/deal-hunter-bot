"""OLX Indonesia scraper (public browser search, newest first).

Migrated from bare aiohttp: OLX serves an anti-bot HTML page to plain HTTP
clients, so the JSON payload is captured from the network response of the
shared Playwright persistent context (see scrapers/browser_manager.py).
Search pages are public — no account login is required.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any
from urllib.parse import quote_plus, urlencode

from core.filters import extract_indonesian_price
from scrapers.base import AuthExpiredError, BaseScraper, UnifiedListing
from scrapers.browser_manager import BrowserManager

logger = logging.getLogger(__name__)

API_MARKER = "/api/relevance/v2/search"
PAGE_SIZE = 30


class OlxScraper(BaseScraper):
    platform_name = "olx"

    def __init__(
        self,
        db: Any = None,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(db)
        self.browser_manager = browser_manager or BrowserManager()
        self.timeout = 30.0

    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        await asyncio.sleep(random.uniform(0.5, 2.0))

        params = {
            "query": keyword,
            "category": "197",
            "size": str(PAGE_SIZE),
            "page": "1",
            "sort": "created_at_desc",
        }
        page_url = f"https://www.olx.co.id/items/q-{quote_plus(keyword)}"
        api_url = f"https://www.olx.co.id{API_MARKER}?{urlencode(params)}"

        payload: Any = None
        listings: list[UnifiedListing] = []

        async with self.browser_manager.lock:
            page = await self.browser_manager.acquire_page()
            try:

                async def on_response(response) -> None:
                    nonlocal payload
                    if API_MARKER in (response.url or ""):
                        try:
                            payload = await response.json()
                        except Exception:
                            payload = None

                page.on("response", on_response)
                await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(2)
                # Public search never needs an account: only treat a hard
                # login redirect as a wall, never the header "Masuk" link.
                await BrowserManager.assert_not_login_wall(page)

                if payload is None:
                    # Fallback: fetch through the authenticated page context.
                    # r.json() on an anti-bot HTML page ("<!DOCTYPE ...")
                    # throws a raw SyntaxError; degrade to a blocked state
                    # with a clear reason instead of crashing the search.
                    try:
                        payload = await page.evaluate(
                            """async (u) => {
                                const r = await fetch(u, {credentials: 'include'});
                                return r.status === 200 ? await r.json() : null;
                            }""",
                            api_url,
                        )
                    except Exception as exc:  # noqa: BLE001 - HTML anti-bot page
                        logger.warning(
                            "OLX API fallback returned non-JSON (bot wall?) for %r: %s",
                            keyword,
                            exc,
                        )
                        await self.record_health(
                            "BLOCKED",
                            "OLX API returned non-JSON (possible bot wall/challenge)",
                        )
                        return []
                    if payload is None:
                        await self.record_health(
                            "BLOCKED",
                            "OLX API returned non-JSON (possible bot wall/challenge)",
                        )
                        return []
            except AuthExpiredError as exc:
                await self.record_health("AUTH_EXPIRED", str(exc))
                raise
            except Exception as exc:
                logger.warning("OLX search failed for %r: %s", keyword, exc)
                await self.record_health("ERROR", f"search failed: {exc}")
                return []
            finally:
                await page.close()

        items = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            items = []
        for item in items:
            if not isinstance(item, dict):
                continue
            listing = self._to_listing(item)
            if listing is not None:
                listings.append(listing)

        await self.record_health("OK", "", items_found=len(listings))
        return listings

    @staticmethod
    def _to_listing(item: dict[str, Any]) -> UnifiedListing | None:
        item_id = str(item.get("id") or item.get("itemId") or "").strip()
        title = str(item.get("title") or item.get("subject") or "").strip()
        if not item_id or not title:
            return None

        raw_price = item.get("price")
        price = 0
        if isinstance(raw_price, (int, float)):
            price = int(raw_price)
        elif isinstance(raw_price, dict):
            value = raw_price.get("value") or raw_price.get("amount")
            if isinstance(value, (int, float)):
                price = int(value)
        if price <= 0:
            price = extract_indonesian_price(str(raw_price or ""))

        seller = item.get("seller") or item.get("user") or {}
        seller_name = ""
        if isinstance(seller, dict):
            seller_name = str(
                seller.get("name") or seller.get("sellerName") or ""
            ).strip()

        location = item.get("location") or item.get("locationName") or ""
        if isinstance(location, dict):
            location = (
                location.get("name")
                or location.get("city")
                or location.get("label")
                or ""
            )

        url = str(item.get("url") or item.get("shareUrl") or "").strip()
        if not url:
            url = f"https://www.olx.co.id/item/{item_id}"

        description = str(
            item.get("description") or item.get("body") or ""
        ).strip()

        return UnifiedListing(
            item_id=item_id,
            platform="olx",
            title=title,
            price=price,
            url=url,
            seller_name=seller_name,
            location=str(location).strip(),
            raw_description=description,
            image_url=str(item.get("imageUrl") or item.get("image") or ""),
        )
