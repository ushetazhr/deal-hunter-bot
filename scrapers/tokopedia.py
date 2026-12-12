"""Tokopedia scraper (search API with newest-first ordering).

Tokopedia's public search API blocks plain HTTP clients with 403s in many
cases, so this scraper uses the internal search endpoint with realistic
browser headers and a 15s timeout. Responses are parsed defensively so API
shape changes degrade to an empty result instead of a crash.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

from core.filters import extract_indonesian_price
from scrapers.base import BaseScraper, UnifiedListing, browser_headers

logger = logging.getLogger(__name__)

API_URL = "https://www.tokopedia.com/search"
PAGE_SIZE = 30


class TokopediaScraper(BaseScraper):
    platform_name = "tokopedia"

    def __init__(self, db: Any = None, timeout: float = 15.0) -> None:
        super().__init__(db)
        self.timeout = timeout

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
        url = f"{API_URL}?{urlencode(params)}"
        headers = browser_headers()
        headers["Referer"] = (
            f"https://www.tokopedia.com/search?q={quote(keyword)}"
        )
        headers["Accept"] = "application/json, text/plain, */*"

        try:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            async with aiohttp.ClientSession(
                timeout=timeout, headers=headers
            ) as session:
                async with session.get(url) as response:
                    if response.status in (401, 403, 429):
                        logger.warning(
                            "Tokopedia blocked (HTTP %s) for %r",
                            response.status,
                            keyword,
                        )
                        await self.record_health(
                            "ERROR", f"HTTP {response.status} from search endpoint"
                        )
                        return []
                    response.raise_for_status()
                    payload = await response.json(content_type=None)
        except Exception as exc:
            logger.warning("Tokopedia search failed for %r: %s", keyword, exc)
            await self.record_health("ERROR", f"search failed: {exc}")
            return []

        listings: list[UnifiedListing] = []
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
