"""Facebook Marketplace scraper (persistent profile, newest first)."""

from __future__ import annotations

import asyncio
import html as html_lib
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
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                except Exception as exc:  # noqa: BLE001 - redirect loop / checkpoint
                    if "ERR_TOO_MANY_REDIRECTS" in str(exc):
                        # Marketplace bouncing login<->search almost always
                        # means the persistent profile session expired.
                        # Retry once, then report BLOCKED with an actionable
                        # reason instead of a raw Playwright crash.
                        logger.warning(
                            "Facebook redirect loop for %r; retrying once: %s",
                            keyword,
                            exc,
                        )
                        await asyncio.sleep(2)
                        try:
                            await page.goto(
                                url, wait_until="domcontentloaded", timeout=60000
                            )
                        except Exception as retry_exc:  # noqa: BLE001
                            await self.record_health(
                                "BLOCKED",
                                "Facebook redirect loop (ERR_TOO_MANY_REDIRECTS) - "
                                "session likely expired/checkpoint; re-login "
                                f"profile meta_session required: {retry_exc}",
                            )
                            return []
                    else:
                        raise
                await asyncio.sleep(3)
                await BrowserManager.assert_not_login_wall(
                    page, "log in", "sign up", "masuk"
                )

                cards = await page.query_selector_all(
                    'a[href*="/marketplace/item/"]'
                )
                seen: set[str] = set()
                for card in cards:
                    try:
                        href = await card.get_attribute("href") or ""
                    except Exception:  # noqa: BLE001 - detached node mid-scan
                        continue
                    match = re.search(r"/marketplace/item/(\d+)", href)
                    if not match:
                        continue
                    item_id = match.group(1)
                    if item_id in seen:
                        continue
                    seen.add(item_id)
                    try:
                        text = (await card.inner_text()).strip()
                    except Exception:  # noqa: BLE001 - one stale card must not kill the batch
                        logger.debug("Facebook card %s skipped (detached)", item_id)
                        continue
                    if not text:
                        continue
                    listing_url = href.split("?")[0]
                    image_url = ""
                    try:
                        img = await card.query_selector("img")
                        if img is not None:
                            image_url = (
                                await img.get_attribute("src")
                                or await img.get_attribute("data-src")
                                or ""
                            )
                    except Exception:  # noqa: BLE001 - image is cosmetic
                        image_url = ""
                    try:
                        listings.append(
                            self._card_to_listing(item_id, listing_url, text, image_url)
                        )
                    except Exception as exc:  # noqa: BLE001 - bad card data
                        logger.debug("Facebook card %s skipped: %s", item_id, exc)
                        continue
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
    def _card_to_listing(
        item_id: str, url: str, text: str, image_url: str = ""
    ) -> UnifiedListing:
        raw_lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        lines = [html_lib.unescape(line) for line in raw_lines]
        clean_text = html_lib.unescape(text or "")
        # Marketplace card inner_text order is price / title / ... / location
        # (TESTER-08 F-03): the old lines[-1]/lines[1] mapping rotated title
        # and location. Pick the price-shaped line out, then take the first
        # remaining line as the title and the last as the location.
        price_lines = [
            line for line in lines if extract_indonesian_price(line) > 0
        ]
        content = [line for line in lines if line not in price_lines]
        title = content[0] if content else (lines[0] if lines else "")
        location = content[-1] if len(content) > 1 else ""
        if location == title:
            location = ""
        price = extract_indonesian_price(clean_text)
        return UnifiedListing(
            item_id=item_id,
            platform="facebook",
            title=title or clean_text,
            price=price,
            url=url,
            seller_name="",
            location=location,
            raw_description=clean_text,
            image_url=(image_url or "").strip(),
        )
