"""Telegram alert helpers: HTML deal cards with optional photo + inline buttons."""

from __future__ import annotations

import html
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.logger import format_rupiah
from scrapers.base import UnifiedListing

logger = logging.getLogger(__name__)

# sendPhoto captions are limited to 1024 chars; keep headroom for the
# truncation marker and any entities.
DEAL_CAPTION_MAX = 1000

_PLATFORM_LABELS = {
    "olx": "OLX",
    "tokopedia": "Tokopedia",
    "facebook": "Facebook",
    "threads": "Threads",
    "shopee": "Shopee",
}

_WS_RE = re.compile(r"\s+")


def _short(text: str, limit: int) -> str:
    text = _WS_RE.sub(" ", str(text or "").strip())
    if len(text) > limit:
        text = text[: max(limit - 1, 0)].rstrip() + "…"
    return text


def _platform_label(platform: str) -> str:
    key = (platform or "").strip().lower()
    label = _PLATFORM_LABELS.get(key, key)
    return label[:1].upper() + label[1:] if label else "Marketplace"


def format_rupiah(price: int) -> str:
    """Format an integer price as Indonesian rupiah text (Rp1.850.000)."""
    if not price:
        return "—"
    return "Rp" + f"{price:,}".replace(",", ".")


def format_deal_alert(listing: UnifiedListing, rule_keyword: str, rule_name: str = "") -> str:
    """Render one listing as a Telegram HTML card (<= DEAL_CAPTION_MAX chars)."""
    platform = _platform_label(listing.platform)
    title = _short(listing.title or "(tanpa judul)", 120)
    lines = [
        f"🔥 <b>DEAL BARU</b> · {_short(platform, 30)}",
        f"<blockquote>{html.escape(title)}</blockquote>",
    ]
    if listing.price:
        lines.append(f"💰 Harga <b>{format_rupiah(listing.price)}</b>")
    location = _short(listing.location, 60)
    if location:
        lines.append(f"📍 Lokasi {html.escape(location)}")
    seller = _short(listing.seller_name, 60)
    if seller:
        lines.append(f"👤 Penjual {html.escape(seller)}")
    if rule_keyword:
        lines.append(f"🎯 Rule <code>{html.escape(_short(rule_keyword, 60))}</code>")
    if rule_name:
        lines.append(f"🏷️ Target {html.escape(_short(rule_name, 60))}")
    url = (listing.url or "").strip()
    if url:
        lines.append(f'🔗 <a href="{html.escape(url, quote=True)}">Buka listing</a>')

    text = "\n".join(lines)
    if len(text) > DEAL_CAPTION_MAX:
        # A photo caption truncates at 1024 chars; keep the text valid HTML
        # by cutting the title blockquote rather than mid-tag.
        budget = DEAL_CAPTION_MAX - (len(text) - len(title)) - 1
        if budget >= 10:
            short_title = _short(title, budget)
            lines[1] = f"<blockquote>{html.escape(short_title)}</blockquote>"
            text = "\n".join(lines)
    return text[:DEAL_CAPTION_MAX]


def build_deal_keyboard(
    listing: UnifiedListing, rule_id: int | None = None
) -> InlineKeyboardMarkup | None:
    """Inline buttons for a deal card: open listing, pause rule, block seller."""
    rows: list[list[InlineKeyboardButton]] = []
    url = (listing.url or "").strip()
    if url:
        rows.append([InlineKeyboardButton("🔗 Buka Listing", url=url)])
    if rule_id:
        rows.append(
            [
                InlineKeyboardButton("⏸️ Jeda", callback_data=f"pause:{rule_id}"),
                InlineKeyboardButton("🗑️ Hapus", callback_data=f"delete:{rule_id}"),
            ]
        )
    seller = (listing.seller_name or "").strip()
    if seller:
        data = f"block:{listing.platform}:{seller}"[:64]
        rows.append([InlineKeyboardButton("🚫 Blokir Penjual", callback_data=data)])
    return InlineKeyboardMarkup(rows) if rows else None


async def send_deal_alert(
    bot,
    chat_id: int,
    listing: UnifiedListing,
    rule_keyword: str = "",
    rule_name: str = "",
    rule_id: int | None = None,
) -> None:
    """Send one deal card; photo (with caption) when image_url exists, else text."""
    text = format_deal_alert(listing, rule_keyword, rule_name=rule_name)
    keyboard = build_deal_keyboard(listing, rule_id=rule_id)
    image_url = (listing.image_url or "").strip()

    if image_url:
        try:
            await bot.send_photo(
                chat_id=chat_id,
                photo=image_url,
                caption=text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            logger.info("Deal alert sent (photo): %s", listing.unique_key)
            return
        except Exception as exc:  # noqa: BLE001 - fall back to a text card
            logger.warning("send_photo failed for %s, fallback to text: %s", listing.unique_key, exc)

    await bot.send_message(
        chat_id=chat_id,
        text=text,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=keyboard,
    )
    logger.info("Deal alert sent (text): %s", listing.unique_key)
