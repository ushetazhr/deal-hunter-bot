"""Threads recent-search scraper with caption price extraction."""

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
                    try:
                        text = (await article.inner_text()).strip()
                    except Exception:  # noqa: BLE001 - detached node mid-scan
                        logger.debug("Threads article %s skipped (detached)", index)
                        continue
                    if not text:
                        continue
                    price = extract_indonesian_price(text)
                    if price <= 0:
                        continue
                    author = ""
                    try:
                        author_handle = await article.query_selector("a[href^='/@']")
                        if author_handle is not None:
                            author = (
                                await author_handle.inner_text()
                            ).strip().lstrip("@")
                    except Exception:  # noqa: BLE001 - author is cosmetic
                        author = ""
                    post_url = ""
                    try:
                        link = await article.query_selector("a[href*='/post/']")
                        if link is not None:
                            href = await link.get_attribute("href") or ""
                            post_url = href.split("?")[0]
                    except Exception:  # noqa: BLE001 - url is cosmetic
                        post_url = ""
                    image_url = ""
                    try:
                        img = await article.query_selector("img")
                        if img is not None:
                            image_url = (
                                await img.get_attribute("src")
                                or await img.get_attribute("data-src")
                                or ""
                            )
                    except Exception:  # noqa: BLE001 - image is cosmetic
                        image_url = ""
                    try:
                        listing = self._article_to_listing(
                            index=index,
                            text=text,
                            author=author,
                            post_url=post_url,
                            image_url=image_url,
                        )
                    except Exception as exc:  # noqa: BLE001 - bad article data
                        logger.debug("Threads article %s skipped: %s", index, exc)
                        continue
                    if listing is not None:
                        listings.append(listing)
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
    def _article_to_listing(
        index: int,
        text: str,
        author: str = "",
        post_url: str = "",
        image_url: str = "",
    ) -> UnifiedListing | None:
        """Build a listing from one Threads article (pure, fuzz-testable).

        The first rendered line of a search article is usually the author
        handle, not the post itself (TESTER-08 F-04): pick the first
        non-handle line with real content as the title.
        """
        clean_text = html_lib.unescape(text or "")
        price = extract_indonesian_price(clean_text)
        if price <= 0:
            return None
        lines = [line.strip() for line in clean_text.splitlines() if line.strip()]
        author_clean = (author or "").strip().lstrip("@")
        title = ""
        for line in lines:
            bare = line.lstrip("@")
            if author_clean and bare.lower() == author_clean.lower():
                continue
            if line.startswith("@") and " " not in line:
                continue  # bare handle line, not post content
            if line.lower() in ("threads",):
                continue
            title = line
            break
        if not title:
            title = lines[0] if lines else clean_text[:120]
        item_id = ThreadsScraper._extract_post_id(post_url) or f"post-{index}"
        return UnifiedListing(
            item_id=item_id,
            platform="threads",
            title=title or clean_text[:120],
            price=price,
            url=post_url,
            seller_name=author_clean,
            location="",
            raw_description=clean_text,
            image_url=(image_url or "").strip(),
        )

    @staticmethod
    def _extract_post_id(url: str) -> str:
        match = re.search(r"/post/([^/?#]+)", url or "")
        return match.group(1) if match else ""
