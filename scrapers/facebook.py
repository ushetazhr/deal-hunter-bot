"""Facebook Marketplace scraper (persistent profile, newest first)."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import quote

from core.filters import extract_indonesian_price
from scrapers.base import AuthExpiredError, BaseScraper, UnifiedListing
from scrapers.browser_manager import BrowserManager

logger = logging.getLogger(__name__)


class FacebookScraper(BaseScraper):
    platform_name = "facebook"

    def __init__(
        self,
        db: Any = None,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(db)
        self.browser_manager = browser_manager or BrowserManager()

    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        url = (
            "https://www.facebook.com/marketplace/search/"
            f"?query={quote(keyword)}&sort=creation_time_descend"
        )
        listings: list[UnifiedListing] = []

        async with self.browser_manager.lock:
            page = await self.browser_manager.acquire_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(3)
                await BrowserManager.assert_not_login_wall(
                    page, "log in", "sign up", "masuk"
                )

                cards = await page.query_selector_all(
                    'a[href*="/marketplace/item/"]'
                )
                seen: set[str] = set()
                for card in cards:
                    href = await card.get_attribute("href") or ""
                    match = re.search(r"/marketplace/item/(\d+)", href)
                    if not match:
                        continue
                    item_id = match.group(1)
                    if item_id in seen:
                        continue
                    seen.add(item_id)
                    text = (await card.inner_text()).strip()
                    if not text:
                        continue
                    listing_url = href.split("?")[0]
                    listings.append(
                        self._card_to_listing(item_id, listing_url, text)
                    )
            except AuthExpiredError as exc:
                await self.record_health("AUTH_EXPIRED", str(exc))
                raise
            except Exception as exc:
                logger.warning("Facebook search failed for %r: %s", keyword, exc)
                await self.record_health("ERROR", f"search failed: {exc}")
                return []
            finally:
                await page.close()

        await self.record_health("OK", "", items_found=len(listings))
        return listings

    @staticmethod
    def _card_to_listing(item_id: str, url: str, text: str) -> UnifiedListing:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        title = lines[-1] if len(lines) > 1 else (lines[0] if lines else "")
        price = extract_indonesian_price(text)
        location = lines[1] if len(lines) > 2 else ""
        return UnifiedListing(
            item_id=item_id,
            platform="facebook",
            title=title or text,
            price=price,
            url=url,
            seller_name="",
            location=location,
            raw_description=text,
        )
