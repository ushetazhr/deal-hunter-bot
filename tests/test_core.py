"""Unit tests for deal-hunter-bot core modules.

Covers Indonesian price parsing, the 4-stage listing filter, SQLite CRUD,
deduplication, blocked sellers, worker health, and the dual-file logger.
No network or Telegram credentials are required.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.database import Database
from core.filters import evaluate_listing, extract_indonesian_price
from core.logger import DealLogger
from scrapers.base import UnifiedListing
from scrapers.olx import OlxScraper
from scrapers.tokopedia import TokopediaScraper


def make_listing(**kwargs) -> UnifiedListing:
    data = dict(
        item_id="123",
        platform="olx",
        title="Samsung S22 Plus 256GB mulus",
        price=1850000,
        url="https://example.com/item/123",
        seller_name="TokoBarokah",
        location="Jakarta",
        raw_description="Samsung S22 Plus mulus, garansi resmi, no minus",
    )
    data.update(kwargs)
    return UnifiedListing(**data)


def base_rule(**overrides) -> dict:
    rule = {
        "id": 1,
        "name": "Samsung S22+ Under 2Jt",
        "keywords": ["samsung s22+", "samsung s22 plus"],
        "min_price": 800000,
        "max_price": 2000000,
        "blacklist": [
            "case",
            "casing",
            "tempered",
            "anti gores",
            "box",
            "dus",
            "minus",
            "matot",
            "lcd",
            "greenline",
            "shadow",
            "kanibalan",
            "tukar tambah",
        ],
        "platforms": ["olx"],
    }
    rule.update(overrides)
    return rule


# ---------------------------------------------------------------------------
# Price parser
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rp 1.850.000", 1850000),
        ("Rp1,850,000", 1850000),
        ("1850000", 1850000),
        ("1.85jt", 1850000),
        ("1,9 juta", 1900000),
        ("1850k", 1850000),
        ("1.750rb", 1750000),
        ("1,8 jt", 1800000),
        ("Samsung S22 Plus 1.85jt nego tipis", 1850000),
        ("Harga Rp2.000.000 nett", 2000000),
        ("750rb aja bang", 750000),
        ("2 juta pas", 2000000),
    ],
)
def test_extract_indonesian_price_valid(text: str, expected: int) -> None:
    assert extract_indonesian_price(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Hubungi penjual, harga nego",
        "Samsung S24 Ultra 12/512",
        "RAM 8/128 GB, COD Jakarta",
    ],
)
def test_extract_indonesian_price_no_valid_price(text: str) -> None:
    assert extract_indonesian_price(text) == 0


# ---------------------------------------------------------------------------
# Listing filter (4 stages)
# ---------------------------------------------------------------------------


def test_evaluate_listing_accepts_good_listing() -> None:
    # Description deliberately avoids every blacklist word ("minus" included).
    listing = make_listing(
        raw_description="Samsung S22 Plus mulus, garansi resmi, fullset",
        title="Samsung S22 Plus 256GB",
    )
    assert evaluate_listing(listing, base_rule(), set()) is True


def test_evaluate_listing_rejects_blocked_seller() -> None:
    assert evaluate_listing(make_listing(), base_rule(), {"olx:tokobarokah"}) is False
    assert evaluate_listing(make_listing(), base_rule(), {"tokobarokah"}) is False


def test_evaluate_listing_rejects_keyword_mismatch() -> None:
    listing = make_listing(title="iPhone 13 128GB", raw_description="iPhone 13 mulus")
    assert evaluate_listing(listing, base_rule(), set()) is False


def test_evaluate_listing_rejects_price_outside_range() -> None:
    assert evaluate_listing(make_listing(price=500000), base_rule(), set()) is False
    assert evaluate_listing(make_listing(price=2500000), base_rule(), set()) is False


def test_evaluate_listing_rejects_zero_price() -> None:
    assert evaluate_listing(make_listing(price=0), base_rule(), set()) is False


def test_evaluate_listing_rejects_blacklist_in_title() -> None:
    listing = make_listing(title="Samsung S22 Plus case dan tempered glass")
    assert evaluate_listing(listing, base_rule(), set()) is False


def test_evaluate_listing_rejects_blacklist_in_description() -> None:
    listing = make_listing(
        title="Samsung S22 Plus 256GB",
        raw_description="Kondisi minus LCD greenline, apa adanya",
    )
    assert evaluate_listing(listing, base_rule(), set()) is False


def test_evaluate_listing_is_case_insensitive() -> None:
    listing = make_listing(
        title="SAMSUNG S22 PLUS 256GB",
        raw_description="MULUS GARANSI RESMI",
    )
    assert evaluate_listing(listing, base_rule(), set()) is True


def test_evaluate_listing_accepts_json_string_fields() -> None:
    import json

    rule = base_rule(
        keywords=json.dumps(["samsung s22 plus"]),
        blacklist=json.dumps(["case"]),
    )
    listing = make_listing(title="Samsung S22 Plus", raw_description="mulus")
    assert evaluate_listing(listing, rule, set()) is True


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


@pytest.fixture()
async def db(tmp_path):
    database = Database(tmp_path / "test.db")
    await database.init()
    yield database
    await database.close()


@pytest.mark.asyncio
async def test_database_seeds_default_rule(db: Database) -> None:
    rules = await db.list_rules()
    assert len(rules) == 1
    assert rules[0]["name"] == "Samsung S22+ Under 2Jt"
    assert rules[0]["keywords"] == ["samsung s22+", "samsung s22 plus"]
    assert rules[0]["min_price"] == 800000
    assert rules[0]["max_price"] == 2000000
    assert "case" in rules[0]["blacklist"]
    assert rules[0]["platforms"] == [
        "olx",
        "tokopedia",
        "facebook",
        "threads",
        "shopee",
    ]


@pytest.mark.asyncio
async def test_database_rule_crud_lifecycle(db: Database) -> None:
    rule_id = await db.add_rule(
        "iPhone 13 Under 5Jt",
        ["iphone 13"],
        3000000,
        5000000,
        ["case"],
        ["olx", "shopee"],
    )
    assert rule_id > 0

    fetched = await db.get_rule(rule_id)
    assert fetched is not None
    assert fetched["name"] == "iPhone 13 Under 5Jt"
    assert fetched["is_active"] == 1

    await db.set_rule_active(rule_id, False)
    fetched = await db.get_rule(rule_id)
    assert fetched is not None
    assert fetched["is_active"] == 0

    active_names = [r["name"] for r in await db.list_rules(active_only=True)]
    assert "iPhone 13 Under 5Jt" not in active_names

    await db.set_rule_active(rule_id, True)
    assert await db.delete_rule(rule_id) is True
    assert await db.get_rule(rule_id) is None


@pytest.mark.asyncio
async def test_database_append_blacklist(db: Database) -> None:
    rules = await db.list_rules()
    seed_id = rules[0]["id"]

    updated = await db.append_blacklist_to_active_rules(["NewWord", "case", "refurb"])
    assert updated >= 1

    rule = await db.get_rule(seed_id)
    assert rule is not None
    assert "newword" in rule["blacklist"]
    assert rule["blacklist"].count("case") == 1
    assert "refurb" in rule["blacklist"]


@pytest.mark.asyncio
async def test_database_deduplication(db: Database) -> None:
    listing = make_listing()
    rule = base_rule()

    assert await db.add_listing(listing, rule) is True
    # Same platform:item_id must be deduplicated.
    assert await db.add_listing(listing, rule) is False
    assert await db.listing_exists(listing.unique_key) is True

    recent = await db.get_recent_listings()
    assert len(recent) == 1
    assert recent[0]["unique_key"] == "olx:123"


@pytest.mark.asyncio
async def test_database_blocked_seller_integration(db: Database) -> None:
    await db.block_seller("olx", "TokoBarokah", "scam test")
    keys = await db.get_blocked_seller_keys()
    assert "olx:tokobarokah" in keys

    listing = make_listing(
        title="Samsung S22 Plus 256GB",
        raw_description="mulus garansi resmi",
    )
    assert evaluate_listing(listing, base_rule(), keys) is False


@pytest.mark.asyncio
async def test_database_worker_health_upsert(db: Database) -> None:
    await db.update_worker_health("olx", "OK", "", 3)
    await db.update_worker_health("olx", "OK", "", 2)
    await db.update_worker_health("shopee", "AUTH_EXPIRED", "login wall", 0)

    health = {row["platform"]: row for row in await db.get_worker_health()}
    assert health["olx"]["status"] == "OK"
    assert health["olx"]["items_found_total"] == 5
    assert health["olx"]["last_run_at"]
    assert health["shopee"]["status"] == "AUTH_EXPIRED"
    assert health["shopee"]["last_error"] == "login wall"


@pytest.mark.asyncio
async def test_database_recent_listings_platform_filter(db: Database) -> None:
    await db.add_listing(make_listing(item_id="1", platform="olx"), base_rule())
    await db.add_listing(
        make_listing(item_id="2", platform="shopee"), base_rule()
    )

    shopee_only = await db.get_recent_listings(platform="shopee")
    assert len(shopee_only) == 1
    assert shopee_only[0]["platform"] == "shopee"

    stats = await db.get_stats()
    assert stats["total_listings"] == 2
    assert stats["active_rules"] >= 1


# ---------------------------------------------------------------------------
# Logger
# ---------------------------------------------------------------------------


def test_deal_logger_writes_daily_log_and_csv(tmp_path) -> None:
    log_dir = tmp_path / "logs"
    deal_logger = DealLogger(log_dir)
    listing = make_listing()

    deal_logger.log_discovery(listing, "Samsung S22+ Under 2Jt")
    deal_logger.log_discovery(listing, "Samsung S22+ Under 2Jt")

    daily_logs = sorted(log_dir.glob("new_listings_*.log"))
    assert len(daily_logs) == 1
    daily_text = daily_logs[0].read_text(encoding="utf-8")
    assert "Samsung S22 Plus 256GB mulus" in daily_text
    assert "Rp1.850.000" in daily_text

    csv_path = log_dir / "all_discoveries.csv"
    assert csv_path.exists()
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert rows[0]["platform"] == "olx"
    assert rows[0]["title"] == "Samsung S22 Plus 256GB mulus"
    assert rows[0]["price"] == "1850000"
    assert rows[0]["seller_name"] == "TokoBarokah"
    assert rows[0]["unique_key"] == "olx:123"


# ---------------------------------------------------------------------------
# OLX / Tokopedia parsing + public (no-login) browser search
# ---------------------------------------------------------------------------


def test_olx_to_listing_parses_price_dict_and_fields() -> None:
    listing = OlxScraper._to_listing(
        {
            "id": 987,
            "title": "ThinkPad T480 i5 RAM 16GB SSD 512",
            "price": {"value": 2750000},
            "seller": {"name": "TokoSejuk"},
            "location": {"name": "Purwokerto"},
            "url": "https://www.olx.co.id/item/987",
            "description": "Mulus, semua normal",
        }
    )

    assert listing is not None
    assert listing.platform == "olx"
    assert listing.item_id == "987"
    assert listing.title == "ThinkPad T480 i5 RAM 16GB SSD 512"
    assert listing.price == 2750000
    assert listing.seller_name == "TokoSejuk"
    assert listing.location == "Purwokerto"
    assert listing.url == "https://www.olx.co.id/item/987"
    assert listing.unique_key == "olx:987"


def test_olx_to_listing_parses_string_price_and_rejects_incomplete() -> None:
    listing = OlxScraper._to_listing(
        {"id": "988", "title": "Lenovo X280", "price": "Rp 2.100.000"}
    )
    assert listing is not None
    assert listing.price == 2100000
    assert listing.url == "https://www.olx.co.id/item/988"

    assert OlxScraper._to_listing({"title": "no id"}) is None
    assert OlxScraper._to_listing({"id": "1"}) is None


def test_tokopedia_to_listing_parses_string_price_and_fields() -> None:
    listing = TokopediaScraper._to_listing(
        {
            "id": "555",
            "name": "ThinkPad X280 i5 RAM 8GB",
            "price": "Rp2.100.000",
            "shop": {"name": "LaptopMurah", "location": "Jakarta Utara"},
            "uri": "https://www.tokopedia.com/shop/item/555",
            "description": "Second, baterai sehat",
        }
    )

    assert listing is not None
    assert listing.platform == "tokopedia"
    assert listing.item_id == "555"
    assert listing.title == "ThinkPad X280 i5 RAM 8GB"
    assert listing.price == 2100000
    assert listing.seller_name == "LaptopMurah"
    assert listing.location == "Jakarta Utara"
    assert listing.unique_key == "tokopedia:555"


def test_tokopedia_extract_products_handles_empty_payloads() -> None:
    assert TokopediaScraper._extract_products(None) == []
    assert TokopediaScraper._extract_products({}) == []
    assert TokopediaScraper._extract_products({"data": None}) == []
    assert TokopediaScraper._extract_products({"data": {"products": "x"}}) == []


class _FakeResponse:
    def __init__(self, payload: dict, url: str) -> None:
        self._payload = payload
        self.url = url

    async def json(self) -> dict:
        return self._payload


class _PublicFakePage:
    """Public search page: header carries Masuk/Daftar like the real sites."""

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
        response = _FakeResponse(self._payload, self._response_url)
        for handler in self._handlers:
            await handler(response)

    async def evaluate(self, script: str, arg=None) -> dict:
        return self._payload

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return "Masuk Daftar\nCari laptop bekas\nThinkPad T480 Rp2.750.000"

    async def close(self) -> None:
        return None


class _FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False


class _FakeBrowserManager:
    def __init__(self, page: _PublicFakePage) -> None:
        self._page = page
        self.lock = _FakeLock()

    async def acquire_page(self) -> _PublicFakePage:
        return self._page


@pytest.mark.asyncio
async def test_olx_public_search_does_not_require_login() -> None:
    page = _PublicFakePage(
        {
            "data": [
                {
                    "id": 987,
                    "title": "ThinkPad T480",
                    "price": {"value": 2750000},
                    "seller": {"name": "TokoSejuk"},
                    "location": {"name": "Purwokerto"},
                    "url": "https://www.olx.co.id/item/987",
                }
            ]
        },
        "https://www.olx.co.id/api/relevance/v2/search?query=thinkpad",
    )
    scraper = OlxScraper(db=None, browser_manager=_FakeBrowserManager(page))

    listings = await scraper.search("thinkpad t480", {})

    assert len(listings) == 1
    assert listings[0].item_id == "987"
    assert listings[0].price == 2750000
    assert "olx.co.id/items" in page.visited_url


@pytest.mark.asyncio
async def test_tokopedia_public_search_does_not_require_login() -> None:
    page = _PublicFakePage(
        {
            "data": {
                "products": [
                    {
                        "id": "555",
                        "name": "ThinkPad X280",
                        "price": "Rp2.100.000",
                        "shop": {"name": "LaptopMurah", "location": "Jakarta"},
                        "uri": "https://www.tokopedia.com/item/555",
                    }
                ]
            }
        },
        "https://www.tokopedia.com/search?q=thinkpad",
    )
    scraper = TokopediaScraper(db=None, browser_manager=_FakeBrowserManager(page))

    listings = await scraper.search("thinkpad x280", {})

    assert len(listings) == 1
    assert listings[0].item_id == "555"
    assert listings[0].price == 2100000
    assert "tokopedia.com/search" in page.visited_url
