"""Shared scraper contract: base class and unified listing model."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class UnifiedListing:
    """Normalised representation of a marketplace listing."""

    item_id: str
    platform: str
    title: str
    price: int = 0
    url: str = ""
    seller_name: str = ""
    location: str = ""
    raw_description: str = ""
    image_url: str = ""
    created_at: str = ""

    @property
    def unique_key(self) -> str:
        return f"{self.platform}:{self.item_id}"

    @property
    def seller_key(self) -> str:
        return f"{self.platform}:{self.seller_name.strip().lower()}"


class AuthExpiredError(RuntimeError):
    """Raised when a browser scraper hits a login wall or checkpoint."""


class BaseScraper(ABC):
    """Contract every marketplace scraper must implement."""

    platform_name: str = "base"

    def __init__(self, db: Any = None) -> None:
        self.db = db

    @abstractmethod
    async def search(self, keyword: str, rule: dict) -> list[UnifiedListing]:
        """Return newest-first listings matching ``keyword`` for ``rule``."""
        raise NotImplementedError

    async def record_health(
        self,
        status: str,
        error: str = "",
        *,
        items_found: int = 0,
    ) -> None:
        """Persist worker status for /status and auth-expiry monitoring."""
        if self.db is None:
            return
        try:
            await self.db.update_worker_health(
                self.platform_name, status, error, items_found
            )
        except Exception:  # Health reporting must never break scanning.
            pass


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "unknown"


def browser_headers() -> dict[str, str]:
    """Realistic desktop browser headers for API scrapers."""
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept": (
            "application/json, text/plain, */*"
        ),
        "Cache-Control": "no-cache",
    }
