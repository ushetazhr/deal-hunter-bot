"""Shopee scraper via network response interception.

Intercepts ``/api/v4/search/search_items`` JSON responses while the search
page loads, then normalises each item into a UnifiedListing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any
from urllib.parse import quote

from core.filters import extract_indonesian_price
from scrapers.base import AuthExpiredError, BaseScraper, UnifiedListing
from scrapers.browser_manager import BrowserManager

logger = logging.getLogger(__name__)

SEARCH_API_MARKER = "/api/v4/search/search_items"


class ShopeeScraper(BaseScraper):
    platform_name = "shopee"

    def __init__(
        self,
        db: Any = None,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(db)
        self.browser_manager = browser_manager or BrowserManager()

    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        url = (
            "https://shopee.co.id/search"
            f"?keyword={quote(keyword)}&sortBy=pop&order=desc"
        )
        captured: list[dict[str, Any]] = []

        async def on_response(response: Any) -> None:
            if SEARCH_API_MARKER not in response.url:
                return
            try:
                body = await response.body()
                payload = json.loads(body.decode("utf-8", errors="ignore"))
            except Exception:
                return
            if isinstance(payload, dict):
                captured.append(payload)

        async with self.browser_manager.lock:
            page = await self.browser_manager.acquire_page()
            page.on("response", on_response)
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(5)
                await BrowserManager.assert_not_login_wall(
                    page, "log in", "masuk", "sign in"
                )
            except AuthExpiredError as exc:
                await self.record_health("AUTH_EXPIRED", str(exc))
                raise
            except Exception as exc:
                logger.warning("Shopee search failed for %r: %s", keyword, exc)
                await self.record_health("ERROR", f"search failed: {exc}")
                return []
            finally:
                try:
                    page.remove_listener("response", on_response)
                except Exception:
                    pass
                await page.close()

        listings: list[UnifiedListing] = []
        for payload in captured:
            for item in self._extract_items(payload):
                listing = self._to_listing(item)
                if listing is not None:
                    listings.append(listing)

        await self.record_health("OK", "", items_found=len(listings))
        return listings

    @staticmethod
    def _extract_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
        data = payload.get("data") or {}
        if not isinstance(data, dict):
            return []
        items = data.get("items") or []
        results: list[dict[str, Any]] = []
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict):
                    item_basic = entry.get("item_basic") or entry
                    if isinstance(item_basic, dict):
                        results.append(item_basic)
        return results

    @staticmethod
    def _to_listing(item: dict[str, Any]) -> UnifiedListing | None:
        item_id = str(item.get("itemid") or item.get("item_id") or "").strip()
        shop_id = str(item.get("shopid") or item.get("shop_id") or "").strip()
        name = str(item.get("name") or item.get("title") or "").strip()
        if not item_id or not name:
            return None

        raw_price = item.get("price")
        price = 0
        if isinstance(raw_price, (int, float)):
            # Shopee API prices are stored in hundred-thousandths of rupiah.
            price = int(raw_price / 100000) if raw_price >= 100000 else int(raw_price)
        if price <= 0:
            price = extract_indonesian_price(str(raw_price or ""))
        if price <= 0:
            price = extract_indonesian_price(name)

        location = str(item.get("shop_location") or item.get("location") or "").strip()
        shop_name = str(item.get("shop_name") or item.get("username") or "").strip()
        url = (
            f"https://shopee.co.id/{slugify(name)}-i.{shop_id}.{item_id}"
            if shop_id
            else f"https://shopee.co.id/product/{item_id}"
        )
        return UnifiedListing(
            item_id=f"{shop_id}:{item_id}" if shop_id else item_id,
            platform="shopee",
            title=name,
            price=price,
            url=url,
            seller_name=shop_name,
            location=location,
            raw_description=str(item.get("description") or "").strip(),
        )


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "item"
