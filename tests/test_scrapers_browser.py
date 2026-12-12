"""OLX/Tokopedia must run through BrowserManager, never bare aiohttp.

These tests inject a fake browser manager + fake page so the search flow
(navigate -> capture JSON network response -> parse listings) is exercised
without launching a real browser or touching the network.
"""

from __future__ import annotations

import pytest

from scrapers.olx import OlxScraper
from scrapers.tokopedia import TokopediaScraper


class FakeResponse:
    def __init__(self, payload: dict, url: str, status: int = 200) -> None:
        self._payload = payload
        self.status = status
        self.url = url

    async def json(self) -> dict:
        return self._payload


class FakePage:
    def __init__(self, payload: dict, response_url: str) -> None:
        self._payload = payload
        self._response_url = response_url
        self.url = ""
        self._handlers: list = []
        self.visited_url = ""

    def on(self, event: str, handler) -> None:
        if event == "response":
            self._handlers.append(handler)

    async def goto(self, url: str, **kwargs) -> None:
        self.visited_url = url
        self.url = url
        response = FakeResponse(self._payload, self._response_url)
        for handler in self._handlers:
            await handler(response)

    async def evaluate(self, script: str, arg=None) -> dict:
        return self._payload

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "normal marketplace page"

    async def close(self) -> None:
        return None


class FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self._page = page
        self.lock = FakeLock()

    async def acquire_page(self) -> FakePage:
        return self._page


OLX_PAYLOAD = {
    "status": 200,
    "data": [
        {
            "id": 123,
            "title": "ThinkPad T480 i5 RAM 16GB",
            "price": {"value": 2800000, "label": "Rp 2.800.000"},
            "seller": {"name": "TokoBarokah"},
            "location": {"name": "Purwokerto"},
            "url": "https://www.olx.co.id/item/123",
            "description": "Mulus nominus",
        }
    ],
}

TOKOPEDIA_PAYLOAD = {
    "data": {
        "products": [
            {
                "id": "456",
                "name": "ThinkPad X1 Carbon Gen 9",
                "price": "Rp3.500.000",
                "shop": {"name": "LaptopStore", "location": "Jakarta Utara"},
                "uri": "https://www.tokopedia.com/item/456",
                "description": "Second like new",
            }
        ]
    }
}


@pytest.mark.asyncio
async def test_olx_search_uses_browser_manager_and_parses_response() -> None:
    page = FakePage(
        OLX_PAYLOAD,
        "https://www.olx.co.id/api/relevance/v2/search?query=laptop",
    )
    manager = FakeBrowserManager(page)
    scraper = OlxScraper(db=None, browser_manager=manager)

    listings = await scraper.search("thinkpad t480", {})

    assert len(listings) == 1
    assert listings[0].platform == "olx"
    assert listings[0].item_id == "123"
    assert listings[0].title == "ThinkPad T480 i5 RAM 16GB"
    assert listings[0].price == 2800000
    assert "olx.co.id" in page.visited_url


@pytest.mark.asyncio
async def test_tokopedia_search_uses_browser_manager_and_parses_response() -> None:
    page = FakePage(
        TOKOPEDIA_PAYLOAD,
        "https://www.tokopedia.com/search?q=thinkpad",
    )
    manager = FakeBrowserManager(page)
    scraper = TokopediaScraper(db=None, browser_manager=manager)

    listings = await scraper.search("thinkpad x1 carbon", {})

    assert len(listings) == 1
    assert listings[0].platform == "tokopedia"
    assert listings[0].item_id == "456"
    assert listings[0].title == "ThinkPad X1 Carbon Gen 9"
    assert listings[0].price == 3500000
    assert "tokopedia.com" in page.visited_url


def test_olx_scraper_does_not_use_aiohttp() -> None:
    import scrapers.olx as module

    assert not hasattr(module, "aiohttp"), "olx.py must not use bare aiohttp"


def test_tokopedia_scraper_does_not_use_aiohttp() -> None:
    import scrapers.tokopedia as module

    assert not hasattr(module, "aiohttp"), "tokopedia.py must not use bare aiohttp"
