"""Threads recent-search scraper with caption price extraction."""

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


class ThreadsScraper(BaseScraper):
    platform_name = "threads"

    def __init__(
        self,
        db: Any = None,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(db)
        self.browser_manager = browser_manager or BrowserManager()

    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        url = f"https://www.threads.net/search?q={quote(keyword)}&serp_type=default"
        listings: list[UnifiedListing] = []

        async with self.browser_manager.lock:
            page = await self.browser_manager.acquire_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(3)
                await BrowserManager.assert_not_login_wall(
                    page, "log in", "sign up", "masuk"
                )

                articles = await page.query_selector_all("article")
                for index, article in enumerate(articles):
                    text = (await article.inner_text()).strip()
                    if not text:
                        continue
                    price = extract_indonesian_price(text)
                    if price <= 0:
                        continue
                    author = ""
                    author_handle = await article.query_selector("a[href^='/@']")
                    if author_handle is not None:
                        author = (
                            await author_handle.inner_text()
                        ).strip().lstrip("@")
                    link = await article.query_selector("a[href*='/post/']")
                    post_url = ""
                    if link is not None:
                        href = await link.get_attribute("href") or ""
                        post_url = href.split("?")[0]
                    first_line = text.splitlines()[0].strip() if text else ""
                    item_id = self._extract_post_id(post_url) or f"post-{index}"
                    listings.append(
                        UnifiedListing(
                            item_id=item_id,
                            platform="threads",
                            title=first_line or text[:120],
                            price=price,
                            url=post_url,
                            seller_name=author,
                            location="",
                            raw_description=text,
                        )
                    )
            except AuthExpiredError as exc:
                await self.record_health("AUTH_EXPIRED", str(exc))
                raise
            except Exception as exc:
                logger.warning("Threads search failed for %r: %s", keyword, exc)
                await self.record_health("ERROR", f"search failed: {exc}")
                return []
            finally:
                await page.close()

        await self.record_health("OK", "", items_found=len(listings))
        return listings

    @staticmethod
    def _extract_post_id(url: str) -> str:
        match = re.search(r"/post/([^/?#]+)", url or "")
        return match.group(1) if match else ""
