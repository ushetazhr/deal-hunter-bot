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
            chat = update.effective_chat
            if chat is None or chat.id != authorized_chat_id:
                return None  # Silent: no reply, no log noise for strangers.
            return await func(update, context, *args, **kwargs)

        return wrapper

    return decorator

# Commands published to Telegram's "/" menu via set_my_commands on startup.
BOT_COMMANDS: list[BotCommand] = [
    BotCommand("start", "🎯 Buka menu utama"),
    BotCommand("help", "📖 Lihat panduan lengkap"),
    BotCommand("watch", "🎯 Tambah target harga baru"),
    BotCommand("list", "📋 Lihat semua target saya"),
    BotCommand("status", "📡 Cek kesehatan worker"),
    BotCommand("log", "🗂️ Lihat listing terbaru"),
    BotCommand("export", "⬇️ Unduh CSV / log mentah"),
    BotCommand("blacklist", "🚫 Blokir kata / penjual"),
]

HELP_TEXT = (
    "🤖 <b>DEAL HUNTER BOT</b>\n"
    "<blockquote>Pantau marketplace 24/7, kirim deal di bawah harga target ke chat ini.</blockquote>\n"
    "🎯 <b>TARGET</b>\n"
    "<code>/watch</code> Nama | kata kunci | min-max — buat target baru\n"
    "<code>/list</code> — lihat semua target saya\n"
    "📊 <b>DATA</b>\n"
    "<code>/status</code> — kesehatan worker per platform\n"
    "<code>/log</code> — listing terbaru yang ditemukan\n"
    "<code>/export</code> — unduh CSV / log mentah\n"
    "🛡️ <b>LAINNYA</b>\n"
    "<code>/blacklist</code> kata1, kata2 — blokir kata / penjual\n"
    "<code>/help</code> — tampilkan bantuan ini\n"
    "<i>Contoh:</i> <code>/watch Samsung S22 | samsung s22+ | 800000-2000000</code>"
)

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
                InlineKeyboardButton("📖 Bantuan", callback_data="menu:help"),
            ],
        ]
    )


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
    scope = f" · {platform}" if platform else ""
    lines = [f"🗂️ <b>LISTING TERBARU{html.escape(scope)}</b>"]
    if not listings:
        lines.append("<blockquote>Belum ada listing tercatat.</blockquote>")
        return "\n".join(lines)
    for item in listings:
        title = str(item.get("title") or "(tanpa judul)")[:80]
        lines.append(f"• <b>{html.escape(str(item.get('platform', '?')).title())}</b> — {html.escape(title)}")
        lines.append(f"  💰 {format_rupiah(item.get('price') or 0)} · {_fmt_ts(item.get('discovered_at'))}")
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3900].rsplit("\n", 1)[0] + "\n<i>…diiris, pakai /export untuk lengkapnya</i>"
    return text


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
    if parts and parts[0].lower().startswith("/watch"):
        parts[0] = parts[0][len("/watch"):].strip()
    parts = [p for p in parts if p]
    if len(parts) < 3:
        await update.effective_message.reply_text(
            "❌ Format salah.\n"
            "Gunakan: <code>/watch Nama | kata kunci | min-max</code>\n"
            "Contoh: <code>/watch Samsung S22 | samsung s22+ | 800000-2000000</code>",
            parse_mode="HTML",
        )
        return
    name, keywords_raw = parts[0], parts[1]
    price_range = parts[2]
    try:
        lo_raw, hi_raw = price_range.split("-", 1)
        min_price = int(lo_raw.strip())
        max_price = int(hi_raw.strip())
        if min_price < 0 or max_price < min_price:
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
        f"✅ <b>Target baru dibuat</b> (ID {rule_id})\n"
        f"🏷️ {html.escape(name)}\n"
        f"🔑 <code>{html.escape(', '.join(keywords))}</code>\n"
        f"💰 {format_rupiah(min_price)} – {format_rupiah(max_price)}",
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
    try:
        listings = await db.get_recent_listings(limit=15, platform=platform)
    except Exception as exc:  # noqa: BLE001
        logger.exception("get_recent_listings failed")
        await update.effective_message.reply_text(_error_reply(exc), parse_mode="HTML")
        return
    await update.effective_message.reply_text(
        render_log(listings, platform), parse_mode="HTML"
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
    raw = text[len("/blacklist"):].strip() if text.lower().startswith("/blacklist") else ""
    words = [w.strip() for w in raw.replace(",", " ").split() if w.strip()]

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
        f"✅ <b>{len(words)} kata diblokir</b> di {updated} target aktif\n"
        f"🚫 <code>{joined}</code>",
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
        render_status(health, stats), parse_mode="HTML"
    )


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
    app.add_handler(CommandHandler("watch", guard(watch_command)))
    app.add_handler(CommandHandler("list", guard(list_command)))
    app.add_handler(CommandHandler("log", guard(log_command)))
    app.add_handler(CommandHandler("export", guard(export_command)))
    app.add_handler(CommandHandler("blacklist", guard(blacklist_command)))
    app.add_handler(CommandHandler("status", guard(status_command)))
    app.add_handler(
        CallbackQueryHandler(guard(handle_callback_query), pattern=r"^menu:")
    )
    app.add_handler(CallbackQueryHandler(guard(handle_callback_query)))

    return app
