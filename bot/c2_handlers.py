"""Telegram C2: authorized-chat commands (watch/list/log/export/status)."""

from __future__ import annotations

import csv
import html
import io
import json
import logging
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

from bot.callbacks import handle_callback_query
from core.database import Database
from core.logger import format_rupiah

logger = logging.getLogger(__name__)


def authorized_only(authorized_chat_id: int) -> Callable:
    """Decorator: silently ignore every chat except the configured owner."""

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
            # getattr, not attribute access: an update object without
            # effective_chat (future PTB shape / odd callbacks) must be
            # silently ignored, never raise (TESTER-05 F-05).
            chat = getattr(update, "effective_chat", None)
            if chat is None or getattr(chat, "id", None) != authorized_chat_id:
                return None  # Silent: no reply, no log noise for strangers.
            return await func(update, context, *args, **kwargs)

        return wrapper

    return decorator

# Commands published to Telegram's "/" menu via set_my_commands on startup.
BOT_COMMANDS: list[BotCommand] = [
    BotCommand("start", "🎯 Buka menu utama"),
    BotCommand("help", "📖 Lihat panduan lengkap"),
    BotCommand("filter", "🔍 Saring tampilan listing (sementara)"),
    BotCommand("watch", "🎯 Tambah target harga baru"),
    BotCommand("list", "📋 Lihat semua target saya"),
    BotCommand("status", "📡 Cek kesehatan worker"),
    BotCommand("log", "🗂️ Lihat listing terbaru"),
    BotCommand("export", "⬇️ Unduh CSV / log mentah"),
    BotCommand("blacklist", "🚫 Blokir kata / penjual"),
]

# ---------------------------------------------------------------------------
# Help pages (multi-page, navigable with inline buttons)
# ---------------------------------------------------------------------------

HELP_PAGES: dict[str, str] = {
    "start": (
        "🤖 <b>DEAL HUNTER BOT</b>\n"
        "<blockquote>Pantau marketplace 24/7, kirim deal di bawah harga target ke chat ini.</blockquote>\n"
        "👇 Pilih menu di bawah, atau ketik perintah langsung.\n"
        "🎯 <b>TARGET</b> — pasang pantauan harga\n"
        "📊 <b>DATA</b> — listing, status worker, export\n"
        "🔍 <b>FILTER</b> — saring tampilan <code>/log</code> sementara (<code>/filter</code>)\n"
        "📖 <b>BANTUAN</b> — penjelasan tiap perintah\n"
        "<i>Contoh cepat:</i> <code>/watch Samsung S22 | samsung s22+ | 800000-2000000</code>"
    ),
    "target": (
        "🎯 <b>TARGET HARGA</b>\n"
        "<blockquote>Target = kata kunci + rentang harga. Bot hanya mengirim listing yang masuk rentang ini.</blockquote>\n"
        "<code>/watch</code> Nama | kata kunci | min-max — buat target baru\n"
        "<i>Contoh:</i> <code>/watch Samsung S22 | samsung s22+ | 800000-2000000</code>\n"
        "• Nama bebas, kata kunci boleh lebih dari satu (pisahkan koma).\n"
        "• min–max dalam rupiah penuh, tanpa titik/pemisah.\n"
        "<code>/list</code> — lihat semua target + tombol Jeda/Hapus\n"
        "<code>/blacklist</code> kata1, kata2 — blokir kata/penjual agar tidak muncul lagi di semua target aktif.\n"
        "<i>Contoh:</i> <code>/blacklist case, casing, dus</code>"
    ),
    "data": (
        "📊 <b>DATA &amp; STATUS</b>\n"
        "<blockquote>Listing yang sudah tersimpan bisa dicek, disaring, dan diunduh.</blockquote>\n"
        "<code>/log</code> — listing terbaru (pakai filter sesi bila aktif)\n"
        "<code>/log olx</code> — hanya platform tertentu\n"
        "<code>/status</code> — kesehatan worker per platform (🟢 sehat · 🟡 perlu login · 🔴 error)\n"
        "<code>/export</code> — unduh CSV semua listing tersimpan\n"
        "Setiap kartu listing menampilkan foto (bila ada) dan ringkasan kondisi: minus, sein/inter, baterai, garansi."
    ),
    "filter": (
        "🔍 <b>FILTER SEMENTARA</b>\n"
        "<blockquote>Hanya menyaring tampilan di chat ini — rule pantauan &amp; database tidak berubah. Bisa di-reset kapan saja.</blockquote>\n"
        "<code>/filter</code> — buka menu filter\n"
        "• <b>Platform:</b> Semua / OLX / Tokopedia / Shopee / Facebook / Threads\n"
        "• <b>Harga maks:</b> Semua / Rp1jt / Rp2jt / Rp5jt\n"
        "• <b>Kondisi:</b> Semua / Mulus-No Minus / Ada Minus\n"
        "Persis seperti menyetel saringan di aplikasi belanja: yang tampil di <code>/log</code> dan menu Listing Terbaru mengikuti pilihan ini.\n"
        "<i>Ingin permanen?</i> Pakai <code>/blacklist</code> atau edit rentang harga di <code>/watch</code>."
    ),
}

HELP_TEXT = HELP_PAGES["start"]

_STATUS_DOT = {
    "OK": "🟢",
    "AUTH_EXPIRED": "🟡",
    "ERROR": "🔴",
}
_STATUS_LABEL = {
    "OK": "Sehat",
    "AUTH_EXPIRED": "Perlu login",
    "ERROR": "Error",
}


def build_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Inline main menu shown under /start and /help."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🎯 Target Saya", callback_data="menu:list"),
                InlineKeyboardButton("📡 Status", callback_data="menu:status"),
            ],
            [
                InlineKeyboardButton("🗂️ Listing Terbaru", callback_data="menu:log"),
                InlineKeyboardButton("🔍 Filter", callback_data="menu:filter"),
            ],
            [
                InlineKeyboardButton("📖 Target", callback_data="help:target"),
                InlineKeyboardButton("📊 Data", callback_data="help:data"),
            ],
            [
                InlineKeyboardButton("🔍 Tentang Filter", callback_data="help:filter"),
                InlineKeyboardButton("🏠 Menu Utama", callback_data="menu:home"),
            ],
        ]
    )


def build_help_keyboard() -> InlineKeyboardMarkup:
    """Navigation under a help page (back to main menu)."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🏠 Menu Utama", callback_data="menu:home"),
                InlineKeyboardButton("🔍 Filter", callback_data="menu:filter"),
            ],
            [
                InlineKeyboardButton("📖 Target", callback_data="help:target"),
                InlineKeyboardButton("📊 Data", callback_data="help:data"),
            ],
        ]
    )


# ---------------------------------------------------------------------------
# Session filter (option 1: display-only, chat-session scoped)
# ---------------------------------------------------------------------------

_FILTER_PLATFORMS = ("olx", "tokopedia", "shopee", "facebook", "threads")
_FILTER_PLATFORMS_LABEL = {
    "olx": "OLX",
    "tokopedia": "Tokopedia",
    "shopee": "Shopee",
    "facebook": "Facebook",
    "threads": "Threads",
}
_FILTER_MAX_PRICES = (1_000_000, 2_000_000, 5_000_000)
_FILTER_CONDITIONS = ("clean", "minus")


def _default_filter() -> dict:
    return {"platform": None, "max_price": None, "condition": None}


def _filter_state(context: ContextTypes.DEFAULT_TYPE, chat_id: int | None = None) -> dict:
    """Return (and lazily create) the per-chat display filter.

    Stored in bot_data["user_data"][chat_id]["filter_state"] so it survives
    across messages in this process but never touches rules/DB (option 1).
    """
    user_data = context.application.bot_data.setdefault("user_data", {})
    if chat_id is None:
        chat = getattr(context, "_chat_id", None)
        chat_id = chat
    if chat_id is None:
        # Fallback: single-owner bot, any chat update uses the owner bucket.
        chat_id = context.application.bot_data.get("authorized_chat_id", 0)
    bucket = user_data.setdefault(int(chat_id), {})
    state = bucket.get("filter_state")
    if not isinstance(state, dict):
        state = _default_filter()
        bucket["filter_state"] = state
    return state


def _apply_filter_action(state: dict, field: str, value: str) -> None:
    """Mutate a filter state from a callback field/value pair.

    Whitelist-only (TESTER-06 LOW-1..LOW-3): unknown fields/values are
    ignored instead of silently corrupting the state; ``reset`` as a value
    clears only its own dimension, while ``filter:reset:all`` resets all.
    """
    field = (field or "").strip().lower()
    value = (value or "").strip().lower()
    if field == "reset":
        state.update(_default_filter())
        return
    if field == "platform":
        if value in ("all", "", "reset"):
            state["platform"] = None
        elif value in _FILTER_PLATFORMS:
            state["platform"] = value
        # else: garbage platform -> keep previous state untouched
    elif field == "max_price":
        if value in ("all", "", "reset"):
            state["max_price"] = None
        else:
            try:
                parsed = int(value)
            except ValueError:
                return  # garbage keeps previous state (no silent clear)
            if parsed in _FILTER_MAX_PRICES:
                state["max_price"] = parsed
            # off-catalog values (1000000000000, -5, 0) are ignored
    elif field == "condition":
        if value in ("all", "", "reset"):
            state["condition"] = None
        elif value in _FILTER_CONDITIONS:
            state["condition"] = value
        # else: garbage condition -> keep previous state untouched


def _filter_summary_text(state: dict) -> str:
    parts: list[str] = []
    platform = state.get("platform")
    parts.append(
        f"Platform: <b>{html.escape(_FILTER_PLATFORMS_LABEL.get(str(platform).lower(), str(platform).title()))}</b>"
        if platform
        else "Platform: <b>Semua</b>"
    )
    max_price = state.get("max_price")
    parts.append(
        f"Harga maks: <b>{format_rupiah(int(max_price))}</b>" if max_price else "Harga maks: <b>Semua</b>"
    )
    condition = state.get("condition")
    label = {"clean": "Mulus / No Minus", "minus": "Ada Minus"}.get(str(condition or ""), "Semua")
    parts.append(f"Kondisi: <b>{label}</b>")
    return " · ".join(parts)


def _row_is_clean(row: dict) -> bool:
    """True when title+description look clean (no explicit defect)."""
    text = f"{row.get('title') or ''} {row.get('raw_description') or ''}".lower()
    defect_words = ("minus", "lcd", "greenline", "shadow", "cacat", "retak", "matot", "tidak normal")
    return not any(word in text for word in defect_words)


def _filter_recent(rows: list[dict], state: dict) -> list[dict]:
    """Apply the session display filter to DB rows (display-only)."""
    out: list[dict] = []
    platform = state.get("platform")
    max_price = state.get("max_price")
    condition = state.get("condition")
    for row in rows:
        if platform and str(row.get("platform") or "").lower() != str(platform).lower():
            continue
        if max_price:
            try:
                if int(row.get("price") or 0) > int(max_price):
                    continue
            except (TypeError, ValueError):
                pass
        if condition == "clean" and not _row_is_clean(row):
            continue
        if condition == "minus" and _row_is_clean(row):
            continue
        out.append(row)
    return out


def _filter_is_active(state: dict) -> bool:
    return bool(state.get("platform") or state.get("max_price") or state.get("condition"))


def render_filter_page(state: dict) -> str:
    """Render the current session filter (HTML)."""
    lines = [
        "🔍 <b>FILTER PENCARIAN</b>",
        "<blockquote>Sementara — hanya tampilan chat ini. Rule &amp; database tidak berubah.</blockquote>",
        _filter_summary_text(state),
        "",
        "Ketuk tombol di bawah untuk mengubah. <code>/log</code> akan mengikuti pilihan ini.",
    ]
    return "\n".join(lines)


def build_filter_keyboard(state: dict) -> InlineKeyboardMarkup:
    """Option buttons for platform / max-price / condition (+ reset)."""
    def mark(active: bool, label: str) -> str:
        return f"✅ {label}" if active else label

    rows: list[list[InlineKeyboardButton]] = []
    plat_row = [InlineKeyboardButton(mark(state.get("platform") is None, "Semua"), callback_data="filter:platform:all")]
    for key in _FILTER_PLATFORMS:
        plat_row.append(
            InlineKeyboardButton(
                mark(state.get("platform") == key, _FILTER_PLATFORMS_LABEL[key]),
                callback_data=f"filter:platform:{key}",
            )
        )
    rows.append(plat_row[:3])
    rows.append(plat_row[3:])

    price_row = [
        InlineKeyboardButton(mark(state.get("max_price") is None, "Semua"), callback_data="filter:max_price:all")
    ]
    for value in _FILTER_MAX_PRICES:
        short = {1_000_000: "Rp1jt", 2_000_000: "Rp2jt", 5_000_000: "Rp5jt"}[value]
        price_row.append(
            InlineKeyboardButton(
                mark(state.get("max_price") == value, short),
                callback_data=f"filter:max_price:{value}",
            )
        )
    rows.append(price_row)

    cond_row = [
        InlineKeyboardButton(mark(state.get("condition") is None, "Semua"), callback_data="filter:condition:all"),
        InlineKeyboardButton(mark(state.get("condition") == "clean", "Mulus"), callback_data="filter:condition:clean"),
        InlineKeyboardButton(mark(state.get("condition") == "minus", "Ada Minus"), callback_data="filter:condition:minus"),
    ]
    rows.append(cond_row)
    rows.append(
        [
            InlineKeyboardButton("♻️ Reset", callback_data="filter:reset:all"),
            InlineKeyboardButton("🗂️ Lihat Listing", callback_data="menu:log"),
        ]
    )
    rows.append([InlineKeyboardButton("🏠 Menu Utama", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


async def _set_bot_commands(application: Application) -> None:
    """Publish BOT_COMMANDS to Telegram's command menu (best-effort)."""
    try:
        await application.bot.set_my_commands(BOT_COMMANDS)
        logger.info("Telegram command menu registered (%d commands)", len(BOT_COMMANDS))
    except Exception:  # noqa: BLE001 - menu is cosmetic; never block startup
        logger.warning("set_my_commands failed; command menu not registered", exc_info=True)


def _fmt_ts(ts: object) -> str:
    text = str(ts or "").strip()
    if not text:
        return "—"
    if "T" in text:
        date_part, time_part = text.split("T", 1)
        return f"{date_part} {time_part[:5]}"
    return text[:16]


def render_list(rules: list[dict]) -> str:
    """Render /list (and menu:list) as HTML target cards."""
    lines = ["🎯 <b>TARGET SAYA</b>"]
    if not rules:
        lines.append("<blockquote>Belum ada target.</blockquote>")
        lines.append("Mulai dengan <code>/watch</code> — contoh di <code>/help</code>.")
        return "\n".join(lines)

    for rule in rules:
        keywords = rule.get("keywords") or []
        if isinstance(keywords, str):
            try:
                keywords = json.loads(keywords)
            except (TypeError, ValueError):
                keywords = []
        key_text = ", ".join(str(k) for k in keywords) or "—"
        platforms = rule.get("platforms") or []
        if isinstance(platforms, str):
            try:
                platforms = json.loads(platforms)
            except (TypeError, ValueError):
                platforms = []
        plat_text = ", ".join(str(p) for p in platforms) or "—"
        active = bool(rule.get("is_active"))
        state = "🟢 Aktif" if active else "⏸️ Jeda"
        lines.append(f"#{rule.get('id')} <b>{html.escape(str(rule.get('name', '')))}</b> — {state}")
        lines.append(f"🔑 <code>{html.escape(key_text)}</code>")
        lines.append(
            f"💰 {format_rupiah(rule.get('min_price') or 0)} – {format_rupiah(rule.get('max_price') or 0)}"
        )
        lines.append(f"🛒 {html.escape(plat_text)}")
        lines.append("")
    text = "\n".join(lines).rstrip()
    if len(text) > 3900:
        text = text[:3900].rsplit("\n", 1)[0] + "\n<i>…diiris, pakai /export untuk lengkapnya</i>"
    return text


def render_status(health: list[dict], stats: dict) -> str:
    """Render /status (and menu:status) as HTML worker health."""
    lines = ["📡 <b>STATUS WORKER</b>", ""]
    for row in health:
        status = str(row.get("status") or "ERROR").upper()
        dot = _STATUS_DOT.get(status, "⚪")
        label = _STATUS_LABEL.get(status, status.title())
        lines.append(f"{dot} <b>{html.escape(str(row.get('platform', '?')).title())}</b> — {label}")
        lines.append(f"   terakhir {_fmt_ts(row.get('last_run_at'))} · ditemukan {row.get('items_found_total', 0)}")
        err = str(row.get("last_error") or "").strip()
        if err:
            lines.append(f"   <i>{html.escape(err[:120])}</i>")
    lines.append("")
    lines.append(
        f"📦 Listing tercatat: <b>{stats.get('total_listings', 0)}</b> · "
        f"🎯 Rule aktif: <b>{stats.get('active_rules', 0)}</b> · "
        f"🚫 Penjual diblokir: <b>{stats.get('blocked_sellers', 0)}</b>"
    )
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3900].rsplit("\n", 1)[0]
    return text


def render_log(listings: list[dict], platform: str | None) -> str:
    """Render /log (and menu:log) as HTML recent-listing cards."""
    from bot.alerts import summarize_listing
    from scrapers.base import UnifiedListing

    scope = f" · {str(platform or '')[:60]}" if platform else ""
    lines = [f"🗂️ <b>LISTING TERBARU{html.escape(scope)}</b>"]
    if not listings:
        lines.append("<blockquote>Belum ada listing cocok dengan filter saat ini.</blockquote>")
        lines.append("Atur ulang di <code>/filter</code> atau tunggu listing masuk.")
        return "\n".join(lines)[:4000]  # Telegram reply cap headroom (F-03)
    for item in listings:
        title = str(item.get("title") or "(tanpa judul)")[:80]
        lines.append(f"• <b>{html.escape(str(item.get('platform', '?')).title())}</b> — {html.escape(title)}")
        lines.append(f"  💰 {format_rupiah(item.get('price') or 0)} · {_fmt_ts(item.get('discovered_at'))}")
        image_url = str(item.get("image_url") or "").strip()
        if image_url:
            lines.append(f'  🖼️ <a href="{html.escape(image_url, quote=True)}">Foto</a>')
        summary = ""
        try:
            summary = summarize_listing(
                UnifiedListing(
                    item_id="",
                    platform=str(item.get("platform") or ""),
                    title=str(item.get("title") or ""),
                    price=int(item.get("price") or 0),
                    raw_description=str(item.get("raw_description") or ""),
                    image_url=image_url,
                )
            )
        except Exception:  # noqa: BLE001 - summary is cosmetic
            summary = ""
        if summary:
            lines.append(f"  📝 <i>{html.escape(summary)}</i>")
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3900].rsplit("\n", 1)[0] + "\n<i>…diiris, pakai /export untuk lengkapnya</i>"
    return text


# Input caps for owner-typed commands: far above real usage, safely below
# Telegram's 4096-char reply limit once echoed back (TESTER-05 F-03/F-07).
MAX_WATCH_NAME = 200
MAX_WATCH_KEYWORDS = 1000
MAX_BLACKLIST_WORDS = 50
MAX_BLACKLIST_WORD_LEN = 100


def _strip_command_suffix(token: str) -> str:
    """Drop a trailing ``@BotName`` from a command token (group-chat form)."""
    return token.split("@", 1)[0]


def _error_reply(exc: Exception) -> str:
    return f"❌ Terjadi kesalahan: {html.escape(str(exc)[:300])}"


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        HELP_TEXT, parse_mode="HTML", reply_markup=build_main_menu_keyboard()
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        HELP_TEXT, parse_mode="HTML", reply_markup=build_main_menu_keyboard()
    )


async def watch_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    text = (update.effective_message.text or "").strip()
    parts = [p.strip() for p in text.split("|")]
    # Splitting "Nama | kata kunci | min-max" — first segment carries "/watch".
    # Strip a trailing @BotName too (/watch@DealHunterBot) (TESTER-05 F-04).
    if parts and parts[0].lower().startswith("/watch"):
        parts[0] = parts[0][len("/watch"):].strip()
        if parts[0].startswith("@"):
            parts[0] = parts[0].split(None, 1)[1].strip() if " " in parts[0] else ""
    parts = [p for p in parts if p]
    if len(parts) != 3:
        await update.effective_message.reply_text(
            "❌ Format salah.\n"
            "Gunakan: <code>/watch Nama | kata kunci | min-max</code>\n"
            "Contoh: <code>/watch Samsung S22 | samsung s22+ | 800000-2000000</code>",
            parse_mode="HTML",
        )
        return
    name, keywords_raw = parts[0], parts[1]
    price_range = parts[2]
    if len(name) > MAX_WATCH_NAME or len(keywords_raw) > MAX_WATCH_KEYWORDS:
        await update.effective_message.reply_text(
            "❌ Nama/kata kunci terlalu panjang (maks 200/1000 karakter).",
            parse_mode="HTML",
        )
        return
    try:
        lo_raw, hi_raw = price_range.split("-", 1)
        min_price = int(lo_raw.strip())
        max_price = int(hi_raw.strip())
        if min_price < 1 or max_price < min_price:
            raise ValueError("rentang harga tidak valid")
    except ValueError:
        await update.effective_message.reply_text(
            "❌ Rentang harga tidak valid. Gunakan format <code>min-max</code>, contoh <code>800000-2000000</code>.",
            parse_mode="HTML",
        )
        return
    keywords = [k.strip() for k in keywords_raw.split(",") if k.strip()]
    if not keywords:
        await update.effective_message.reply_text(
            "❌ Kata kunci kosong. Pisahkan beberapa kata kunci dengan koma.",
            parse_mode="HTML",
        )
        return

    try:
        rule_id = await db.add_rule(
            name=name,
            keywords=keywords,
            min_price=min_price,
            max_price=max_price,
            blacklist=[],
            platforms=["olx", "tokopedia", "facebook", "threads", "shopee"],
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("add_rule failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return

    await update.effective_message.reply_text(
        (
            f"✅ <b>Target baru dibuat</b> (ID {rule_id})\n"
            f"🏷️ {html.escape(name)}\n"
            f"🔑 <code>{html.escape(', '.join(keywords))}</code>\n"
            f"💰 {format_rupiah(min_price)} – {format_rupiah(max_price)}"
        )[:4000],  # Telegram reply cap (echo of capped inputs) (F-03)
        parse_mode="HTML",
    )


async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    try:
        rules = await db.list_rules(active_only=False)
    except Exception as exc:  # noqa: BLE001
        logger.exception("list_rules failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return

    keyboard = None
    if rules:
        rows = []
        for rule in rules[:10]:
            rid = rule.get("id")
            if not rule.get("is_active"):
                rows.append(
                    [
                        InlineKeyboardButton("▶️ Lanjutkan", callback_data=f"resume:{rid}"),
                        InlineKeyboardButton("🗑️ Hapus", callback_data=f"delete:{rid}"),
                    ]
                )
            else:
                rows.append(
                    [
                        InlineKeyboardButton("⏸️ Jeda", callback_data=f"pause:{rid}"),
                        InlineKeyboardButton("🗑️ Hapus", callback_data=f"delete:{rid}"),
                    ]
                )
        if rows:
            keyboard = InlineKeyboardMarkup(rows)

    await update.effective_message.reply_text(
        render_list(rules), parse_mode="HTML", reply_markup=keyboard
    )


async def log_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    args = context.args or []
    platform = args[0].strip().lower() if args else None
    chat_id = update.effective_chat.id if update.effective_chat else None
    try:
        listings = await db.get_recent_listings(limit=15, platform=platform)
        state = _filter_state(context, chat_id)
        if _filter_is_active(state):
            listings = _filter_recent(listings, state)
    except Exception as exc:  # noqa: BLE001
        logger.exception("get_recent_listings failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return
    footer = None
    if _filter_is_active(state):
        footer = f"<i>Filter aktif: {_filter_summary_text(state)}</i>"
    text = render_log(listings, platform)
    if footer:
        text = (text + "\n" + footer)[:3900]
    await update.effective_message.reply_text(text, parse_mode="HTML")


async def filter_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the session (display-only) filter page."""
    chat_id = update.effective_chat.id if update.effective_chat else None
    state = _filter_state(context, chat_id)
    await update.effective_message.reply_text(
        render_filter_page(state),
        parse_mode="HTML",
        reply_markup=build_filter_keyboard(state),
    )


async def export_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    try:
        listings = await db.get_recent_listings(limit=500, platform=None)
    except Exception as exc:  # noqa: BLE001
        logger.exception("export listings failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return

    if not listings:
        await update.effective_message.reply_text(
            "🗂️ <b>Belum ada data</b> untuk diexport.\nJalankan scan dulu atau tunggu listing masuk.",
            parse_mode="HTML",
        )
        return

    fieldnames = [
        "platform",
        "title",
        "price",
        "location",
        "seller_name",
        "url",
        "discovered_at",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for item in listings:
        writer.writerow({k: item.get(k, "") for k in fieldnames})

    log_dir: Path = context.application.bot_data.get("log_dir", Path("logs"))
    csv_path = log_dir / "listings_export.csv"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        csv_path.write_text(output.getvalue(), encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001
        logger.exception("write export csv failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return

    await update.effective_message.reply_document(
        document=csv_path.open("rb"),
        filename="listings_export.csv",
        caption=f"⬇️ <b>{len(listings)} listing</b> diexport ke CSV.",
        parse_mode="HTML",
    )


async def blacklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    text = update.effective_message.text or ""
    # Drop a trailing @BotName (/blacklist@DealHunterBot) (TESTER-05 F-04).
    if text.lower().startswith("/blacklist"):
        text = text[len("/blacklist"):]
        if text.lstrip().startswith("@"):
            text = text.lstrip()
            text = text.split(None, 1)[1] if " " in text else ""
    raw = text.strip()
    words = [w.strip() for w in raw.replace(",", " ").split() if w.strip()]
    words = words[:MAX_BLACKLIST_WORDS]
    words = [w[:MAX_BLACKLIST_WORD_LEN] for w in words]

    if not words:
        await update.effective_message.reply_text(
            "❌ Sebutkan kata yang mau diblokir, pisahkan dengan koma.\n"
            "Contoh: <code>/blacklist case, casing, dus</code>",
            parse_mode="HTML",
        )
        return

    try:
        updated = await db.append_blacklist_to_active_rules(words)
    except Exception as exc:  # noqa: BLE001
        logger.exception("append_blacklist failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return

    joined = html.escape(", ".join(words))
    await update.effective_message.reply_text(
        (
            f"✅ <b>{len(words)} kata diblokir</b> di {updated} target aktif\n"
            f"🚫 <code>{joined}</code>"
        )[:4000],  # Telegram reply cap (echo of capped words) (F-03)
        parse_mode="HTML",
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db = context.application.bot_data["db"]
    try:
        health = await db.get_worker_health()
        stats = await db.get_stats()
    except Exception as exc:  # noqa: BLE001
        logger.exception("status fetch failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return
    await update.effective_message.reply_text(
        render_status(health, stats)[:4000], parse_mode="HTML"
    )


async def _global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Last-resort handler: log with traceback, never leak details outward.

    Registered via ``add_error_handler`` (TESTER-05 F-08) so an unexpected
    exception in any handler cannot silently kill polling. Only the
    authorized chat gets a generic short notice.
    """
    error = getattr(context, "error", None)
    logger.exception("unhandled error in update handler", exc_info=error)
    try:
        authorized = context.application.bot_data.get("authorized_chat_id")
        chat = getattr(update, "effective_chat", None)
        if authorized is not None and chat is not None and getattr(chat, "id", None) == authorized:
            message = getattr(update, "effective_message", None)
            if message is not None:
                await message.reply_text(
                    "❌ Terjadi kesalahan tak terduga. Detail sudah dicatat di log.",
                    parse_mode="HTML",
                )
    except Exception:  # noqa: BLE001 - error handler must never raise
        logger.exception("error handler failed while notifying")


def build_application(
    token: str,
    authorized_chat_id: int,
    db: Database,
    log_dir: str | Path = "logs",
) -> Application:
    """Build the Telegram Application with every C2 handler registered."""
    builder = (
        ApplicationBuilder()
        .token(token)
        .connect_timeout(30)
        .read_timeout(30)
        .write_timeout(30)
        .pool_timeout(30)
        .post_init(_set_bot_commands)
    )
    app = builder.build()
    app.bot_data["db"] = db
    app.bot_data["log_dir"] = Path(log_dir)
    app.bot_data["authorized_chat_id"] = authorized_chat_id

    guard = authorized_only(authorized_chat_id)

    app.add_handler(CommandHandler("start", guard(start_command)))
    app.add_handler(CommandHandler("help", guard(help_command)))
    app.add_handler(CommandHandler("filter", guard(filter_command)))
    app.add_handler(CommandHandler("watch", guard(watch_command)))
    app.add_handler(CommandHandler("list", guard(list_command)))
    app.add_handler(CommandHandler("log", guard(log_command)))
    app.add_handler(CommandHandler("export", guard(export_command)))
    app.add_handler(CommandHandler("blacklist", guard(blacklist_command)))
    app.add_handler(CommandHandler("status", guard(status_command)))
    app.add_handler(
        CallbackQueryHandler(guard(handle_callback_query), pattern=r"^(menu|help|filter):")
    )
    app.add_handler(CallbackQueryHandler(guard(handle_callback_query)))
    app.add_error_handler(_global_error_handler)

    return app
