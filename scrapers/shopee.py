"""Shopee scraper via network response interception.

Intercepts ``/api/v4/search/search_items`` JSON responses while the search
page loads, then normalises each item into a UnifiedListing.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import logging
import math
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
        seen_keys: set[str] = set()
        for payload in captured:
            for item in self._extract_items(payload):
                try:
                    listing = self._to_listing(item)
                except Exception as exc:  # noqa: BLE001 - one poison item must not kill the batch
                    logger.debug("Shopee item skipped (bad data): %s", exc)
                    continue
                if listing is None or listing.unique_key in seen_keys:
                    continue
                seen_keys.add(listing.unique_key)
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
        raw_item_id = item.get("itemid", item.get("item_id", ""))
        item_id = str(raw_item_id).strip() if raw_item_id is not None else ""
        raw_shop_id = item.get("shopid", item.get("shop_id", ""))
        shop_id = str(raw_shop_id).strip() if raw_shop_id is not None else ""
        name_raw = item.get("name") or item.get("title") or ""
        name = html_lib.unescape(str(name_raw)).strip() if isinstance(name_raw, str) else ""
        if not item_id or not name:
            return None

        raw_price = item.get("price")
        price = 0
        numeric: float | None = None
        if isinstance(raw_price, bool):
            numeric = None  # True/False are ints in Python but never a price
        elif isinstance(raw_price, (int, float)):
            if isinstance(raw_price, float) and not math.isfinite(raw_price):
                return None  # NaN/Infinity from a corrupt payload: skip item
            try:
                numeric = float(raw_price)
            except OverflowError:  # int too large for float, e.g. 10**400
                return None  # absurd magnitude = corrupt data, skip item
        elif isinstance(raw_price, str) and raw_price.strip().isdigit():
            try:
                numeric = float(raw_price.strip())
            except (TypeError, ValueError, OverflowError):
                numeric = None
        if numeric is not None:
            if numeric < 0:
                numeric = None  # negative "price" is corrupt data, not a deal
            elif numeric >= 100_000 * 100_000:
                # Shopee API stores rupiah x 100000; values at/above this
                # band are unambiguously scaled. Below it, treat as raw
                # rupiah — no discontinuity at exactly 100000 (F-05).
                numeric = numeric / 100_000
            if numeric is not None:
                try:
                    price = int(numeric)
                except (OverflowError, ValueError):
                    return None
        if price <= 0 and not (isinstance(raw_price, (int, float)) and raw_price < 0):
            # Negative numeric price = corrupt payload; never re-extract its
            # digits as a positive price (TESTER-08 F-05).
            price = extract_indonesian_price(str(raw_price or ""))
        if price <= 0:
            price = extract_indonesian_price(name)

        location_raw = item.get("shop_location") or item.get("location") or ""
        location = (
            html_lib.unescape(location_raw).strip()
            if isinstance(location_raw, str)
            else ""
        )
        shop_name_raw = item.get("shop_name") or item.get("username") or ""
        shop_name = (
            html_lib.unescape(shop_name_raw).strip()
            if isinstance(shop_name_raw, str)
            else ""
        )
        image_raw: Any = (
            item.get("image") or item.get("image_url") or item.get("imageUrl") or ""
        )
        image_hash = image_raw.strip() if isinstance(image_raw, str) else ""
        lowered = image_hash.lower()
        if lowered.startswith("http://") or lowered.startswith("https://"):
            image_url = image_hash
        elif image_hash.startswith("//"):
            image_url = f"https:{image_hash}"
        elif image_hash:
            image_url = f"https://cf.shopee.co.id/file/{image_hash}"
        else:
            image_url = ""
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
            image_url=image_url,
        )


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "item"
