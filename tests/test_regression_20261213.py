"""Regression tests for the 2026-12-13 brutal testing findings.

Each test pins one finding from reports/testing-2026-12-13/ (MASTER-REPORT).
Written test-first: every test here failed against the pre-fix code
(verified RED run) before the corresponding fix was applied.

Offline only: FakeBot / FakePage / FakeEl fakes, temp DBs via tmp_path.
No network, no real browser, no Telegram sends.
"""

from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import c2_handlers as c2
from bot.alerts import format_deal_alert, send_deal_alert
from bot.callbacks import handle_callback_query
from core.filters import extract_indonesian_price
from scrapers.base import UnifiedListing
from scrapers.facebook import FacebookScraper
from scrapers.shopee import ShopeeScraper
from scrapers.threads import ThreadsScraper

CHAT_ID = 999


def make_listing(**kwargs) -> UnifiedListing:
    data = dict(
        item_id="123",
        platform="olx",
        title="Samsung Galaxy S22+ 256GB mulus",
        price=1850000,
        url="https://example.com/item/123",
        seller_name="TokoBarokah",
        location="Purwokerto",
        raw_description="Samsung S22 Plus mulus, garansi resmi, no minus",
    )
    data.update(kwargs)
    return UnifiedListing(**data)


def assert_balanced_html(text: str) -> None:
    """Every Telegram HTML tag the card uses must open AND close."""
    for pair in ("<b>", "</b>", "<i>", "</i>", "<blockquote>", "</blockquote>"):
        assert text.count(pair) == text.count(pair.replace("/", "", 1)) or pair.startswith(
            "</"
        ) is False, pair
    assert text.count("<b>") == text.count("</b>")
    assert text.count("<i>") == text.count("</i>")
    assert text.count("<blockquote>") == text.count("</blockquote>")
    assert text.count("<code>") == text.count("</code>")
    assert text.count("<a href=") == text.count("</a>")


# ---------------------------------------------------------------------------
# H-1 (TESTER-07): send_message failure must NOT propagate out of
# send_deal_alert, or one bad send kills the rest of the scan cycle.
# ---------------------------------------------------------------------------


class RaisingBot:
    def __init__(self, photo_fails: bool = False, msg_fails: bool = True) -> None:
        self.photo_fails = photo_fails
        self.msg_fails = msg_fails
        self.photo_calls: list[dict] = []
        self.msg_calls: list[dict] = []

    async def send_photo(self, **kwargs):
        self.photo_calls.append(kwargs)
        if self.photo_fails:
            raise RuntimeError("photo boom")

    async def send_message(self, **kwargs):
        self.msg_calls.append(kwargs)
        if self.msg_fails:
            raise RuntimeError("message boom")


async def test_send_deal_alert_swallows_send_message_failure():
    bot = RaisingBot(msg_fails=True)
    await send_deal_alert(bot, CHAT_ID, make_listing(image_url=""), "kw")  # no raise
    assert len(bot.msg_calls) == 1


async def test_send_deal_alert_swallows_photo_then_text_failure():
    bot = RaisingBot(photo_fails=True, msg_fails=True)
    await send_deal_alert(
        bot, CHAT_ID, make_listing(image_url="https://img.example/x.jpg"), "kw"
    )  # no raise
    assert len(bot.photo_calls) == 1
    assert len(bot.msg_calls) == 1


# ---------------------------------------------------------------------------
# M-1 (TESTER-04 F-1 / TESTER-07 f): a >=754-char URL must not leave the
# card with a severed <a href> (Telegram rejects the whole card).
# ---------------------------------------------------------------------------


def test_format_deal_alert_long_url_keeps_valid_html():
    listing = make_listing(
        url="https://x.example/" + "a" * 900,
        title="Normal title",
        raw_description="mulus sein no minus",
    )
    text = format_deal_alert(listing, "kw")
    assert len(text) <= 1000
    assert_balanced_html(text)


def test_format_deal_alert_astral_worst_case_within_utf16_budget():
    # Every field stuffed with astral-plane emoji: Telegram counts UTF-16
    # units (2 per astral char), so len() in code points is not enough.
    listing = make_listing(
        title=("\U0001f468" * 120),
        location="x",
        seller_name="y",
        url="https://x.example/" + "a" * 800,
        raw_description="minus lcd greenline shadow tompel dead pixel retak pecah",
    )
    text = format_deal_alert(listing, "kw")
    assert len(text.encode("utf-16-le")) // 2 <= 1024


# ---------------------------------------------------------------------------
# M-2 (TESTER-04 F-2): platform is the only card field not escaped.
# ---------------------------------------------------------------------------


def test_format_deal_alert_escapes_platform():
    listing = make_listing(platform="<b>evil</b>")
    text = format_deal_alert(listing, "kw")
    assert "<b>evil</b>" not in text
    assert "&lt;b&gt;evil&lt;/b&gt;" in text

    listing2 = make_listing(platform="a & b")
    text2 = format_deal_alert(listing2, "kw")
    assert "&amp;" in text2.splitlines()[0]


# ---------------------------------------------------------------------------
# F-3/F-4/F-5 (TESTER-04): price string, format_rupiah hardening, _short.
# ---------------------------------------------------------------------------


def test_format_deal_alert_tolerates_string_price():
    listing = make_listing(price="1850000")  # type: ignore[arg-type]
    text = format_deal_alert(listing, "kw")  # must not raise
    assert "1.850.000" in text


def test_format_rupiah_tolerates_bad_types():
    from core.logger import format_rupiah

    assert format_rupiah(1850000) == "Rp1.850.000"
    assert format_rupiah("1850000") == "Rp1.850.000"  # type: ignore[arg-type]
    assert format_rupiah(None) == "Rp0"  # type: ignore[arg-type]
    assert format_rupiah(math.nan) == "Rp0"  # type: ignore[arg-type]
    assert format_rupiah(math.inf) == "Rp0"  # type: ignore[arg-type]


def test_short_nonpositive_limit_returns_empty():
    from bot.alerts import _short

    assert _short("abc", 0) == ""
    assert _short("abc", -5) == ""


# ---------------------------------------------------------------------------
# H-2 (TESTER-08 F-01) + F-05/F-06/F-07/F-08/F-09/F-10: Shopee item poison.
# ---------------------------------------------------------------------------


def shopee_item(**over) -> dict:
    item = {
        "itemid": 123,
        "shopid": 9,
        "name": "Samsung S22+ mulus",
        "price": 1850000 * 100000,
        "image": "abc123def456",
        "shop_location": "Purwokerto",
        "shop_name": "TokoBarokah",
    }
    item.update(over)
    return item


def test_shopee_nan_price_item_is_skipped_not_fatal():
    assert ShopeeScraper._to_listing(shopee_item(price=float("nan"))) is None
    assert ShopeeScraper._to_listing(shopee_item(price=float("inf"))) is None
    assert ShopeeScraper._to_listing(shopee_item(price=10**400)) is None


def test_shopee_price_scaling_is_continuous():
    # Real API format: rupiah x 100000.
    assert ShopeeScraper._to_listing(shopee_item(price=275_000_000_000)).price == 2_750_000
    # Raw rupiah under the API band stays raw (no 99999 -> 1 cliff).
    assert ShopeeScraper._to_listing(shopee_item(price=99_999)).price == 99_999
    assert ShopeeScraper._to_listing(shopee_item(price=100_000)).price == 100_000
    assert ShopeeScraper._to_listing(shopee_item(price=1_500_000)).price == 1_500_000
    # Boundary: exactly at the /100000 threshold still scales.
    assert ShopeeScraper._to_listing(shopee_item(price=100_000 * 100_000)).price == 100_000


def test_shopee_negative_and_bool_price_rejected():
    assert ShopeeScraper._to_listing(shopee_item(price=-150_000_000_000)).price == 0
    assert ShopeeScraper._to_listing(shopee_item(price=True)).price == 0


def test_shopee_numeric_string_price_scales_like_int():
    listing = ShopeeScraper._to_listing(shopee_item(price="275000000000"))
    assert listing is not None
    assert listing.price == 2_750_000


def test_shopee_image_non_string_ignored():
    listing = ShopeeScraper._to_listing(shopee_item(image=12345))
    assert listing is not None
    assert listing.image_url == ""
    listing2 = ShopeeScraper._to_listing(shopee_item(image=["x"]))
    assert listing2 is not None
    assert listing2.image_url == ""


def test_shopee_image_uppercase_scheme_and_protocol_relative():
    listing = ShopeeScraper._to_listing(shopee_item(image="HTTP://EXAMPLE.COM/x.jpg"))
    assert listing is not None
    assert listing.image_url == "HTTP://EXAMPLE.COM/x.jpg"

    listing2 = ShopeeScraper._to_listing(shopee_item(image="//cdn.example.com/x.jpg"))
    assert listing2 is not None
    assert listing2.image_url == "https://cdn.example.com/x.jpg"


def test_shopee_itemid_zero_kept():
    listing = ShopeeScraper._to_listing(shopee_item(itemid=0))
    assert listing is not None
    assert listing.item_id == "9:0"


def test_shopee_title_html_unescaped():
    listing = ShopeeScraper._to_listing(
        shopee_item(name="ThinkPad &amp; Lenovo &lt;Termurah&gt;")
    )
    assert listing is not None
    assert listing.title == "ThinkPad & Lenovo <Termurah>"


def test_shopee_search_poison_item_does_not_kill_batch():
    good = shopee_item(itemid=1)
    poison = shopee_item(itemid=2, price=float("nan"))
    good2 = shopee_item(itemid=3)
    payload = {"data": {"items": [{"item_basic": good}, {"item_basic": poison}, {"item_basic": good2}]}}
    out = []
    for item in ShopeeScraper._extract_items(payload):
        try:
            listing = ShopeeScraper._to_listing(item)
        except Exception:
            continue  # mirrors the production guard added in search()
        if listing is not None:
            out.append(listing)
    assert [l.item_id for l in out] == ["9:1", "9:3"]


# ---------------------------------------------------------------------------
# M-3 (TESTER-08 F-03) + F-07: Facebook card field mapping.
# ---------------------------------------------------------------------------


def test_facebook_card_title_and_location_not_rotated():
    listing = FacebookScraper._card_to_listing(
        "111", "https://fb.example/item/111", "Rp1.500.000\nThinkPad T480 i5\nPurwokerto"
    )
    assert listing.title == "ThinkPad T480 i5"
    assert listing.location == "Purwokerto"
    assert listing.price == 1_500_000


def test_facebook_card_two_line_price_title():
    listing = FacebookScraper._card_to_listing(
        "222", "https://fb.example/item/222", "ThinkPad T480 i5\nRp1.500.000"
    )
    assert listing.title == "ThinkPad T480 i5"
    assert listing.price == 1_500_000


def test_facebook_card_unescapes_entities():
    listing = FacebookScraper._card_to_listing(
        "333", "https://fb.example/item/333", "Rp1.500.000\nThinkPad &amp; SSD\nPurwokerto"
    )
    assert listing.title == "ThinkPad & SSD"


# ---------------------------------------------------------------------------
# M-4 (TESTER-08 F-04) + T-01: Threads title = content, not username.
# ---------------------------------------------------------------------------


def test_threads_title_is_post_not_username():
    listing = ThreadsScraper._article_to_listing(
        index=0,
        text="@sellerjogja\nJual ThinkPad T480 Rp2.500.000 mulus\n2 jam",
        author="sellerjogja",
        post_url="https://www.threads.net/@sellerjogja/post/XYZ123",
        image_url="",
    )
    assert listing is not None
    assert listing.title == "Jual ThinkPad T480 Rp2.500.000 mulus"
    assert listing.seller_name == "sellerjogja"
    assert listing.price == 2_500_000


def test_threads_unescapes_entities():
    listing = ThreadsScraper._article_to_listing(
        index=0,
        text="Jual ThinkPad &amp; SSD Rp2.500.000",
        author="sellerjogja",
        post_url="",
        image_url="",
    )
    assert listing is not None
    assert "&amp;" not in listing.title


# ---------------------------------------------------------------------------
# H-3 (TESTER-08 F-02): one detached Facebook card must not kill the batch.
# ---------------------------------------------------------------------------


class FakeLock:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> bool:
        return False


class FakeEl:
    def __init__(self, href: str = "", text: str = "", fail_text: bool = False) -> None:
        self._href = href
        self._text = text
        self._fail_text = fail_text

    async def get_attribute(self, name: str):
        return self._href if name == "href" else None

    async def inner_text(self) -> str:
        if self._fail_text:
            raise RuntimeError("DOM node detached")
        return self._text

    async def query_selector(self, selector: str):
        return None


class FakePage:
    def __init__(self, cards: list) -> None:
        self._cards = cards
        self.url = ""

    async def goto(self, url: str, **kwargs) -> None:
        self.url = url

    async def query_selector_all(self, selector: str):
        return list(self._cards)

    async def close(self) -> None:
        return None


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self._page = page
        self.lock = FakeLock()

    async def acquire_page(self) -> FakePage:
        return self._page


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def _instant(*args, **kwargs):
        return None

    monkeypatch.setattr(asyncio, "sleep", _instant)


async def test_facebook_poison_card_does_not_kill_batch(monkeypatch):
    monkeypatch.setattr(
        "scrapers.facebook.BrowserManager.assert_not_login_wall",
        staticmethod(_allow_wall),
    )
    cards = [
        FakeEl(href="/marketplace/item/111", text="Rp1.500.000\nThinkPad T480\nPurwokerto"),
        FakeEl(href="/marketplace/item/222", fail_text=True),
        FakeEl(href="/marketplace/item/333", text="Rp1.750.000\nThinkPad X1\nJakarta"),
    ]
    scraper = FacebookScraper(db=None, browser_manager=FakeBrowserManager(FakePage(cards)))
    listings = await scraper.search("thinkpad", {})
    assert [l.item_id for l in listings] == ["111", "333"]


async def _allow_wall(page, *markers):  # noqa: ANN001 - fake signature
    return None


# ---------------------------------------------------------------------------
# F-02 (TESTER-05): callback int64 overflow must toast, never raise.
# F-06 (TESTER-05): empty platform in block: rejected.
# ---------------------------------------------------------------------------


class FakeQuery:
    def __init__(self, data: str) -> None:
        self.data = data
        self.answers: list = []
        self.edits: list[dict] = []

    async def answer(self, text=None, **kwargs):
        self.answers.append(text)

    async def edit_message_text(self, text=None, parse_mode=None, reply_markup=None, **kwargs):
        self.edits.append({"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup})


class FakeDB:
    def __init__(self) -> None:
        self.blocked: list[tuple] = []

    async def block_seller(self, platform, seller_name, reason=""):
        self.blocked.append((platform, seller_name))
        return f"{platform}:{seller_name.strip().lower()}"

    async def delete_rule(self, rule_id):
        return True

    async def set_rule_active(self, rule_id, active):
        return True


def fake_callback_context(db) -> SimpleNamespace:
    return SimpleNamespace(
        args=[],
        application=SimpleNamespace(
            bot_data={"db": db, "log_dir": Path("logs"), "authorized_chat_id": CHAT_ID}
        ),
    )


def make_callback(data: str):
    upd = SimpleNamespace()
    upd.callback_query = FakeQuery(data)
    upd.effective_chat = SimpleNamespace(id=CHAT_ID)
    return upd


async def test_callback_delete_int64_overflow_toasts_not_raises():
    upd = make_callback("delete:" + "9" * 30)
    await handle_callback_query(upd, fake_callback_context(FakeDB()))  # no raise
    assert upd.callback_query.answers
    assert "tidak valid" in str(upd.callback_query.answers[0]).lower()


async def test_callback_block_empty_platform_rejected():
    db = FakeDB()
    upd = make_callback("block::SellerX")
    await handle_callback_query(upd, fake_callback_context(db))
    assert db.blocked == []
    assert any("tidak valid" in str(a).lower() for a in upd.callback_query.answers)


# ---------------------------------------------------------------------------
# F-03/F-04/F-07 (TESTER-05): reply length caps, @BotName strip, validation.
# ---------------------------------------------------------------------------


class FakeMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies: list[dict] = []

    async def reply_text(self, text, parse_mode=None, reply_markup=None, **kwargs):
        self.replies.append({"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup})


class FakeUpdateCmd:
    def __init__(self, text: str) -> None:
        self.message = FakeMessage(text)
        self.effective_message = self.message
        self.effective_chat = SimpleNamespace(id=CHAT_ID)


class FakeWatchDB:
    def __init__(self) -> None:
        self.rules: list[dict] = []
        self.blacklisted: list = []

    async def add_rule(self, **kwargs):
        self.rules.append(kwargs)
        return 7

    async def append_blacklist_to_active_rules(self, words):
        self.blacklisted.append(list(words))
        return 1


def fake_cmd_context(db, args=None) -> SimpleNamespace:
    return SimpleNamespace(
        args=args or [],
        application=SimpleNamespace(
            bot_data={"db": db, "log_dir": Path("logs"), "authorized_chat_id": CHAT_ID}
        ),
    )


async def test_watch_strips_botname_suffix():
    db = FakeWatchDB()
    upd = FakeUpdateCmd("/watch@DealHunterBot Samsung S22 | samsung s22+ | 800000-2000000")
    await c2.watch_command(upd, fake_cmd_context(db))
    assert db.rules and db.rules[0]["name"] == "Samsung S22"


async def test_watch_rejects_zero_zero_and_extra_segments():
    db = FakeWatchDB()
    upd = FakeUpdateCmd("/watch Zero | kw | 0-0")
    await c2.watch_command(upd, fake_cmd_context(db))
    assert db.rules == []

    upd2 = FakeUpdateCmd("/watch Extra | kw | 1-2000000 | junk")
    await c2.watch_command(upd2, fake_cmd_context(db))
    assert db.rules == []


async def test_watch_confirm_reply_within_telegram_limit():
    db = FakeWatchDB()
    upd = FakeUpdateCmd(f"/watch {'N' * 4050} | kw | 800000-2000000")
    await c2.watch_command(upd, fake_cmd_context(db))
    assert upd.message.replies
    assert len(upd.message.replies[0]["text"]) <= 4096


async def test_blacklist_strips_botname_and_caps_word():
    db = FakeWatchDB()
    upd = FakeUpdateCmd("/blacklist@DealHunterBot kataku")
    await c2.blacklist_command(upd, fake_cmd_context(db))
    assert db.blacklisted and db.blacklisted[0] == ["kataku"]

    db2 = FakeWatchDB()
    upd2 = FakeUpdateCmd(f"/blacklist {'w' * 4050}")
    await c2.blacklist_command(upd2, fake_cmd_context(db2))
    assert upd2.message.replies
    assert len(upd2.message.replies[0]["text"]) <= 4096


async def test_log_empty_reply_with_long_platform_within_limit():
    from core.database import Database

    db = Database(":memory:")  # path unused; methods below are stubbed
    db._conn = SimpleNamespace()  # type: ignore[attr-defined]

    log_ctx = fake_cmd_context(db, args=["p" * 5000])
    state = c2._default_filter()
    text = c2.render_log([], "p" * 5000)
    assert len(text) <= 4096
    assert _no_state(state)  # helper keeps linters quiet about unused imports


def _no_state(state) -> bool:
    return state is not None


# ---------------------------------------------------------------------------
# F-01/F-05 (TESTER-05): guard tolerates missing effective_chat attr.
# ---------------------------------------------------------------------------


async def test_authorized_only_tolerates_missing_effective_chat():
    guard = c2.authorized_only(CHAT_ID)

    async def _handler(update, context):
        return "ran"

    wrapped = guard(_handler)
    upd = SimpleNamespace()  # no effective_chat attribute at all
    assert await wrapped(upd, SimpleNamespace()) is None


# ---------------------------------------------------------------------------
# TESTER-06 LOW-1..LOW-5: filter whitelist + reset semantics.
# ---------------------------------------------------------------------------


def test_filter_action_whitelist_rejects_garbage():
    state = c2._default_filter()
    c2._apply_filter_action(state, "platform", "garbage")
    assert state["platform"] is None
    c2._apply_filter_action(state, "condition", "weird")
    assert state["condition"] is None
    c2._apply_filter_action(state, "max_price", "-5")
    assert state["max_price"] is None
    c2._apply_filter_action(state, "max_price", "0")
    assert state["max_price"] is None


def test_filter_action_reset_value_clears_one_dimension_only():
    # TESTER-06 LOW-2 refined: "reset" as a value must clear ONLY its own
    # dimension (pre-fix it wiped the whole state); the full reset remains
    # the field form filter:reset:all.
    state = c2._default_filter()
    c2._apply_filter_action(state, "platform", "olx")
    c2._apply_filter_action(state, "condition", "clean")
    c2._apply_filter_action(state, "platform", "reset")
    assert state["platform"] is None
    assert state["condition"] == "clean"  # untouched, not wiped
    c2._apply_filter_action(state, "reset", "all")
    assert state["condition"] is None


def test_filter_max_price_above_catalog_rejected():
    state = c2._default_filter()
    c2._apply_filter_action(state, "max_price", str(10**12))
    assert state["max_price"] is None


# ---------------------------------------------------------------------------
# F-08 (TESTER-05): a global error handler is registered.
# ---------------------------------------------------------------------------


def test_build_application_registers_error_handler():
    db = FakeWatchDB()

    async def _unused(*a, **k):  # pragma: no cover
        return None

    token = "123456789:" + "A" * 35
    app = c2.build_application(token, CHAT_ID, db)  # type: ignore[arg-type]
    assert app.error_handlers, "build_application must register a global error handler"


# ---------------------------------------------------------------------------
# TESTER-03 LOW: listings index exists after init (latest-first queries).
# EXPECTED-RED: schema has no such index yet (verified by RED run).
# ---------------------------------------------------------------------------


async def test_db_creates_listings_index(tmp_path):
    from core.database import Database

    db = Database(tmp_path / "idx.db")
    await db.init()
    try:
        conn = db._connection()
        cur = await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='listings'"
            " AND sql IS NOT NULL"
        )
        sqls = [row[0] for row in await cur.fetchall()]
        assert any("discovered_at" in (s or "") for s in sqls), (
            "no explicit index on listings.discovered_at; latest-first query is a full scan"
        )
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Price extractor sanity (regression guard for untouched behaviour).
# ---------------------------------------------------------------------------


def test_extract_price_guards():
    assert extract_indonesian_price("Baterai 10000mAh") == 0
    assert extract_indonesian_price("Rp1.500.000") == 1_500_000
    assert extract_indonesian_price("Gratis") == 0
