"""OLX Indonesia scraper (fast REST API, newest first)."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any
from urllib.parse import quote_plus

import aiohttp

from core.filters import extract_indonesian_price
from scrapers.base import BaseScraper, UnifiedListing, browser_headers

logger = logging.getLogger(__name__)

API_URL = "https://www.olx.co.id/api/relevance/v2/search"
PAGE_SIZE = 30


class OlxScraper(BaseScraper):
    platform_name = "olx"

    def __init__(self, db: Any = None, timeout: float = 15.0) -> None:
        super().__init__(db)
        self.timeout = timeout

    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        jitter = random.uniform(0.5, 2.0)
        await asyncio.sleep(jitter)

        params = {
            "query": keyword,
            "category": "197",
            "size": str(PAGE_SIZE),
            "page": "1",
            "sort": "created_at_desc",
        }
        url = f"{API_URL}?{__import__('urllib.parse', fromlist=['urlencode']).urlencode(params)}"
        headers = browser_headers()
        headers["Referer"] = (
            f"https://www.olx.co.id/items/q-{quote_plus(keyword)}"
        )

        try:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            async with aiohttp.ClientSession(
                timeout=timeout, headers=headers
            ) as session:
                async with session.get(url) as response:
                    response.raise_for_status()
                    payload = await response.json(content_type=None)
        except Exception as exc:
            logger.warning("OLX search failed for %r: %s", keyword, exc)
            await self.record_health("ERROR", f"search failed: {exc}")
            return []

        listings: list[UnifiedListing] = []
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
