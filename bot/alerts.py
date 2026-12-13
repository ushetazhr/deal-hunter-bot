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

# Condition keywords sellers actually write in titles/descriptions.
_CLEAN_RE = re.compile(
    r"\b(no\s*minus|tanpa\s*minus|normal|mulus|istimewa|super\s*mulus|fulset|fullset)\b",
    re.IGNORECASE,
)
_SEIN_RE = re.compile(r"\b(sein|samsung\s*electronic|garansi\s*resmi)\b", re.IGNORECASE)
_INTER_RE = re.compile(r"\b(ex\s*inter|inter|sinyal\s*inter|bukan\s*resmi)\b", re.IGNORECASE)
_BATTERY_RE = re.compile(r"\b(85|86|87|88|89|90|91|92|93|94|95|96|97|98|99|100)\s*%", re.IGNORECASE)
# Explicit defects first so "minus lcd/shadow" is not hidden as "no minus".
_DEFECT_PHRASES = (
    "greenline",
    "lcd",
    "shadow",
    "tompel",
    "dead pixel",
    "retak",
    "pecah",
    "bocor",
    "blank",
    "matot",
    "bootloop",
    "restart sendiri",
    "kamera blur",
    "speaker sember",
    "lecet",
    "gores",
    "dent",
    "karat",
)
_MINUS_RE = re.compile(r"\b(minus|kekurangan|kendala|cacat|tidak\s*normal)\b", re.IGNORECASE)
_WARRANTY_RE = re.compile(
    r"\b(garansi\s*(resmi|toko|personal|sein)|ada\s*garansi|masih\s*garansi)\b",
    re.IGNORECASE,
)


def _short(text: str, limit: int) -> str:
    text = _WS_RE.sub(" ", str(text or "").strip())
    if limit <= 0:
        return ""
    if len(text) > limit:
        text = text[: max(limit - 1, 0)].rstrip() + "…"
    return text


def summarize_text(text: str) -> str:
    """One-line condition summary from free-form seller text.

    Extracts minus/defect notes, sein vs inter, battery health and warranty
    so the deal card can be judged at a glance. Returns "" when nothing
    recognisable is present.
    """
    raw = _WS_RE.sub(" ", str(text or "").strip())
    if not raw:
        return ""
    low = raw.lower()
    notes: list[str] = []

    defects = [phrase for phrase in _DEFECT_PHRASES if phrase in low]
    has_minus_word = bool(_MINUS_RE.search(raw))
    has_no_minus = bool(re.search(r"\b(no\s*minus|tanpa\s*minus)\b", raw, re.IGNORECASE))

    if defects:
        kept = defects[:3]
        extra = f" (+{len(defects) - len(kept)} lain)" if len(defects) > len(kept) else ""
        first = kept[0].title() if len(kept) == 1 else ", ".join(kept)
        notes.append(f"Minus: {first}{extra}")
        # Keep the seller wording after an explicit "minus …" when present,
        # e.g. "minus lecet tipis di frame" -> "Minus: lecet tipis di frame".
        match = _MINUS_RE.search(raw)
        if match:
            tail = raw[match.end():].lstrip(" :,-")
            stop = min(
                (idx for idx in (tail.find(sep) for sep in (",", ";", ".", " ex ")) if idx != -1),
                default=len(tail),
            )
            detail = _short(tail[:stop].strip(), 80)
            if detail and detail.lower() not in low[: match.start()].lower():
                notes[-1] = f"Minus: {detail}{extra}"
    elif has_minus_word and not has_no_minus:
        match = _MINUS_RE.search(raw)
        if match:
            snippet = _short(raw[max(0, match.start()): match.start() + 90], 90)
            notes.append(f"Minus disebut: {snippet}")
    elif has_no_minus:
        notes.append("No minus")

    has_clean_word = bool(_CLEAN_RE.search(raw))
    has_sein_word = bool(_SEIN_RE.search(raw))
    has_inter_word = bool(_INTER_RE.search(raw))

    if _SEIN_RE.search(raw):
        notes.append("Resmi/SEIN")
        if has_inter_word:
            notes.append("Inter (bukan resmi)")
    elif _INTER_RE.search(raw):
        notes.append("Inter (bukan resmi)")

    if has_sein_word:
        notes.append("Mulus/sein")
    elif has_clean_word:
        notes.append("Mulus")

    battery = _BATTERY_RE.search(raw)
    if battery:
        notes.append(f"Baterai {battery.group(0).strip()}")

    warranty = _WARRANTY_RE.search(raw)
    if warranty and "Garansi poco" not in [note.lower() for note in notes]:
        notes.append(_short(warranty.group(0).title(), 40))

    return " · ".join(notes[:6])


def summarize_listing(listing: UnifiedListing) -> str:
    """Condition summary for a listing (description first, title as fallback)."""
    text = _short(listing.raw_description or "", 600)
    summary = summarize_text(text)
    if summary:
        return summary
    return summarize_text(_short(listing.title or "", 200))


def _platform_label(platform: str) -> str:
    key = (platform or "").strip().lower()
    label = _PLATFORM_LABELS.get(key, key)
    return label[:1].upper() + label[1:] if label else "Marketplace"


def format_deal_alert(listing: UnifiedListing, rule_keyword: str, rule_name: str = "") -> str:
    """Render one listing as a Telegram HTML card (<= DEAL_CAPTION_MAX chars)."""
    platform = _platform_label(listing.platform)
    title = _short(listing.title or "(tanpa judul)", 120)
    summary = summarize_listing(listing)
    lines = [
        f"🔥 <b>DEAL BARU</b> · {html.escape(_short(platform, 30))}",
        f"<blockquote>{html.escape(title)}</blockquote>",
    ]
    if listing.price:
        lines.append(f"💰 Harga <b>{format_rupiah(listing.price)}</b>")
    if summary:
        lines.append(f"📝 <i>{html.escape(summary)}</i>")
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
        # A photo caption truncates at 1024 chars; keep the card valid HTML
        # by cutting whole lines (never mid-tag, never mid-URL attribute)
        # and shrinking the title last. The price/summary sit right after
        # the title, so they survive longest (TESTER-04 F-1).
        fixed = "\n".join(line for i, line in enumerate(lines) if i != 1)
        budget = DEAL_CAPTION_MAX - len(fixed) - len("<blockquote></blockquote>\n")
        if budget >= 10:
            short_title = _short(title, budget)
            lines[1] = f"<blockquote>{html.escape(short_title)}</blockquote>"
            text = "\n".join(lines)
            if len(text) > DEAL_CAPTION_MAX:
                # URL/seller lines alone bust the budget: drop trailing
                # lines (bottom-up) instead of slicing through a tag.
                while len(text) > DEAL_CAPTION_MAX and len(lines) > 2:
                    lines.pop()
                    text = "\n".join(lines)
        elif budget >= 0:
            # No room for the title block at all: drop it entirely.
            lines.pop(1)
            text = "\n".join(lines)
            while len(text) > DEAL_CAPTION_MAX and len(lines) > 1:
                lines.pop()
                text = "\n".join(lines)
    # Telegram measures captions in UTF-16 units (astral-plane chars count
    # double), so a code-point length check is not sufficient (F-4).
    if len(text.encode("utf-16-le")) // 2 > DEAL_CAPTION_MAX:
        while len(text.encode("utf-16-le")) // 2 > DEAL_CAPTION_MAX and len(lines) > 2:
            lines.pop()
            text = "\n".join(lines)
    if len(text.encode("utf-16-le")) // 2 > DEAL_CAPTION_MAX:
        # Degenerate card (all-emoji title): shrink the title blockquote
        # until the whole card fits the UTF-16 budget.
        while len(text.encode("utf-16-le")) // 2 > DEAL_CAPTION_MAX and len(title) > 10:
            title = _short(title, max(len(title) // 2, 10))
            lines[1] = f"<blockquote>{html.escape(title)}</blockquote>"
            text = "\n".join(lines)
    return text[:DEAL_CAPTION_MAX] if len(text) > DEAL_CAPTION_MAX else text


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

    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=keyboard,
        )
    except Exception as exc:  # noqa: BLE001 - one bad send must not kill the cycle
        logger.warning(
            "send_deal_alert text send failed for %s: %s", listing.unique_key, exc
        )
        return
    logger.info("Deal alert sent (text): %s", listing.unique_key)
