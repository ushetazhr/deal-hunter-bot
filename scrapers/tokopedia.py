"""Tokopedia scraper (public browser search, newest-first ordering).

Migrated from bare aiohttp: Tokopedia blocks plain HTTP clients with 403
anti-bot pages, so the JSON payload is captured from the network response
of the shared Playwright persistent context (scrapers/browser_manager.py).
Search pages are public — no account login is required.
Responses are parsed defensively so API shape changes degrade to an empty
result instead of a crash.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any
from urllib.parse import urlencode

from core.filters import extract_indonesian_price
from scrapers.base import AuthExpiredError, BaseScraper, UnifiedListing
from scrapers.browser_manager import BrowserManager

logger = logging.getLogger(__name__)

API_MARKER = "/search"
PAGE_SIZE = 30


class TokopediaScraper(BaseScraper):
    platform_name = "tokopedia"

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

        # ob=9 -> newest-first ordering used by the web UI.
        params = {
            "q": keyword,
            "page": "1",
            "per_page": str(PAGE_SIZE),
            "ob": "9",
            "source": "unification",
            "st": "product",
        }
        page_url = f"https://www.tokopedia.com/search?{urlencode(params)}"

        payload: Any = None
        listings: list[UnifiedListing] = []

        async with self.browser_manager.lock:
            page = await self.browser_manager.acquire_page()
            try:

                async def on_response(response) -> None:
                    nonlocal payload
                    resp_url = response.url or ""
                    if "tokopedia.com" in resp_url and "/search" in resp_url:
                        try:
                            data = await response.json()
                        except Exception:
                            return
                        if isinstance(data, dict) and (
                            "data" in data or "result" in data
                        ):
                            payload = data

                page.on("response", on_response)
                # domcontentloaded, not networkidle: the fulfil-then-stream
                # search page rarely goes fully idle, and a transient
                # ERR_HTTP2_PROTOCOL_ERROR should be retried once inline
                # instead of failing the whole scan cycle.
                try:
                    await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                except Exception as exc:  # noqa: BLE001 - transient nav error, retry once
                    if "ERR_HTTP2_PROTOCOL_ERROR" not in str(exc) and "ERR_" not in str(exc):
                        raise
                    logger.warning(
                        "Tokopedia navigation failed (%s); retrying once", exc
                    )
                    await asyncio.sleep(1)
                    await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(2)
                # Public search never needs an account: only treat a hard
                # login redirect as a wall, never the header "Masuk" link.
                await BrowserManager.assert_not_login_wall(page)

                if payload is None:
                    # Fallback: fetch through the authenticated page context.
                    payload = await page.evaluate(
                        """async (u) => {
                            const r = await fetch(u, {
                                credentials: 'include',
                                headers: {'Accept': 'application/json'}
                            });
                            return r.status === 200 ? await r.json() : null;
                        }""",
                        page_url,
                    )
            except AuthExpiredError as exc:
                await self.record_health("AUTH_EXPIRED", str(exc))
                raise
            except Exception as exc:
                logger.warning("Tokopedia search failed for %r: %s", keyword, exc)
                await self.record_health("ERROR", f"search failed: {exc}")
                return []
            finally:
                await page.close()

        products = self._extract_products(payload)
        for product in products:
            listing = self._to_listing(product)
            if listing is not None:
                listings.append(listing)

        await self.record_health("OK", "", items_found=len(listings))
        return listings

    @staticmethod
    def _extract_products(payload: Any) -> list[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        data = payload.get("data") or payload.get("result") or {}
        if not isinstance(data, dict):
            return []
        products = data.get("products") or data.get("items") or []
        if isinstance(products, list):
            return [p for p in products if isinstance(p, dict)]
        return []

    @staticmethod
    def _to_listing(product: dict[str, Any]) -> UnifiedListing | None:
        item_id = str(
            product.get("id") or product.get("product_id") or ""
        ).strip()
        title = str(product.get("name") or product.get("title") or "").strip()
        if not item_id or not title:
            return None

        raw_price = product.get("price") or product.get("priceFormatted") or ""
        price = 0
        if isinstance(raw_price, (int, float)):
            price = int(raw_price)
        elif isinstance(raw_price, str):
            price = extract_indonesian_price(raw_price)

        shop = product.get("shop") or {}
        location = ""
        if isinstance(shop, dict):
            location = str(shop.get("location") or "").strip()

        url = str(product.get("uri") or product.get("url") or "").strip()
        if not url and item_id:
            url = f"https://www.tokopedia.com/item/{item_id}"

        seller_name = ""
        if isinstance(shop, dict):
            seller_name = str(shop.get("name") or "").strip()

        return UnifiedListing(
            item_id=item_id,
            platform="tokopedia",
            title=title,
            price=price,
            url=url,
            seller_name=seller_name,
            location=location,
            raw_description=str(
                product.get("description") or product.get("content") or ""
            ).strip(),
            image_url=str(product.get("imageUrl") or product.get("image") or ""),
        )
