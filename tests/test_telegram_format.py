"""Offline tests for the Telegram message format (no network, no token).

Pins the HTML rendering of deal alerts, the grouped /start menu, the
BotFather command list, the inline main-menu keyboard, and the emoji
toast texts on callback answers.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import c2_handlers as c2
from bot.alerts import (
    DEAL_CAPTION_MAX,
    build_deal_keyboard,
    format_deal_alert,
    send_deal_alert,
)
from bot.callbacks import handle_callback_query
from scrapers.base import UnifiedListing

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


def sample_rule(**overrides) -> dict:
    rule = {
        "id": 1,
        "name": "Samsung S22+ Under 2Jt",
        "keywords": ["samsung s22+", "samsung s22 plus"],
        "min_price": 800000,
        "max_price": 2000000,
        "blacklist": ["case", "dus"],
        "platforms": ["olx", "tokopedia", "facebook", "threads", "shopee"],
        "is_active": 1,
    }
    rule.update(overrides)
    return rule


# ---------------------------------------------------------------------------
# Fakes (no network, no PTB Application needed except build_application)
# ---------------------------------------------------------------------------


class FakeBot:
    def __init__(self, photo_fails: bool = False) -> None:
        self.photo_calls: list[dict] = []
        self.msg_calls: list[dict] = []
        self.photo_fails = photo_fails

    async def send_photo(self, **kwargs):
        self.photo_calls.append(kwargs)
        if self.photo_fails:
            raise RuntimeError("bad photo url")

    async def send_message(self, **kwargs):
        self.msg_calls.append(kwargs)


class FakeCommandBot:
    def __init__(self, fails: bool = False) -> None:
        self.commands = None
        self.fails = fails

    async def set_my_commands(self, commands):
        if self.fails:
            raise RuntimeError("telegram unreachable")
        self.commands = commands


class FakeDB:
    def __init__(self) -> None:
        self.rules = [sample_rule()]
        self.health = [
            {
                "platform": "olx",
                "status": "OK",
                "last_run_at": "2026-12-13T11:19:00+00:00",
                "items_found_total": 3,
                "last_error": "",
            },
            {
                "platform": "shopee",
                "status": "AUTH_EXPIRED",
                "last_run_at": "2026-12-13T11:19:36+00:00",
                "items_found_total": 0,
                "last_error": "Login wall content detected",
            },
        ]
        self.stats = {
            "total_listings": 3,
            "active_rules": 1,
            "blocked_sellers": 2,
        }
        self.recent = [
            {
                "platform": "olx",
                "title": "Samsung <S22+> mulus",
                "price": 1850000,
                "discovered_at": "2026-12-13T10:00:00+00:00",
            }
        ]
        self.calls: list[tuple] = []

    async def list_rules(self, active_only: bool = False):
        return list(self.rules)

    async def get_worker_health(self):
        return list(self.health)

    async def get_stats(self):
        return dict(self.stats)

    async def get_recent_listings(self, limit: int = 15, platform=None):
        return list(self.recent)

    async def add_rule(self, **kwargs):
        self.calls.append(("add_rule", kwargs))
        return 7

    async def append_blacklist_to_active_rules(self, words):
        self.calls.append(("append_blacklist", words))
        return 2

    async def set_rule_active(self, rule_id, active):
        self.calls.append(("set_rule_active", rule_id, active))
        return True

    async def delete_rule(self, rule_id):
        self.calls.append(("delete_rule", rule_id))
        return True

    async def block_seller(self, platform, seller_name, reason=""):
        self.calls.append(("block_seller", platform, seller_name))
        return f"{platform}:{seller_name.strip().lower()}"


class FakeMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies: list[dict] = []

    async def reply_text(self, text, parse_mode=None, reply_markup=None, **kwargs):
        self.replies.append(
            {"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup}
        )


class FakeUpdate:
    def __init__(self, text: str = "", chat_id: int = CHAT_ID) -> None:
        self.message = FakeMessage(text)
        self.effective_message = self.message
        self.effective_chat = SimpleNamespace(id=chat_id)
        self.callback_query = None


class FakeQuery:
    def __init__(self, data: str) -> None:
        self.data = data
        self.answers: list = []
        self.edits: list[dict] = []

    async def answer(self, text=None, **kwargs):
        self.answers.append(text)

    async def edit_message_text(self, text=None, parse_mode=None, reply_markup=None, **kwargs):
        self.edits.append(
            {"text": text, "parse_mode": parse_mode, "reply_markup": reply_markup}
        )


def fake_context(db: FakeDB):
    return SimpleNamespace(
        args=[],
        application=SimpleNamespace(
            bot_data={
                "db": db,
                "log_dir": Path("logs"),
                "authorized_chat_id": CHAT_ID,
            }
        ),
    )


def keyboard_callback_data(markup) -> list[str]:
    out: list[str] = []
    for row in markup.inline_keyboard:
        for btn in row:
            if btn.callback_data:
                out.append(btn.callback_data)
    return out


# ---------------------------------------------------------------------------
# Deal alert card
# ---------------------------------------------------------------------------


def test_format_deal_alert_structure_and_escaping() -> None:
    listing = make_listing(
        title="Samsung <b>S22+</b> & bonus casing",
        seller_name="Toko <Barokah>",
        url="https://example.com/i?a=1&b=2",
    )
    text = format_deal_alert(listing, "samsung s22+")

    assert text.startswith("🔥 <b>DEAL BARU</b> · ")
    assert "OLX" in text.splitlines()[0]
    assert "<blockquote>Samsung &lt;b&gt;S22+&lt;/b&gt; &amp; bonus casing</blockquote>" in text
    assert "💰 Harga <b>Rp1.850.000</b>" in text
    assert "📍 Lokasi Purwokerto" in text
    assert "👤 Penjual Toko &lt;Barokah&gt;" in text
    assert "🎯 Rule <code>samsung s22+</code>" in text
    assert 'href="https://example.com/i?a=1&amp;b=2"' in text
    assert len(text) <= DEAL_CAPTION_MAX


def test_format_deal_alert_minimal_listing() -> None:
    listing = make_listing(location="", seller_name="", url="")
    text = format_deal_alert(listing, "samsung s22+")

    assert "📍" not in text
    assert "👤" not in text
    assert "<a href" not in text
    assert "💰 Harga" in text
    assert "🎯 Rule" in text


def test_build_deal_keyboard_callbacks() -> None:
    listing = make_listing()
    kb = build_deal_keyboard(listing, rule_id=7)

    flat = [btn for row in kb.inline_keyboard for btn in row]
    urls = [b.url for b in flat if b.url]
    datas = [b.callback_data for b in flat if b.callback_data]
    assert urls == ["https://example.com/item/123"]
    assert "pause:7" in datas
    assert any(d.startswith("block:olx:") for d in datas)
    assert all(len(d.encode("utf-8")) <= 64 for d in datas)


async def test_send_deal_alert_photo_path() -> None:
    bot = FakeBot()
    listing = make_listing(image_url="https://img.example/x.jpg")

    await send_deal_alert(bot, CHAT_ID, listing, "samsung s22+", rule_id=1)

    assert len(bot.photo_calls) == 1
    assert len(bot.msg_calls) == 0
    call = bot.photo_calls[0]
    assert call["photo"] == "https://img.example/x.jpg"
    assert "DEAL BARU" in call["caption"]
    assert call["parse_mode"] == "HTML"
    assert call["reply_markup"] is not None
    assert len(call["caption"]) <= 1024


async def test_send_deal_alert_photo_failure_falls_back_to_text() -> None:
    bot = FakeBot(photo_fails=True)
    listing = make_listing(image_url="https://img.example/broken.jpg")

    await send_deal_alert(bot, CHAT_ID, listing, "samsung s22+", rule_id=1)

    assert len(bot.photo_calls) == 1
    assert len(bot.msg_calls) == 1
    assert "DEAL BARU" in bot.msg_calls[0]["text"]


async def test_send_deal_alert_text_only_when_no_image() -> None:
    bot = FakeBot()
    listing = make_listing(image_url="")

    await send_deal_alert(bot, CHAT_ID, listing, "samsung s22+", rule_id=1)

    assert len(bot.photo_calls) == 0
    assert len(bot.msg_calls) == 1
    call = bot.msg_calls[0]
    assert call["parse_mode"] == "HTML"
    assert call["disable_web_page_preview"] is True


# ---------------------------------------------------------------------------
# Help / menu / BotFather commands
# ---------------------------------------------------------------------------


def test_help_text_grouped_and_balanced() -> None:
    text = c2.HELP_TEXT
    all_pages = "\n".join(c2.HELP_PAGES.values())

    for token in ("/watch", "/list", "/status", "/log", "/export", "/blacklist", "/filter"):
        assert token in all_pages
    assert "/watch" in text
    assert "🎯" in text and "📊" in text
    assert text.count("<b>") == text.count("</b>")
    assert text.count("<blockquote>") == text.count("</blockquote>")
    # No raw placeholders that Telegram would read as broken tags.
    assert "<Nama" not in text
    assert "<kw" not in text
    assert len(text) <= 4096


def test_bot_commands_cover_all_handlers() -> None:
    names = {cmd.command for cmd in c2.BOT_COMMANDS}
    assert names == {
        "start",
        "help",
        "watch",
        "list",
        "log",
        "export",
        "blacklist",
        "status",
        "filter",
    }
    for cmd in c2.BOT_COMMANDS:
        assert cmd.description.strip()


async def test_post_init_registers_commands_and_swallows_failure() -> None:
    ok_bot = FakeCommandBot()
    await c2._set_bot_commands(SimpleNamespace(bot=ok_bot))
    assert ok_bot.commands == c2.BOT_COMMANDS

    bad_app = SimpleNamespace(bot=FakeCommandBot(fails=True))
    await c2._set_bot_commands(bad_app)  # must not raise


def test_build_application_registers_commands_and_menu_callback() -> None:
    db = FakeDB()
    # 9 digits + ':' + 35 chars matches PTB's token shape; never initialized.
    token = "123456789:" + "A" * 35
    app = c2.build_application(token, CHAT_ID, db)

    commands: set[str] = set()
    patterns: list[str] = []
    for handlers in app.handlers.values():
        for handler in handlers:
            commands.update(getattr(handler, "commands", ()) or ())
            pattern = getattr(handler, "pattern", None)
            if pattern:
                patterns.append(str(pattern))

    assert {
        "start",
        "help",
        "watch",
        "list",
        "log",
        "export",
        "blacklist",
        "status",
        "filter",
    } <= commands
    assert any("menu" in p for p in patterns)


async def test_start_and_help_show_main_menu_keyboard() -> None:
    db = FakeDB()
    ctx = fake_context(db)

    upd = FakeUpdate("/start")
    await c2.start_command(upd, ctx)
    assert len(upd.message.replies) == 1
    reply = upd.message.replies[0]
    assert reply["text"] == c2.HELP_TEXT
    assert reply["parse_mode"] == "HTML"
    assert reply["reply_markup"] is not None
    datas = keyboard_callback_data(reply["reply_markup"])
    assert "menu:list" in datas
    assert "menu:status" in datas

    upd2 = FakeUpdate("/help")
    await c2.help_command(upd2, ctx)
    assert upd2.message.replies[0]["text"] == c2.HELP_TEXT
    assert upd2.message.replies[0]["reply_markup"] is not None


def test_main_menu_keyboard_structure() -> None:
    kb = c2.build_main_menu_keyboard()
    datas = keyboard_callback_data(kb)
    assert {"menu:list", "menu:status", "menu:log", "menu:filter", "help:data"} <= set(datas)
    assert all(len(d.encode("utf-8")) <= 64 for d in datas)


# ---------------------------------------------------------------------------
# Renderers used by commands and menu navigation
# ---------------------------------------------------------------------------


def test_render_list_header_and_cards() -> None:
    text = c2.render_list([sample_rule()])
    assert text.startswith("🎯 <b>TARGET SAYA</b>")
    assert "#1" in text
    assert "Samsung S22+ Under 2Jt" in text
    assert "🟢 Aktif" in text
    assert "Rp800.000" in text and "Rp2.000.000" in text

    empty = c2.render_list([])
    assert empty.startswith("🎯 <b>TARGET SAYA</b>")
    assert "/watch" in empty


def test_render_status_header_rows_and_stats() -> None:
    db = FakeDB()
    text = c2.render_status(db.health, db.stats)

    assert text.startswith("📡 <b>STATUS WORKER</b>")
    assert "🟢" in text and "Olx" in text
    assert "🟡" in text and "Shopee" in text
    assert "Login wall" in text
    assert "<b>3</b>" in text
    assert text.count("<b>") == text.count("</b>")


def test_render_log_escapes_titles() -> None:
    db = FakeDB()
    text = c2.render_log(db.recent, None)

    assert text.startswith("🗂️ <b>LISTING TERBARU</b>")
    assert "Samsung &lt;S22+&gt; mulus" in text
    assert "Rp1.850.000" in text


# ---------------------------------------------------------------------------
# Command replies
# ---------------------------------------------------------------------------


async def test_watch_success_and_error_format() -> None:
    db = FakeDB()
    ctx = fake_context(db)

    upd = FakeUpdate("/watch Samsung S22 | samsung s22+ | 800000-2000000")
    await c2.watch_command(upd, ctx)
    reply = upd.message.replies[0]
    assert reply["parse_mode"] == "HTML"
    assert reply["text"].startswith("✅")
    assert "Samsung S22" in reply["text"]
    assert "ID 7" in reply["text"]

    bad = FakeUpdate("/watch asal")
    await c2.watch_command(bad, ctx)
    assert bad.message.replies[0]["text"].startswith("❌")


async def test_list_command_renders_cards_with_keyboard() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = FakeUpdate("/list")

    await c2.list_command(upd, ctx)

    assert upd.message.replies
    first = upd.message.replies[0]
    assert "#1" in first["text"]
    assert "🟢 Aktif" in first["text"]
    assert first["parse_mode"] == "HTML"
    assert first["reply_markup"] is not None


async def test_status_command_uses_status_card() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = FakeUpdate("/status")

    await c2.status_command(upd, ctx)

    assert upd.message.replies[0]["text"].startswith("📡 <b>STATUS WORKER</b>")
    assert upd.message.replies[0]["parse_mode"] == "HTML"


async def test_blacklist_reply_is_html_with_success_mark() -> None:
    db = FakeDB()
    ctx = fake_context(db)
    upd = FakeUpdate("/blacklist case, dus")
    ctx.args = ["case,", "dus"]

    await c2.blacklist_command(upd, ctx)

    reply = upd.message.replies[0]
    assert reply["text"].startswith("✅")
    assert reply["parse_mode"] == "HTML"
    assert "2 target aktif" in reply["text"]


# ---------------------------------------------------------------------------
# Callbacks: toasts + menu navigation
# ---------------------------------------------------------------------------


def make_callback_update(data: str) -> tuple[FakeUpdate, FakeQuery]:
    query = FakeQuery(data)
    upd = FakeUpdate()
    upd.callback_query = query
    return upd, query


async def test_callback_toasts_have_emoji_marks() -> None:
    db = FakeDB()
    ctx = fake_context(db)

    upd, q = make_callback_update("pause:1")
    await handle_callback_query(upd, ctx)
    assert q.answers and q.answers[0].startswith("⏸️")

    upd, q = make_callback_update("resume:1")
    await handle_callback_query(upd, ctx)
    assert q.answers and q.answers[0].startswith("▶️")

    upd, q = make_callback_update("delete:1")
    await handle_callback_query(upd, ctx)
    assert q.answers and q.answers[0].startswith("🗑️")

    upd, q = make_callback_update("block:olx:TokoBarokah")
    await handle_callback_query(upd, ctx)
    assert q.answers and q.answers[0].startswith("🚫")


async def test_callback_menu_navigation_edits_message() -> None:
    db = FakeDB()
    ctx = fake_context(db)

    upd, q = make_callback_update("menu:status")
    await handle_callback_query(upd, ctx)
    assert q.edits and q.edits[0]["text"].startswith("📡 <b>STATUS WORKER</b>")
    assert q.edits[0]["parse_mode"] == "HTML"

    upd, q = make_callback_update("menu:list")
    await handle_callback_query(upd, ctx)
    assert q.edits and q.edits[0]["text"].startswith("🎯 <b>TARGET SAYA</b>")

    upd, q = make_callback_update("menu:log")
    await handle_callback_query(upd, ctx)
    assert q.edits and q.edits[0]["text"].startswith("🗂️ <b>LISTING TERBARU</b>")

    upd, q = make_callback_update("menu:home")
    await handle_callback_query(upd, ctx)
    assert q.edits and "DEAL HUNTER BOT" in q.edits[0]["text"]
    assert q.edits[0]["reply_markup"] is not None
