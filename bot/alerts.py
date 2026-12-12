"""Deal-alert rendering and delivery (HTML parse mode + inline buttons)."""

from __future__ import annotations

import html
import logging
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.logger import format_rupiah
from scrapers.base import UnifiedListing

logger = logging.getLogger(__name__)


def format_deal_alert(listing: UnifiedListing, rule_name: str) -> str:
    """Render the HTML deal-alert message body (no keyboard)."""
    lines = [
        "<b>🔥 DEAL BARU</b>",
        "",
        f"<b>Judul:</b> {html.escape(listing.title)}",
        f"<b>Harga:</b> {format_rupiah(listing.price)}",
        f"<b>Platform:</b> {html.escape(listing.platform)}",
    ]
    if listing.location:
        lines.append(f"<b>Lokasi:</b> {html.escape(listing.location)}")
    if listing.seller_name:
        lines.append(f"<b>Penjual:</b> {html.escape(listing.seller_name)}")
    lines.append(f"<b>Rule:</b> {html.escape(rule_name)}")
    if listing.url:
        lines.append(f"<b>Link:</b> {html.escape(listing.url)}")
    return "\n".join(lines)


def build_deal_keyboard(listing: UnifiedListing, rule_id: int) -> InlineKeyboardMarkup:
    """Row 1: open listing. Row 2: pause rule / block seller."""
    rows: list[list[InlineKeyboardButton]] = []
    if listing.url:
        rows.append(
            [InlineKeyboardButton("🔗 Buka Listing", url=listing.url)]
        )
    seller = listing.seller_name.strip()
    block_data = f"block:{listing.platform}:{seller}"[:64] if seller else ""
    second_row: list[InlineKeyboardButton] = [
        InlineKeyboardButton(
            "⏸️ Jeda Target Ini", callback_data=f"pause:{rule_id}"
        )
    ]
    if block_data:
        second_row.append(
            InlineKeyboardButton("🚫 Blokir Penjual", callback_data=block_data)
        )
    rows.append(second_row)
    return InlineKeyboardMarkup(rows)


async def send_deal_alert(
    bot: Any,
    chat_id: int,
    listing: UnifiedListing,
    rule_name: str,
    rule_id: int,
) -> None:
    """Send a deal alert; failures are logged, never raised to the scanner."""
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=format_deal_alert(listing, rule_name),
            parse_mode="HTML",
            reply_markup=build_deal_keyboard(listing, rule_id),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        logger.warning("Failed to send deal alert: %s", exc)
