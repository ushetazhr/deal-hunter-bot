"""Tests for clearer /help pages, session filter menu, listing summary.

Covers: condition extraction (minus/sein/inter), help pages + /filter
command, session filter state (display-only, option 1), image/description
persistence in the DB, and photo extraction from Shopee/Facebook/Threads
payloads. All offline.
"""

from __future__ import annotations

import pytest

from bot import c2_handlers as c2
from bot.alerts import format_deal_alert, summarize_listing
from bot.callbacks import handle_callback_query
from scrapers.shopee import ShopeeScraper

pytestmark = pytest.mark.asyncio

# ---------------------------------------------------------------------------
# Condition summary extraction
# ---------------------------------------------------------------------------


def make_listing(**kwargs):
    from scrapers.base import UnifiedListing

    data = dict(
        item_id="123",
        platform="olx",
        title="Samsung Galaxy S22+ 256GB",
        price=1850000,
        url="https://example.com/item/123",
        seller_name="TokoBarokah",
        location="Purwokerto",
        raw_description="",
        image_url="",
    )
    data.update(kwargs)
    return UnifiedListing(**data)


def test_summarize_extracts_minus_sein_inter_and_battery() -> None:
    listing = make_listing(
        raw_description=(
            "S22+ mulus sein, baterai 92%, minus lecet tipis di frame, "
            "ex inter, garansi toko 1 bulan, dus ada"
        )
    )
    summary = summarize_listing(listing)
    assert "Mulus/sein" in summary
    assert "Inter" in summary
    assert "Baterai 92%" in summary
    assert "Minus: lecet tipis di frame" in summary
    assert "Garansi Toko" in summary


def test_summarize_no_minus_and_resmi() -> None:
    listing = make_listing(
        raw_description="Samsung S22+ garansi resmi SEIN, no minus, fullset"
    )
    summary = summarize_listing(listing)
    assert "No minus" in summary
    assert "Resmi/SEIN" in summary or "SEIN" in summary


def test_summarize_falls_back_to_title_when_no_description() -> None:
    listing = make_listing(title="Samsung S22+ mulus no minus inter", raw_description="")
    summary = summarize_listing(listing)
    assert "Mulus" in summary or "No minus" in summary


def test_format_deal_alert_includes_summary_block() -> None:
    listing = make_listing(
        raw_description="mulus sein no minus, ex inter, baterai 90%"
    )
    text = format_deal_alert(listing, "samsung s22+")
    assert "📝" in text
    assert "Inter" in text
    assert text.count("<b>") == text.count("</b>")
    assert len(text) <= 1000


def test_format_deal_alert_without_description_has_no_summary_block() -> None:
    listing = make_listing(title="Samsung S22+", raw_description="")
    text = format_deal_alert(listing, "samsung s22+")
    assert "📝" not in text


# ---------------------------------------------------------------------------
# Help pages + /filter command + session filter
# ---------------------------------------------------------------------------


def test_help_pages_are_clearer_and_cover_filter() -> None:
    start = c2.HELP_TEXT
    assert "/filter" in start
    assert len(start) <= 4096
    assert start.count("<b>") == start.count("</b>")

    pages = c2.HELP_PAGES
    assert set(pages) == {"start", "target", "data", "filter"}
    for name, text in pages.items():
        assert text.strip(), f"help page {name} empty"
        assert len(text) <= 4096, name
        assert text.count("<b>") == text.count("</b>"), name
    assert "/filter" in pages["filter"]
    assert "sementara" in pages["filter"].lower()
    assert "/watch" in pages["target"]
    assert "/log" in pages["data"]


def test_bot_commands_include_filter() -> None:
    names = {cmd.command for cmd in c2.BOT_COMMANDS}
    assert "filter" in names


def test_main_menu_has_filter_and_help_pages_buttons() -> None:
    datas = [
        btn.callback_data
        for row in c2.build_main_menu_keyboard().inline_keyboard
        for btn in row
        if btn.callback_data
    ]
    assert "menu:filter" in datas
    assert "help:target" in datas
    assert "help:data" in datas
    assert "help:filter" in datas


def default_filter() -> dict:
    return c2._default_filter()


def test_session_filter_defaults_and_toggle() -> None:
    state = default_filter()
    assert state["platform"] is None
    assert state["max_price"] is None
    assert state["condition"] is None

    c2._apply_filter_action(state, "platform", "olx")
    assert state["platform"] == "olx"
    c2._apply_filter_action(state, "platform", "all")
    assert state["platform"] is None

    c2._apply_filter_action(state, "max_price", "2000000")
    assert state["max_price"] == 2000000
    c2._apply_filter_action(state, "max_price", "reset")
    assert state["max_price"] is None


def test_filter_only_keeps_matching_recent_rows() -> None:
    rows = [
        {"platform": "olx", "price": 1500000, "title": "mulus sein", "image_url": "", "raw_description": ""},
        {"platform": "shopee", "price": 2500000, "title": "mulus sein", "image_url": "", "raw_description": ""},
        {"platform": "olx", "price": 1200000, "title": "minus lcd", "image_url": "", "raw_description": ""},
    ]
    state = default_filter()
    c2._apply_filter_action(state, "platform", "olx")
    c2._apply_filter_action(state, "max_price", "2000000")
    kept = c2._filter_recent(rows, state)
    assert [r["price"] for r in kept] == [1500000, 1200000]

    state2 = default_filter()
    c2._apply_filter_action(state2, "condition", "clean")
    kept2 = c2._filter_recent(rows, state2)
    assert [r["price"] for r in kept2] == [1500000, 2500000]


def test_render_filter_page_shows_current_state() -> None:
    state = default_filter()
    c2._apply_filter_action(state, "platform", "tokopedia")
    text = c2.render_filter_page(state)
    assert "FILTER" in text
    assert "Tokopedia" in text
    assert "sementara" in text.lower()
    assert text.count("<b>") == text.count("</b>")


# ---------------------------------------------------------------------------
# Callbacks: help pages + filter toggles edit the message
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
        self.rules: list = []
        self.recent = [
            {
                "platform": "olx",
                "title": "Samsung <S22+> mulus",
                "price": 1850000,
                "discovered_at": "2026-12-13T10:00:00+00:00",
                "image_url": "https://img.example/x.jpg",
                "raw_description": "mulus sein no minus",
            }
        ]
        self.health: list = []
        self.stats = {"total_listings": 1, "active_rules": 0, "blocked_sellers": 0}

    async def list_rules(self, active_only: bool = False):
        return list(self.rules)

    async def get_worker_health(self):
        return list(self.health)

    async def get_stats(self):
        return dict(self.stats)

    async def get_recent_listings(self, limit: int = 15, platform=None):
        rows = list(self.recent)
        if platform:
            rows = [r for r in rows if r.get("platform") == platform]
        return rows


def fake_context(db: FakeDB, chat_id: int = 999):
    from types import SimpleNamespace

    from pathlib import Path

    return SimpleNamespace(
        args=[],
        application=SimpleNamespace(
            bot_data={
                "db": db,
                "log_dir": Path("logs"),
                "authorized_chat_id": chat_id,
                "user_data": {chat_id: {"filter_state": c2._default_filter()}},
            }
        ),
    )


def make_update(data: str):
    from types import SimpleNamespace

    upd = SimpleNamespace()
    upd.callback_query = FakeQuery(data)
    upd.effective_chat = SimpleNamespace(id=999)
    upd.effective_message = SimpleNamespace(text=data)
    return upd


async def test_callback_filter_toggle_edits_and_applies_to_log() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = make_update("filter:platform:tokopedia")
    await handle_callback_query(upd, ctx)
    assert upd.callback_query.edits
    assert "Tokopedia" in upd.callback_query.edits[0]["text"] or "FILTER" in upd.callback_query.edits[0]["text"]

    upd2 = make_update("menu:log")
    await handle_callback_query(upd2, ctx)
    # tokopedia filter hides the olx row -> empty/filtered notice, not the title
    assert upd2.callback_query.edits
    assert "Samsung" not in upd2.callback_query.edits[0]["text"]


async def test_callback_help_page_edits() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = make_update("help:target")
    await handle_callback_query(upd, ctx)
    assert upd.callback_query.edits
    assert "/watch" in upd.callback_query.edits[0]["text"]


async def test_callback_filter_reset_clears_state() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = make_update("filter:reset:all")
    await handle_callback_query(upd, ctx)
    assert upd.callback_query.edits
    state = ctx.application.bot_data["user_data"][999]["filter_state"]
    assert state["platform"] is None and state["max_price"] is None


async def test_filter_command_replies_with_filter_page() -> None:
    from types import SimpleNamespace

    db = FakeDB()
    ctx = fake_context(db, chat_id=999)

    class Msg:
        text = "/filter"
        def __init__(self): self.replies = []
        async def reply_text(self, text, parse_mode=None, reply_markup=None, **kw):
            self.replies.append({"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup})

    upd = SimpleNamespace()
    upd.effective_message = Msg()
    upd.effective_chat = SimpleNamespace(id=999)
    await c2.filter_command(upd, ctx)
    assert upd.effective_message.replies
    first = upd.effective_message.replies[0]
    assert "FILTER" in first["text"]
    assert first["parse_mode"] == "HTML"
    datas = [
        btn.callback_data
        for row in first["reply_markup"].inline_keyboard
        for btn in row
        if btn.callback_data
    ]
    assert any(d.startswith("filter:platform:") for d in datas)
    assert any(d.startswith("filter:max_price:") for d in datas)
    assert any(d.startswith("filter:condition:") for d in datas)


async def test_render_log_shows_image_and_summary_when_stored() -> None:
    db = FakeDB()
    text = c2.render_log(db.recent, None)
    assert "https://img.example/x.jpg" in text
    assert "Foto" in text


# ---------------------------------------------------------------------------
# DB persistence: image_url + raw_description survive add/get
# ---------------------------------------------------------------------------


async def test_db_persists_image_and_description(tmp_path) -> None:
    from core.database import Database

    db = Database(tmp_path / "t.db")
    await db.init()
    try:
        listing = make_listing(
            platform="shopee",
            image_url="https://img.example/shopee.jpg",
            raw_description="mulus sein inter baterai 91%",
        )
        assert await db.add_listing(listing, {"id": 1, "name": "Rule"}) is True
        rows = await db.get_recent_listings(limit=5)
        assert rows and rows[0]["image_url"] == "https://img.example/shopee.jpg"
        assert "baterai 91%" in rows[0]["raw_description"]
    finally:
        await db.close()


async def test_db_migration_adds_columns_to_old_schema(tmp_path) -> None:
    import sqlite3

    from core.database import Database

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE listings (unique_key TEXT PRIMARY KEY, platform TEXT, "
        "rule_id INTEGER, rule_name TEXT, title TEXT, price INTEGER, "
        "location TEXT, seller_name TEXT, url TEXT, discovered_at TEXT)"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    await db.init()
    try:
        listing = make_listing(image_url="https://img.example/new.jpg")
        assert await db.add_listing(listing, {"id": 1, "name": "Rule"}) is True
        rows = await db.get_recent_listings(limit=5)
        assert rows and rows[0]["image_url"] == "https://img.example/new.jpg"
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Scraper photo extraction (Shopee payload known fields)
# ---------------------------------------------------------------------------


def test_shopee_extracts_image_url() -> None:
    item = {
        "itemid": 123,
        "shopid": 9,
        "name": "Samsung S22+ mulus",
        "price": 1850000 * 100000,
        "image": "abc123def456",
        "shop_location": "Purwokerto",
        "shop_name": "TokoBarokah",
    }
    listing = ShopeeScraper._to_listing(item)
    assert listing is not None
    assert listing.image_url.startswith("https://") and "cf.shopee.co.id/file/" in listing.image_url
